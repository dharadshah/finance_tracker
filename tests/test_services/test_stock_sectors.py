"""Tests for stock sector allocation: targets on the invested amount, the sector of each
stock, current allocation and the API."""

from contextlib import contextmanager
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.investment import StockHolding, StockPriceHistory
from finance_tracker.models.market_data import MarketPriceHistory
from finance_tracker.models.stock_sector import StockSectorAssignment  # noqa: F401  (registers the tables)

PLAN = {"Banking": 5, "Finance": 5, "FMCG": 10, "Pharma / Healthcare": 10, "Energy": 5,
        "Metals & Mining": 5, "Infrastructure / Capital Goods": 5, "Solar & BESS Manufacturing": 10,
        "Auto": 5, "Consumer / Other": 5, "IT / Technology": 5, "Semiconductors": 10,
        "GoldBEES": 5, "SilverBEES": 5, "JuniorBEES": 10}


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    with Session() as s:
        s.add(Account(id=11, name="Zerodha", institution="Zerodha", owner="Dhara", account_type="demat"))
        for sym, ex, qty, avg in [("HDFCBANK", "NSE", 50, 1000), ("HDFCBANK", "BSE", 10, 1000),
                                  ("TCS", "NSE", 10, 3000), ("GOLDBEES", "NSE", 100, 100), ("NEWCO", "NSE", 10, 100)]:
            s.add(StockHolding(account_id=11, symbol=sym, exchange=ex, quantity=Decimal(qty),
                               avg_buy_price=Decimal(avg), last_updated=date(2026, 11, 1)))
        s.add(StockPriceHistory(symbol="TCS", exchange="NSE", price_date=date(2026, 11, 20), close_price=Decimal("3300")))
        s.add(MarketPriceHistory(series_key="STOCK:TCS", price_date=date(2026, 11, 27), close=Decimal("3600")))
        s.commit()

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


def test_plan_adds_up_and_is_seeded_once(session_factory):
    from finance_tracker.constants.stock_sectors import SEED_SECTOR_TARGETS, StockSector
    from finance_tracker.services.stock_sectors import load_sector_targets, seed_sector_targets
    assert sum(SEED_SECTOR_TARGETS["Dhara"].values()) == 100 and set(PLAN) == set(StockSector.ALL)
    with session_factory() as s:
        assert seed_sector_targets(s)["Dhara"]["Semiconductors"] == 10
    with session_factory() as s:
        assert seed_sector_targets(s)["Dhara"] is None
        assert load_sector_targets(s, "Dhara") == {k: float(v) for k, v in PLAN.items()}


def test_targets_must_be_known_sectors_and_add_up(session_factory):
    from finance_tracker.services.stock_sectors import SectorTargetError, save_sector_targets
    with session_factory() as s:
        with pytest.raises(SectorTargetError, match="add up to 100"):
            save_sector_targets(s, "Dhara", {"Banking": 50})
        with pytest.raises(SectorTargetError, match="Unknown sector"):
            save_sector_targets(s, "Dhara", {"Crypto": 100})


def test_allocation_uses_invested_amount_and_latest_price(session_factory):
    from finance_tracker.services.stock_sectors import load_stock_positions, sector_allocation
    with session_factory() as s:
        out = sector_allocation("Dhara", load_stock_positions(s, "Dhara"), {k: float(v) for k, v in PLAN.items()})
    # invested: HDFCBANK 60 x 1000 (NSE + BSE), TCS 30,000, GOLDBEES 10,000, NEWCO 1,000 -> 101,000
    assert out["total_invested"] == 101000
    rows = {r["sector"]: r for r in out["sectors"]}
    assert rows["Banking"]["invested"] == 60000 and rows["Banking"]["invested_pct"] == pytest.approx(59.41, abs=0.01)
    assert rows["Banking"]["gap_value"] == pytest.approx(60000 - 5050)
    assert rows["IT / Technology"]["current_value"] == 36000          # newest price, from the market data cache
    assert rows["Semiconductors"]["invested"] == 0 and rows["Semiconductors"]["gap_pct"] == -10
    assert rows["Unassigned"]["symbols"] == ["NEWCO"] and rows["Unassigned"]["target_pct"] is None
    hdfc = next(x for x in out["stocks"] if x["symbol"] == "HDFCBANK")
    assert hdfc["quantity"] == 60 and hdfc["sector_source"] == "suggested"


def test_your_sector_wins_and_can_be_reset(session_factory):
    from finance_tracker.services.stock_sectors import SectorResolver, SectorTargetError, set_stock_sector
    with session_factory() as s:
        set_stock_sector(s, "NEWCO", "Semiconductors")
    with session_factory() as s:
        assert SectorResolver(s).resolve("NEWCO") == ("Semiconductors", "set by you")
        set_stock_sector(s, "NEWCO", None)
    with session_factory() as s:
        assert SectorResolver(s).resolve("NEWCO") == ("Unassigned", "not assigned")
        with pytest.raises(SectorTargetError):
            set_stock_sector(s, "TCS", "Space")


def test_sector_api(session_factory, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import stocks
    monkeypatch.setattr(stocks, "get_session", session_factory)
    app = FastAPI()
    app.include_router(stocks.router)
    c = TestClient(app)
    assert c.put("/api/stocks/sector-targets?owner=Dhara", json={"targets": {"Banking": 90}}).status_code == 400
    ok = c.put("/api/stocks/sector-targets?owner=Dhara", json={"targets": PLAN})
    assert ok.status_code == 200 and ok.json()["targets_set"]
    moved = c.put("/api/stocks/sector-assignments/NEWCO?owner=Dhara", json={"sector": "Semiconductors"}).json()
    semis = next(r for r in moved["sectors"] if r["sector"] == "Semiconductors")
    assert semis["symbols"] == ["NEWCO"] and all(r["sector"] != "Unassigned" for r in moved["sectors"])


def test_holdings_api_includes_the_sector(session_factory, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from finance_tracker.api.routers import stocks
    monkeypatch.setattr(stocks, "get_session", session_factory)
    app = FastAPI()
    app.include_router(stocks.router)
    rows = TestClient(app).get("/api/stocks/holdings?owner=Dhara").json()
    by_symbol = {r["symbol"]: r["sector"] for r in rows}
    assert by_symbol["HDFCBANK"] == "Banking" and by_symbol["GOLDBEES"] == "GoldBEES"
    assert by_symbol["NEWCO"] == "Unassigned"
