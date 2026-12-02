"""
Tests for the Zerodha tradebook import: duplicate handling across files and
re-imports, trade key uniqueness, segment filtering and holdings rebuild.
Uses an in-memory SQLite database.
"""

from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from finance_tracker.database import Base
from finance_tracker.models import Account
from finance_tracker.models.investment import StockHolding, StockTransaction
from finance_tracker.services.stock_import_service import StockImportService

HEADER = "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time"


def isin_for(symbol: str) -> str:
    return "INE" + symbol[:6].upper().ljust(6, "X") + "01"


def row(symbol, trade_date, exchange, trade_type, qty, price, trade_id, segment="EQ", isin=None):
    isin = isin_for(symbol) if isin is None else isin
    return f"{symbol},{isin},{trade_date},{exchange},{segment},EQ,{trade_type},false,{qty},{price},{trade_id},1000{trade_id},{trade_date}T10:00:00"


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def session_factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    with Session() as s:
        s.add(Account(id=11, name="Zerodha KP0268", institution="Zerodha", owner="Dhara", account_type="demat"))
        s.commit()

    @contextmanager
    def factory():
        session = Session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return factory


@pytest.fixture
def service(session_factory):
    return StockImportService(session_factory=session_factory)


@pytest.fixture
def write_csv(tmp_path):
    def _write(name, rows, header=HEADER):
        path = tmp_path / name
        path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
        return path, name
    return _write


def count_trades(session_factory) -> int:
    with session_factory() as s:
        return s.execute(select(func.count(StockTransaction.id))).scalar()


def holdings(session_factory) -> dict:
    with session_factory() as s:
        return {
            (h.symbol, h.exchange): (Decimal(h.quantity), Decimal(h.avg_buy_price))
            for h in s.execute(select(StockHolding)).scalars()
        }


# ── Duplicates ────────────────────────────────────────────────────────────────

def test_first_import_inserts_all(service, write_csv, session_factory):
    f = write_csv("fy25.csv", [
        row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001"),
        row("TCS", "2025-05-02", "NSE", "buy", 2, 3500, "1002"),
    ])
    s = service.import_files([f], account_id=11)
    assert s.success
    assert s.transactions_inserted == 2
    assert count_trades(session_factory) == 2


def test_reimport_same_file_inserts_nothing(service, write_csv, session_factory):
    f = write_csv("fy25.csv", [row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001")])
    service.import_files([f], account_id=11)
    s = service.import_files([f], account_id=11)
    assert s.transactions_inserted == 0
    assert s.files[0].already_imported == 1
    assert count_trades(session_factory) == 1


def test_overlapping_files_in_one_batch(service, write_csv, session_factory):
    shared = row("INFY", "2025-06-30", "NSE", "buy", 5, 1550, "2001")
    a = write_csv("apr_jun.csv", [row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001"), shared])
    b = write_csv("jun_sep.csv", [shared, row("INFY", "2025-09-01", "NSE", "sell", 3, 1600, "3001")])
    s = service.import_files([a, b], account_id=11)
    assert s.transactions_inserted == 3
    assert s.files[1].already_imported == 1
    assert count_trades(session_factory) == 3


def test_repeated_row_within_file_is_skipped(service, write_csv, session_factory):
    r = row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001")
    s = service.import_files([write_csv("dup.csv", [r, r])], account_id=11)
    assert s.transactions_inserted == 1
    assert s.files[0].duplicates_in_file == 1


def test_same_trade_id_on_other_exchange_or_day_is_kept(service, write_csv, session_factory):
    s = service.import_files([write_csv("ids.csv", [
        row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "555"),
        row("INFY", "2025-04-02", "BSE", "buy", 4, 1501, "555"),
        row("TCS", "2026-01-15", "NSE", "buy", 1, 3400, "555"),
    ])], account_id=11)
    assert s.transactions_inserted == 3
    assert count_trades(session_factory) == 3


def test_conflicting_trade_is_flagged_not_imported(service, write_csv, session_factory):
    service.import_files([write_csv("a.csv", [row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001")])], 11)
    s = service.import_files([write_csv("b.csv", [row("INFY", "2025-04-02", "NSE", "buy", 12, 1500, "1001")])], 11)
    assert s.transactions_inserted == 0
    assert s.files[0].conflicts == 1
    assert any("different details" in w for w in s.warnings)


# ── File handling ─────────────────────────────────────────────────────────────

def test_non_equity_segment_rows_are_skipped(service, write_csv):
    s = service.import_files([write_csv("mixed.csv", [
        row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001"),
        row("NIFTY25APRFUT", "2025-04-02", "NFO", "buy", 75, 22000, "1002", segment="FO"),
    ])], account_id=11)
    assert s.transactions_inserted == 1
    assert s.files[0].skipped_segment == 1


def test_title_case_headers_and_day_first_dates(service, write_csv, session_factory):
    header = "Symbol,ISIN,Trade Date,Exchange,Segment,Series,Trade Type,Auction,Quantity,Price,Trade ID,Order ID,Order Execution Time"
    s = service.import_files([write_csv("old.csv", [
        "INFY,INE009A01021,02-04-2019,NSE,EQ,EQ,buy,false,10,700,9001,1,02-04-2019 10:00:00",
    ], header=header)], account_id=11)
    assert s.transactions_inserted == 1


def test_xlsx_is_rejected_with_clear_message(service, tmp_path):
    path = tmp_path / "tradebook.xlsx"
    path.write_bytes(b"not a csv")
    s = service.import_files([(path, path.name)], account_id=11)
    assert not s.success
    assert "CSV" in s.errors[0]


def test_wrong_file_reports_missing_columns(service, write_csv):
    s = service.import_files([write_csv("bank.csv", ["a,b"], header="date,amount")], account_id=11)
    assert not s.success
    assert "missing columns" in s.errors[0]


def test_bad_row_is_skipped_and_reported(service, write_csv):
    s = service.import_files([write_csv("bad.csv", [
        row("INFY", "2025-04-02", "NSE", "buy", 10, 1500, "1001"),
        row("TCS", "not-a-date", "NSE", "buy", 1, 3500, "1002"),
    ])], account_id=11)
    assert s.transactions_inserted == 1
    assert s.files[0].invalid == 1


def test_unknown_account_is_an_error(service, write_csv):
    s = service.import_files([write_csv("a.csv", [row("INFY", "2025-04-02", "NSE", "buy", 1, 1, "1")])], account_id=999)
    assert not s.success


# ── Holdings ──────────────────────────────────────────────────────────────────

def test_holdings_use_fifo_cost(service, write_csv, session_factory):
    service.import_files([write_csv("h.csv", [
        row("INFY", "2025-04-02", "NSE", "buy", 10, 100, "1"),
        row("INFY", "2025-05-02", "NSE", "buy", 10, 200, "2"),
        row("INFY", "2025-06-02", "NSE", "sell", 5, 300, "3"),
        row("TCS", "2025-04-02", "NSE", "buy", 2, 3000, "4"),
        row("TCS", "2025-07-02", "NSE", "sell", 2, 3200, "5"),
    ])], account_id=11)
    h = holdings(session_factory)
    # The sale uses the oldest shares: 5 x 100 + 10 x 200 remain
    qty, avg = h[("INFY", "NSE")]
    assert qty == Decimal("15") and round(avg, 2) == Decimal("166.67")
    assert ("TCS", "NSE") not in h


def test_same_day_buy_then_sell_is_not_oversold(service, write_csv, session_factory):
    # Sell listed first in the file, buy later the same day
    s = service.import_files([write_csv("intraday.csv", [
        row("INFY", "2025-04-02", "NSE", "sell", 5, 110, "2"),
        row("INFY", "2025-04-02", "NSE", "buy", 5, 100, "1"),
    ])], account_id=11)
    assert not any("were held" in w for w in s.warnings)


def test_sell_without_buy_history_warns(service, write_csv, session_factory):
    s = service.import_files([write_csv("partial.csv", [
        row("INFY", "2025-04-02", "NSE", "sell", 5, 1500, "1"),
        row("INFY", "2025-05-02", "NSE", "buy", 3, 1400, "2"),
    ])], account_id=11)
    assert any("only 0 were held" in w for w in s.warnings)
    assert holdings(session_factory)[("INFY", "NSE")][0] == Decimal("3")


def test_float_noise_in_price_is_still_a_duplicate(service, write_csv, session_factory):
    # Zerodha exports prices such as 221.399994; the column stores 4 decimals
    f = write_csv("noise.csv", [row("ITCHOTELS", "2025-07-03", "BSE", "sell", 1, "221.399994", "3740600")])
    service.import_files([f], account_id=11)
    s = service.import_files([f], account_id=11)
    assert s.files[0].already_imported == 1
    assert s.files[0].conflicts == 0



def test_buy_on_nse_sell_on_bse_is_one_holding(service, write_csv, session_factory):
    # Demat shares are not tied to an exchange
    s = service.import_files([write_csv("cross.csv", [
        row("ADANIENT", "2023-03-17", "NSE", "buy", 17, 2000, "1"),
        row("ADANIENT", "2024-04-19", "BSE", "buy", 3, 3000, "2"),
        row("ADANIENT", "2025-12-16", "BSE", "sell", 20, 2500, "3"),
        row("TCS", "2022-09-23", "BSE", "buy", 10, 3000, "4"),
        row("TCS", "2025-10-09", "NSE", "sell", 4, 3200, "5"),
    ])], account_id=11)
    assert not any("were held" in w for w in s.warnings)
    h = holdings(session_factory)
    assert ("ADANIENT", "NSE") not in h and ("ADANIENT", "BSE") not in h
    assert h[("TCS", "NSE")] == (Decimal("6"), Decimal("3000"))



def test_missing_isin_on_some_rows_still_one_holding(service, write_csv, session_factory):
    s = service.import_files([write_csv("mixed_isin.csv", [
        row("INFY", "2022-09-16", "NSE", "buy", 10, 1400, "1", isin=""),
        row("INFY", "2024-10-25", "BSE", "sell", 10, 1800, "2"),
    ])], account_id=11)
    assert not any("were held" in w for w in s.warnings)
    assert ("INFY", "NSE") not in holdings(session_factory)


# ── Corporate actions ─────────────────────────────────────────────────────────

def add_action(session_factory, **kw):
    from datetime import date as _date
    from finance_tracker.models.corporate_action import StockCorporateAction
    with session_factory() as s:
        s.add(StockCorporateAction(**{"action_type": "split", **kw}))


def test_split_with_isin_change_multiplies_quantity(service, write_csv, session_factory):
    from datetime import date as _date
    add_action(session_factory, symbol="TATASTEEL", old_isin="INE081A01012", new_isin="INE081A01020",
               ex_date=_date(2022, 7, 28), multiplier=Decimal("10"))
    s = service.import_files([write_csv("tata.csv", [
        row("TATASTEEL", "2022-06-28", "NSE", "buy", 7, 880, "1", isin="INE081A01012"),
        row("TATASTEEL", "2022-09-08", "BSE", "buy", 36, 110, "2", isin="INE081A01020"),
        row("TATASTEEL", "2022-10-18", "NSE", "sell", 12, 100, "3", isin="INE081A01020"),
    ])], account_id=11)
    assert s.success and not s.warnings
    qty, avg = holdings(session_factory)[("TATASTEEL", "NSE")]
    # 70 split shares (at 88) + 36 bought - 12 sold from the oldest (split) shares
    assert qty == Decimal("94")
    assert round(avg, 2) == round((Decimal(58 * 88) + Decimal(36 * 110)) / 94, 2)


def test_bonus_without_isin_change(service, write_csv, session_factory):
    from datetime import date as _date
    add_action(session_factory, symbol="INFY", old_isin=isin_for("INFY"), new_isin=None,
               action_type="bonus", ex_date=_date(2024, 1, 10), multiplier=Decimal("2"))
    service.import_files([write_csv("bonus.csv", [
        row("INFY", "2023-05-02", "NSE", "buy", 10, 1400, "1"),
        row("INFY", "2024-06-02", "NSE", "sell", 15, 1500, "2"),
    ])], account_id=11)
    # FIFO sells the 10 original shares, then 5 of the nil-cost bonus shares
    assert holdings(session_factory)[("INFY", "NSE")] == (Decimal("5"), Decimal("0"))


def test_unrecorded_isin_change_is_merged_with_warning(service, write_csv, session_factory):
    s = service.import_files([write_csv("unlinked.csv", [
        row("ADANIPOWER", "2024-03-21", "NSE", "buy", 6, 555, "1", isin="INE814H01011"),
        row("ADANIPOWER", "2025-10-31", "NSE", "buy", 30, 156, "2", isin="INE814H01029"),
    ])], account_id=11)
    assert any("more than one ISIN" in w for w in s.warnings)
    assert holdings(session_factory)[("ADANIPOWER", "NSE")][0] == Decimal("36")


def test_demerger_credits_new_shares_and_splits_cost(service, write_csv, session_factory):
    from datetime import date as _date
    add_action(session_factory, symbol="ITC", old_isin="INE154A01025", new_isin="INE379A01028",
               new_symbol="ITCHOTELS", action_type="demerger", ex_date=_date(2025, 1, 6),
               multiplier=Decimal("0.1"), cost_share=Decimal("0.1351"))
    s = service.import_files([write_csv("itc.csv", [
        row("ITC", "2024-03-21", "NSE", "buy", 16, 400, "1", isin="INE154A01025"),
        row("ITCHOTELS", "2025-07-03", "BSE", "sell", 1, 221.4, "2", isin="INE379A01028"),
    ])], account_id=11)
    assert not any("were held" in w for w in s.warnings)
    h = holdings(session_factory)
    qty, avg = h[("ITC", "NSE")]
    assert qty == Decimal("16")
    assert round(qty * avg, 2) == round(Decimal(16 * 400) * Decimal("0.8649"), 2)
    assert ("ITCHOTELS", "NSE") not in h   # 1.6 entitled, 1 credited, 1 sold


def test_merger_converts_whole_shares_and_renames(service, write_csv, session_factory):
    from datetime import date as _date
    add_action(session_factory, symbol="HDFC", old_isin="INE001A01036", new_isin="INE040A01034",
               new_symbol="HDFCBANK", action_type="merger", ex_date=_date(2023, 7, 13),
               multiplier=Decimal("1.68"))
    s = service.import_files([write_csv("hdfc.csv", [
        row("HDFC", "2022-10-03", "NSE", "buy", 6, 2500, "1", isin="INE001A01036"),
        row("HDFCBANK", "2024-12-06", "NSE", "buy", 1, 1800, "2", isin="INE040A01034"),
    ])], account_id=11)
    assert s.success and not s.warnings
    h = holdings(session_factory)
    assert ("HDFC", "NSE") not in h
    qty, avg = h[("HDFCBANK", "NSE")]
    # 6 x 1.68 = 10.08 -> 10 shares; cost of the 0.08 fraction goes with the cash
    assert qty == Decimal("11")
    assert round(qty * avg, 2) == round(Decimal(6 * 2500) * Decimal(10) / Decimal("10.08") + 1800, 2)


# ── External trades (buybacks) ────────────────────────────────────────────────

EQX_HEADER = HEADER + ",expiry_date"


def test_buyback_from_external_trades_file_closes_the_holding(service, write_csv, session_factory):
    buy = write_csv("eq.csv", [row("BAJAJ-AUTO", "2024-01-10", "NSE", "buy", 1, 7065, "3067663", isin="INE917I01010")])
    eqx = write_csv("tradebook-KP0268-EQX.csv", [
        "BAJAJ-AUTO,,2024-03-19,UNKNOWN,EQ,EQ,sell,false,1.000000,10000.000000,BUYBACK,BUYBACK,2024-03-19T16:44:00",
    ], header=EQX_HEADER)
    service.import_files([buy], account_id=11)
    s = service.import_files([eqx], account_id=11)
    assert s.success and s.transactions_inserted == 1
    assert ("BAJAJ-AUTO", "NSE") not in holdings(session_factory)        # sold in the buyback
    with session_factory() as ses:
        t = ses.execute(select(StockTransaction).where(StockTransaction.exchange == "UNKNOWN")).scalar_one()
    assert t.trade_id == "BUYBACK-BAJAJ-AUTO-1-10000-202403191644"
    again = service.import_files([eqx], account_id=11)                   # re-import is skipped
    assert again.transactions_inserted == 0 and count_trades(session_factory) == 2


def test_two_buybacks_on_one_day_are_both_kept(service, write_csv, session_factory):
    eqx = write_csv("eqx.csv", [
        "TCS,,2024-03-19,UNKNOWN,EQ,EQ,sell,false,2,4150,BUYBACK,BUYBACK,2024-03-19T16:44:00",
        "INFY,,2024-03-19,UNKNOWN,EQ,EQ,sell,false,5,1850,BUYBACK,BUYBACK,2024-03-19T16:44:00",
    ], header=EQX_HEADER)
    s = service.import_files([eqx], account_id=11)
    assert s.transactions_inserted == 2


def test_long_external_ids_fit_the_column():
    from decimal import Decimal as D
    from finance_tracker.services.zerodha_tradebook_reader import external_trade_id
    tid = external_trade_id("TRANSFER_IN_FROM_OTHER_BROKER", "SOMEVERYLONGSYMBOLNAME", D("123.5"), D("4567.25"),
                            "2024-03-19T16:44:00")
    assert len(tid) <= 50 and tid.startswith("TRANSFER_IN")
    assert tid == external_trade_id("TRANSFER_IN_FROM_OTHER_BROKER", "SOMEVERYLONGSYMBOLNAME", D("123.5"),
                                    D("4567.25"), "2024-03-19T16:44:00")


# ── Bonus issues ──────────────────────────────────────────────────────────────

def test_bonus_credits_whole_shares_even_when_sold_on_the_record_date(service, write_csv, session_factory):
    from datetime import date as _d
    from finance_tracker.models.corporate_action import StockCorporateAction
    isin = isin_for("CONCOR")
    with session_factory() as s:
        s.add(StockCorporateAction(symbol="CONCOR", old_isin=isin, new_isin=None, ex_date=_d(2025, 7, 4),
                                   action_type="bonus", multiplier=Decimal("1.25"), notes="1:4"))
    f = write_csv("concor.csv", [
        row("CONCOR", "2024-01-23", "NSE", "buy", 7, 800, "1"),
        row("CONCOR", "2025-07-04", "BSE", "sell", 7, 598, "2"),       # sold on the record date
        row("CONCOR", "2025-11-07", "NSE", "buy", 29, 530, "3"),
    ])
    service.import_files([f], account_id=11)
    qty, avg = holdings(session_factory)[("CONCOR", "NSE")]
    assert qty == 30                                                    # 7 // 4 = 1 bonus share + 29


VEDANTA_SPLIT = (("VOGL", "INE704J01044", "0.2149"), ("VEDPOWER", "INE694L01019", "0.1223"),
                 ("VAML", "INE1CDF01017", "0.0715"), ("VISL", "INE1CLE01013", "0.0679"))


def test_demerger_into_several_companies_splits_cost_as_published(service, write_csv, session_factory):
    from datetime import date as _date
    for symbol, isin, share in VEDANTA_SPLIT:
        add_action(session_factory, symbol="VEDL", old_isin="INE205A01025", new_isin=isin, new_symbol=symbol,
                   action_type="demerger", ex_date=_date(2026, 4, 30), multiplier=Decimal("1"),
                   cost_share=Decimal(share))
    service.import_files([write_csv("vedl.csv", [
        row("VEDL", "2023-01-27", "NSE", "buy", 100, 300, "1", isin="INE205A01025"),
    ])], account_id=11)
    h = holdings(session_factory)
    cost = {sym: qty * avg for (sym, _), (qty, avg) in h.items()}
    assert {sym: qty for (sym, _), (qty, _) in h.items()} == {
        "VEDL": 100, "VOGL": 100, "VEDPOWER": 100, "VAML": 100, "VISL": 100}
    for symbol, _, share in VEDANTA_SPLIT:
        assert round(cost[symbol], 2) == round(Decimal(30000) * Decimal(share), 2)
    assert round(cost["VEDL"], 2) == round(Decimal(30000) * Decimal("0.5234"), 2)


def test_symbol_change_renames_holding(service, write_csv, session_factory):
    from datetime import date as _date
    add_action(session_factory, symbol="LTIM", old_isin="INE214T01019", new_isin=None, new_symbol="LTM",
               action_type="symbol_change", ex_date=_date(2026, 2, 27), multiplier=Decimal("1"))
    service.import_files([write_csv("ltim.csv", [
        row("LTIM", "2023-07-05", "NSE", "buy", 4, 5000, "1", isin="INE214T01019"),
    ])], account_id=11)
    assert holdings(session_factory) == {("LTM", "NSE"): (Decimal("4"), Decimal("5000"))}


def test_upgrade_action_key_keeps_rows_and_allows_several_demergers():
    from datetime import date as _date
    from sqlalchemy import text
    from sqlalchemy.pool import StaticPool
    from finance_tracker.models.corporate_action import StockCorporateAction
    from finance_tracker.services.corporate_actions import upgrade_action_key
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool)
    with engine.begin() as c:
        c.execute(text(
            "CREATE TABLE stock_corporate_actions (id INTEGER PRIMARY KEY, symbol VARCHAR(30) NOT NULL, "
            "old_isin VARCHAR(20) NOT NULL, new_isin VARCHAR(20), ex_date DATE NOT NULL, "
            "action_type VARCHAR(20) NOT NULL, multiplier NUMERIC(12,6) NOT NULL, new_symbol VARCHAR(30), "
            "cost_share NUMERIC(8,6), notes VARCHAR(300), "
            "CONSTRAINT uq_corporate_action UNIQUE (old_isin, ex_date))"))
        c.execute(text("INSERT INTO stock_corporate_actions VALUES "
                       "(1, 'ITC', 'INE154A01025', 'INE379A01028', '2025-01-06', 'demerger', 0.1, "
                       "'ITCHOTELS', 0.1351, 'x')"))
    assert upgrade_action_key(engine) is True
    assert upgrade_action_key(engine) is False
    Session = sessionmaker(bind=engine)
    with Session() as s:
        for symbol, isin, share in VEDANTA_SPLIT:
            s.add(StockCorporateAction(symbol="VEDL", old_isin="INE205A01025", new_isin=isin, new_symbol=symbol,
                                       action_type="demerger", ex_date=_date(2026, 4, 30),
                                       multiplier=Decimal("1"), cost_share=Decimal(share)))
        s.commit()
        assert s.query(StockCorporateAction).count() == 5


def test_same_day_sale_and_purchase_are_netted_like_zerodha(service, write_csv, session_factory):
    # Sold 30 and bought 10 the same day: 10 are intraday, the delivery sale of 20
    # uses the oldest shares, and the shares bought before that day are kept
    s = service.import_files([write_csv("net.csv", [
        row("BANKBARODA", "2022-09-06", "NSE", "buy", 20, 135, "1"),
        row("BANKBARODA", "2024-10-25", "NSE", "buy", 20, 236, "2"),
        row("BANKBARODA", "2026-09-03", "NSE", "sell", 30, 240, "3"),
        row("BANKBARODA", "2026-09-03", "NSE", "buy", 10, 241, "4"),
    ])], account_id=11)
    assert not s.warnings
    qty, avg = holdings(session_factory)[("BANKBARODA", "NSE")]
    assert qty == Decimal("20") and avg == Decimal("236")


def test_net_same_day_splits_intraday_from_delivery():
    from finance_tracker.services.trade_netting import net_same_day
    from finance_tracker.services.fifo_engine import Trade
    from datetime import date as _date
    day = _date(2023, 12, 13)
    nets = net_same_day([Trade("TCS", day, 1, "sell", 17, 17 * 4150), Trade("TCS", day, 2, "buy", 2, 7000)])
    assert len(nets) == 1 and nets[0].side == "sell" and nets[0].qty == 15 and nets[0].intraday_qty == 2
