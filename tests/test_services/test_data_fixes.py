"""Tests for the data fixes: AMFI matching of hard names, Nifty refresh with fund NAVs,
business-day NAV freshness, tax class from the shared lookup, and grandfathered cost."""

from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.grandfathered_nav import GrandfatheredNav
from finance_tracker.models.investment import MFHolding, MFTransaction
from finance_tracker.models.market_data import MarketSeries

DSP = "DSP Focused Growth Plan"
US = "Nippon India US Equity Opportunites Growth Direct Plan"


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    @contextmanager
    def factory():
        s = Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()
    return factory


# -- AMFI matching -------------------------------------------------------------------

class FakeMfapi:
    def __init__(self, histories):
        self.histories, self.asked = histories, []

    def history(self, code):
        self.asked.append(code)
        return {"scheme_name": f"code {code}", "scheme_category": "x"}, self.histories[code]


def test_fof_names_match_and_nav_may_be_a_few_days_later(monkeypatch):
    from finance_tracker.services import market_data_service as mds
    monkeypatch.setattr(mds, "SCHEME_CODE_OVERRIDES", {})
    schemes = [(145552, "Motilal Oswal Nasdaq 100 Fund of Fund- Direct Plan Growth"),
               (999, "Motilal Oswal Nifty 500 Index Fund - Direct Plan Growth")]
    # Kuvera recorded NAV 22.0295 on 7 Mar 2022; AMFI has that NAV two days later
    hist = {145552: [(date(2022, 3, 7), 21.40), (date(2022, 3, 9), 22.03)], 999: [(date(2022, 3, 7), 11.0)]}
    m = mds.SchemeMatcher(FakeMfapi(hist)).match(
        "Motilal Oswal Nasdaq 100 FoF Growth Direct Plan", date(2022, 3, 7), 22.0295, schemes)
    assert m.code == 145552 and m.status == "verified"
    assert mds.name_score("Motilal Oswal Nasdaq 100 FoF Growth Direct Plan", schemes[0][1]) > 0.9


def test_a_nav_far_from_the_date_does_not_verify():
    from finance_tracker.services.market_data_service import nav_agrees
    pts = [(date(2026, 1, 1), 112.08)]
    assert nav_agrees(pts, date(2026, 1, 4), 112.0791)
    assert not nav_agrees(pts, date(2026, 1, 16), 112.0791)
    assert not nav_agrees([(date(2026, 1, 16), 120.0)], date(2026, 1, 16), 112.0791)


def test_both_motilal_funds_are_pinned_to_their_amfi_codes():
    from finance_tracker.constants.portfolio_analysis import SCHEME_CODE_OVERRIDES
    from finance_tracker.services.market_data_service import SchemeMatcher
    assert SCHEME_CODE_OVERRIDES["Motilal Oswal Nasdaq 100 FoF Growth Direct Plan"] == 145552
    assert SCHEME_CODE_OVERRIDES["Motilal Oswal Midcap Growth Direct Plan"] == 127042
    client = FakeMfapi({127042: [(date(2026, 1, 16), 112.08)]})
    m = SchemeMatcher(client).match("Motilal Oswal Midcap Growth Direct Plan", None, None, [])
    assert m.code == 127042 and m.status == "override"


# -- refresh and NAV freshness ---------------------------------------------------------

def test_fund_refresh_also_refreshes_the_nifty(monkeypatch, session_factory):
    from finance_tracker.constants.portfolio_analysis import Benchmark
    from finance_tracker.services import market_data_service as mds
    asked = []

    class Yahoo:
        def history(self, ticker, since, adjusted=True):
            asked.append(ticker)
            return [(date(2026, 11, 27), 100.0)], []

    class Mfapi:
        def scheme_list(self):
            return []

    monkeypatch.setattr(mds, "get_session", session_factory)
    svc = mds.MarketDataService(yahoo=Yahoo(), mfapi=Mfapi())
    monkeypatch.setattr(svc, "_targets", lambda: (["INFY"], {}, None))
    summary = svc.refresh(funds_only=True)
    assert "INFY.NS" not in asked                                   # stocks skipped
    assert set(summary.benchmarks) == set(Benchmark.ALL)            # Nifty refreshed


@pytest.mark.parametrize("today, expected", [
    (date(2026, 11, 29), date(2026, 11, 27)),   # Sunday -> Friday
    (date(2026, 11, 30), date(2026, 11, 27)),   # Monday -> Friday
    (date(2026, 12, 1), date(2026, 11, 30)),    # Tuesday -> Monday
])
def test_expected_nav_date_skips_weekends(today, expected):
    from finance_tracker.services.advisor_tools.portfolio_tools import expected_latest_nav_date
    assert expected_latest_nav_date(today) == expected


# -- tax class and grandfathering ------------------------------------------------------

def test_funds_investing_abroad_are_international_and_non_equity(session_factory):
    from finance_tracker.services.fund_categories import FundCategoryResolver
    with session_factory() as s:
        s.add(MarketSeries(series_key=f"MF:{US}", kind="fund", name=US, source_id="1",
                           category="Equity Scheme - Sectoral/ Thematic"))
    with session_factory() as s:
        cat = FundCategoryResolver(s).resolve(US)
    assert (cat.sub_category, cat.asset_class, cat.source) == \
        ("International", "International", "fund name shows it invests abroad")


def test_grandfathered_cost_rule():
    from finance_tracker.services.grandfathering import grandfathered_cost
    assert grandfathered_cost(100, 1000, 15, 2000) == 1500     # FMV above cost, below sale value
    assert grandfathered_cost(100, 1000, 15, 1200) == 1200     # capped at the sale value
    assert grandfathered_cost(100, 1800, 15, 2000) == 1800     # actual cost higher: keep it


def test_saved_fmv_is_the_last_nav_on_or_before_31_jan_2018(session_factory):
    from finance_tracker.services.grandfathering import load_grandfathered_navs, save_grandfathered_nav
    hist = [(date(2018, 1, 30), 14.0), (date(2018, 1, 31), 15.0), (date(2018, 2, 1), 16.0)]
    with session_factory() as s:
        assert save_grandfathered_nav(s, DSP, hist, 123, datetime.now())
        assert not save_grandfathered_nav(s, "New Fund", [(date(2020, 1, 1), 10.0)], 9, datetime.now())
    with session_factory() as s:
        assert load_grandfathered_navs(s) == {DSP.lower(): 15.0}


def _tax_db(session_factory, with_fmv: bool):
    with session_factory() as s:
        s.add(Account(id=4, name="Kuvera Portfolio", institution="Kuvera", owner="Dhara", account_type="mf_folio"))
        s.add(MFHolding(account_id=4, scheme_code="x", scheme_name=DSP, folio_number="F1", units=Decimal("100"),
                        avg_nav=Decimal("10"), invested_amount=Decimal("1000"), last_updated=date(2026, 11, 1)))
        s.add(MFTransaction(folio_number="F1", scheme_name=DSP, txn_date=date(2017, 6, 1), amount=Decimal("1000"),
                            units=Decimal("100"), order_type="buy", nav=Decimal("10")))
        s.add(MarketSeries(series_key=f"MF:{DSP}", kind="fund", name=DSP, source_id="2",
                           category="Equity Scheme - Focused Fund"))
        if with_fmv:
            s.add(GrandfatheredNav(scheme_name=DSP, nav=Decimal("15"), nav_date=date(2018, 1, 31), amfi_code=2,
                                   updated_at=datetime.now()))


@pytest.mark.parametrize("with_fmv, gain, applied", [(True, 500, True), (False, 1000, False)])
def test_positions_use_grandfathered_cost_and_amfi_tax_class(session_factory, monkeypatch, with_fmv, gain, applied):
    from finance_tracker.services import tax_lot_calculator as tlc
    monkeypatch.setattr(tlc, "get_session", session_factory)
    _tax_db(session_factory, with_fmv)
    tax = tlc.TaxLotCalculator().calculate({("F1", DSP): 20.0}, as_of=date(2026, 11, 29))
    p = tax.positions[0]
    assert p.tax_class == "equity" and p.tax_class_assumed is False     # from the AMFI category
    assert p.lt_gain == pytest.approx(gain)                              # 2000 value - 1500 or 1000 cost
    assert p.grandfathering_applied is applied and p.grandfathering_missing is (not applied)
