"""
Stock and mutual fund analysis (the numbers behind the Stock Analysis and MF
Portfolio Analysis pages). Ported from Dhara_portfolio.py, but reading the
tracker's own tables instead of the Excel workbook:

- stocks: stock_transactions + stock_corporate_actions, prices from the market
  data cache (Yahoo), falling back to stock_price_history, then the last trade
- funds: mf_transactions (Kuvera buys/sells and NJ India redemptions), NAVs from
  the market data cache (mfapi.in), falling back to the last Kuvera NAV
- the Nifty 50 for every comparison, from the cache (NIFTYBEES or ^NSEI)
"""

import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.corporate_actions import CorporateActionType
from finance_tracker.constants.portfolio_analysis import (
    CATEGORY_BEHIND_GAP,
    CATEGORY_ORDER,
    CHANGE_LOOKBACK_MONTHS,
    DIRECT_STOCKS_HOUSE,
    FUND_HOUSES,
    HIGH_VOLATILITY_CATEGORIES,
    LOTS_TURNING_LT_LIMIT,
    NON_EQUITY_ETF,
    NON_EQUITY_FUND,
    OBS_CONCENTRATION_PCT,
    OBS_CONCENTRATION_TOP,
    OBS_DOWN_1Y_PCT,
    OBS_DOWN_LIST_MAX,
    OBS_HIGH_VOL_SHARE,
    OBS_OVERLAP_MIN_FUNDS,
    OBS_TINY_MIN_COUNT,
    OBS_TINY_POSITION,
    OBS_TRAIL_GAP_PTS,
    OBS_TRAIL_LIST_MAX,
    OBS_TRAIL_MIN_YEARS,
    PERIODS,
    BUYBACK_DIVIDEND_FROM,
    RATE_CHANGE_DATE,
    SPLIT_MATCH_DAYS,
    STALE_PRICE_DAYS,
    AnalysisMessages as M,
    SaleTerm,
    Benchmark,
    MatchStatus,
)
from finance_tracker.database import get_session
from finance_tracker.models.account import Account
from finance_tracker.models.corporate_action import StockCorporateAction
from finance_tracker.models.investment import MFTransaction, StockPriceHistory, StockTransaction
from finance_tracker.constants.stock_import import BUYBACK_TRADE_ID
from finance_tracker.services.fund_categories import FundCategoryResolver
from finance_tracker.services.corporate_actions import remaining_cost_shares
from finance_tracker.services.fifo_engine import ActionKind, FifoAction, OpenLot, Sale, Trade, run_fifo
from finance_tracker.services.market_data_service import MarketDataRepository, fund_key, stock_key
from finance_tracker.services.mf_import_service import MFImportService
from finance_tracker.services.return_math import (
    NAN,
    Flows,
    PriceSeries,
    isnan,
    long_term_from,
    lot_returns,
    period_changes,
    pme_xirr,
    xirr,
)
from finance_tracker.services.stock_import_service import stock_key as holding_key
from finance_tracker.utils.dates import add_months, financial_year_label, financial_year_start


class AssetType:
    STOCKS = "stocks"
    FUNDS = "mutual-funds"
    ALL = (STOCKS, FUNDS)


class AnalysisError(Exception):
    pass


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def inr_short(x: float) -> str:
    if isnan(x):
        return "-"
    a, sign = abs(x), "-" if x < 0 else ""
    if a >= 1e7:
        return f"{sign}\u20b9{a / 1e7:.2f} Cr"
    if a >= 1e5:
        return f"{sign}\u20b9{a / 1e5:.2f} L"
    if a >= 1e3:
        return f"{sign}\u20b9{a / 1e3:.1f} K"
    return f"{sign}\u20b9{a:.0f}"


def fund_house(name: str) -> str:
    low = str(name).lower()
    for h in sorted(FUND_HOUSES, key=len, reverse=True):
        if low.startswith(h.lower() + " "):
            return h
    return str(name).split(" ")[0]


def fund_label(name: str) -> str:
    """'Quant Small Cap Growth Direct Plan' -> 'Quant Small Cap (D)'."""
    tag = " (D)" if re.search(r"\bdirect\b", name, re.I) else " (R)"
    s = re.sub(r"\b(growth|direct|regular|plan|option|fund)\b", " ", name, flags=re.I)
    return re.sub(r"\s+", " ", s).strip() + tag


def stock_category(symbol: str) -> str:
    if NON_EQUITY_ETF.search(symbol):
        return "Non-equity ETF"
    if "BEES" in symbol or "ETF" in symbol:
        return "Equity ETF"
    return "Stock"


def clean(x):
    """JSON-safe value: NaN / inf -> None, rounded floats."""
    if isinstance(x, float):
        return None if math.isnan(x) or math.isinf(x) else round(x, 4)
    return x


def tax_rules(fy_start_year: int) -> dict:
    """Listed equity shares and equity funds (sections 111A / 112A)."""
    if fy_start_year >= 2024:
        return {"st": 0.20, "lt": 0.125, "exempt": 125000.0}
    if fy_start_year >= 2018:
        return {"st": 0.15, "lt": 0.10, "exempt": 100000.0}
    return {"st": 0.15, "lt": 0.0, "exempt": 0.0}


# ------------------------------------------------------------------
# Inputs per asset type
# ------------------------------------------------------------------

@dataclass
class PriceInfo:
    price:  float
    source: str
    day:    date | None


@dataclass
class AssetInput:
    asset:        str
    trades:       list[Trade]
    actions:      list[FifoAction]
    display_name: dict[str, str]          # FIFO key -> holding name
    flows:        Flows
    prices:       dict[str, PriceInfo]    # holding name -> price
    series_keys:  dict[str, str]          # holding name -> market series key
    category:     dict[str, str]
    house:        dict[str, str]
    is_equity:    callable
    label:        callable
    notes:        list[str] = field(default_factory=list)
    matches:      list[dict] = field(default_factory=list)
    # Stocks: net same-day buys and sales first, as Zerodha does
    net_intraday: bool = False


class StockInputLoader:

    def load(self, session: Session, owner: str, repo: MarketDataRepository) -> AssetInput:
        account_ids = list(session.execute(
            select(Account.id).where(Account.owner == owner)).scalars())
        rows = list(session.execute(
            select(StockTransaction).where(StockTransaction.account_id.in_(account_ids))
            .order_by(StockTransaction.trade_date, StockTransaction.id)).scalars())

        isin_by_symbol = {r.symbol: r.isin for r in rows if r.isin}
        trades, display, last_trade_price, flows = [], {}, {}, []
        for i, r in enumerate(sorted(rows, key=lambda r: (r.trade_date, r.trade_type != "buy", r.id))):
            key = holding_key(r.isin or isin_by_symbol.get(r.symbol), r.symbol)
            qty, price = float(r.quantity), float(r.price)
            trades.append(Trade(key, r.trade_date, i, r.trade_type, qty, qty * price,
                                buyback=str(r.trade_id).upper().startswith(BUYBACK_TRADE_ID)))
            display[key] = r.symbol
            last_trade_price[key] = (price, r.trade_date)
            flows.append((r.trade_date, -qty * price if r.trade_type == "buy" else qty * price))

        actions = []
        rows = list(session.execute(select(StockCorporateAction)
                                    .order_by(StockCorporateAction.ex_date, StockCorporateAction.id)).scalars())
        for a, share in zip(rows, remaining_cost_shares(rows)):
            if a.action_type == CorporateActionType.SYMBOL_CHANGE:
                # Same ISIN and lots; only the name shown and priced changes
                key = holding_key(a.old_isin, a.symbol)
                if a.new_symbol and key in display:
                    display[key] = a.new_symbol
                continue
            actions.append(self._to_fifo_action(a, share))
            if a.new_isin and a.new_isin not in display:
                display[a.new_isin] = a.new_symbol or a.symbol

        symbols = sorted(set(display.values()))
        cached = repo.load_history([stock_key(s) for s in symbols],
                                   since=date.today() - timedelta(days=STALE_PRICE_DAYS * 4))
        fallback = self._fallback_prices(session, symbols)
        prices = {}
        for key, symbol in display.items():
            pts = cached.get(stock_key(symbol)) or []
            if pts:
                prices[symbol] = PriceInfo(pts[-1][1], "Yahoo", pts[-1][0])
            elif symbol in fallback:
                prices[symbol] = fallback[symbol]
            elif key in last_trade_price:
                p, d = last_trade_price[key]
                prices.setdefault(symbol, PriceInfo(p, "last trade (stale)", d))

        return AssetInput(
            asset=AssetType.STOCKS, trades=trades, actions=actions, display_name=display, flows=flows,
            prices=prices, series_keys={s: stock_key(s) for s in symbols},
            category={s: stock_category(s) for s in symbols},
            house={s: DIRECT_STOCKS_HOUSE for s in symbols},
            is_equity=lambda name: not NON_EQUITY_ETF.search(name),
            label=lambda name: name,
            net_intraday=True,
        )

    @staticmethod
    def _to_fifo_action(a: StockCorporateAction, remaining_share=None) -> FifoAction:
        ratio = float(a.multiplier)
        note = a.notes or ""
        label = a.action_type.replace("_", " ")
        if a.action_type == CorporateActionType.DEMERGER:
            return FifoAction(a.ex_date, ActionKind.DEMERGER, a.old_isin, a.new_isin, ratio,
                              float(remaining_share if remaining_share is not None else a.cost_share or 0),
                              note, label)
        if a.action_type == CorporateActionType.MERGER:
            return FifoAction(a.ex_date, ActionKind.MERGE, a.old_isin, a.new_isin, ratio, 0.0, note, label)
        if a.new_isin and a.new_isin != a.old_isin:
            return FifoAction(a.ex_date, ActionKind.RENAME, a.old_isin, a.new_isin, ratio, 0.0, note, label)
        if a.action_type == CorporateActionType.BONUS:
            return FifoAction(a.ex_date, ActionKind.BONUS, a.old_isin, None, ratio, 0.0, note, label)
        return FifoAction(a.ex_date, ActionKind.SPLIT, a.old_isin, None, ratio, 0.0, note, label)

    @staticmethod
    def _fallback_prices(session: Session, symbols: list[str]) -> dict[str, PriceInfo]:
        out = {}
        for r in session.execute(select(StockPriceHistory).where(StockPriceHistory.symbol.in_(symbols))
                                 .order_by(StockPriceHistory.price_date)).scalars():
            out[r.symbol] = PriceInfo(float(r.close_price), "daily price (no history cached)", r.price_date)
        return out


class FundInputLoader:

    def load(self, session: Session, owner: str, repo: MarketDataRepository) -> AssetInput:
        owns_kuvera = session.execute(
            select(Account.id).where(Account.institution == "Kuvera", Account.owner == owner)).first()
        rows = list(session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date, MFTransaction.id)).scalars()) if owns_kuvera else []

        known = {(r.folio_number, r.scheme_name): True for r in rows if r.order_type == "buy"}
        trades, display, flows, last_nav, notes = [], {}, [], {}, []
        ordered = sorted(rows, key=lambda r: (r.txn_date, r.order_type != "buy", r.id))
        for i, r in enumerate(ordered):
            qty, amount = abs(float(r.units or 0)), abs(float(r.amount or 0))
            if r.order_type in ("buy", "sell"):
                folio, scheme = r.folio_number, r.scheme_name
                side = r.order_type
                if r.current_nav:
                    last_nav[scheme] = float(r.current_nav)
            elif r.order_type is None and r.direction == "outflow":
                match = MFImportService._match_nj_outflow(r, known)
                if match is None:
                    continue
                folio, scheme = match
                side = "sell"
            else:
                continue
            key = f"{scheme} | {folio}"
            display[key] = scheme
            trades.append(Trade(key, r.txn_date, i, side, qty, amount))
            flows.append((r.txn_date, -amount if side == "buy" else amount))

        schemes = sorted(set(display.values()))
        keys = {s: fund_key(s) for s in schemes}
        info = repo.series_info(list(keys.values()))
        cached = repo.load_history(list(keys.values()), since=date.today() - timedelta(days=STALE_PRICE_DAYS * 4))
        categories = FundCategoryResolver(session)

        prices, category, house, matches = {}, {}, {}, []
        for s in schemes:
            series = info.get(keys[s])
            pts = cached.get(keys[s]) or []
            if pts and series and series.source_id:
                prices[s] = PriceInfo(pts[-1][1], "AMFI", pts[-1][0])
            elif s in last_nav:
                prices[s] = PriceInfo(last_nav[s], "Kuvera NAV (stale)", None)
            category[s] = categories.resolve(s).sub_category
            house[s] = fund_house(s)
            if series:
                matches.append({"scheme": s, "amfi_code": series.source_id, "amfi_name": series.source_name,
                                "status": series.match_status})

        def is_equity(name: str) -> bool:
            cat = category.get(name, "")
            return not NON_EQUITY_FUND.search(name) and cat not in ("International", "Gold", "Debt")

        return AssetInput(
            asset=AssetType.FUNDS, trades=trades, actions=[], display_name=display, flows=flows,
            prices=prices, series_keys=keys, category=category, house=house,
            is_equity=is_equity, label=fund_label, notes=notes, matches=matches,
        )


# ------------------------------------------------------------------
# Analysis
# ------------------------------------------------------------------

class PortfolioAnalysisService:

    def __init__(self):
        self._loaders = {AssetType.STOCKS: StockInputLoader(), AssetType.FUNDS: FundInputLoader()}

    def analyze(self, asset: str, owner: str, benchmark: str = Benchmark.TOTAL) -> dict:
        if asset not in AssetType.ALL:
            raise AnalysisError(M.BAD_ASSET)
        today = date.today()
        with get_session() as session:
            repo = MarketDataRepository(session)
            data = self._loaders[asset].load(session, owner, repo)
            bench_src = Benchmark.SOURCES.get(benchmark, Benchmark.SOURCES[Benchmark.TOTAL])
            bench = PriceSeries(repo.load_history([bench_src["key"]])[bench_src["key"]])
            fifo = run_fifo(data.trades, data.actions, data.net_intraday)
            names = {data.display_name.get(l.key, l.key) for l in fifo.lots}
            histories = repo.load_history([data.series_keys[n] for n in names if n in data.series_keys],
                                          since=add_months(today, -CHANGE_LOOKBACK_MONTHS))
            splits = repo.splits() if asset == AssetType.STOCKS else []
            has_cache = bool(repo.series_info())

        holdings = self._holdings(data, fifo, histories, bench, today)
        sales = self._sales(data, fifo)
        summary = self._summary(data, fifo, holdings, bench, today)
        result = {
            "asset": asset,
            "owner": owner,
            "as_of": today.isoformat(),
            "benchmark": {"basis": benchmark, "label": bench_src["label"], "available": len(bench) > 0,
                          "last_date": bench.last[0].isoformat() if bench.last else None},
            "periods": list(PERIODS),
            "summary": {k: clean(v) for k, v in summary.items()},
            "holdings": holdings,
            "gains_by_fy": self._gains_by_fy(sales),
            "current_fy": self._current_fy(sales, today),
            "sales": [self._sale_row(s) for s in sorted(sales, key=lambda s: s["sell_date"], reverse=True)],
            "lots_turning_long_term": self._lots_turning_lt(data, fifo, today),
            "category_gaps": self._category_gaps(holdings) if asset == AssetType.FUNDS else [],
            "observations": self._observations(asset, holdings, summary),
            "data_checks": self._data_checks(data, fifo, holdings, sales, bench, splits, has_cache, today),
            "applied_actions": [
                {"date": a.day.isoformat(), "action": a.kind,
                 "from": data.display_name.get(a.src, a.src), "to": data.display_name.get(a.dst, a.dst),
                 "qty_before": clean(a.qty_before), "note": a.note}
                for a in fifo.applied
            ],
            "fund_matches": data.matches,
        }
        return result

    def price_history(self, asset: str, owner: str, name: str, years: int) -> dict:
        if asset not in AssetType.ALL:
            raise AnalysisError(M.BAD_ASSET)
        today = date.today()
        since = add_months(today, -12 * years)
        with get_session() as session:
            repo = MarketDataRepository(session)
            data = self._loaders[asset].load(session, owner, repo)
            fifo = run_fifo(data.trades, data.actions, data.net_intraday)
            key = data.series_keys.get(name)
            points = repo.load_history([key], since=since).get(key, []) if key else []
        lots = [l for l in fifo.lots if data.display_name.get(l.key, l.key) == name]
        if not lots:
            raise AnalysisError(M.NAME_NOT_HELD.format(name=name))
        units = sum(l.qty for l in lots)
        cost = sum(l.cost for l in lots)
        return {
            "name": name,
            "label": data.label(name),
            "avg_cost": clean(cost / units) if units else None,
            "points": [{"date": d.isoformat(), "value": clean(v)} for d, v in points],
            "lots": [{"buy_date": l.buy_date.isoformat(), "unit_cost": clean(l.unit_cost), "cost": clean(l.cost),
                      "qty": clean(l.qty)} for l in sorted(lots, key=lambda l: l.buy_date) if l.buy_date >= since],
        }

    # ------------------------------------------------------------------
    # Holdings
    # ------------------------------------------------------------------

    def _holdings(self, data: AssetInput, fifo, histories, bench: PriceSeries, today: date) -> list[dict]:
        by_name: dict[str, list[OpenLot]] = defaultdict(list)
        for lot in fifo.lots:
            by_name[data.display_name.get(lot.key, lot.key)].append(lot)

        rows = []
        for name, lots in by_name.items():
            units = sum(l.qty for l in lots)
            inv = sum(l.cost for l in lots)
            pinfo = data.prices.get(name)
            price = pinfo.price if pinfo else NAN
            value = units * price if pinfo else NAN
            mine, ref = lot_returns([(l.buy_date, l.cost) for l in lots], value, bench, today)
            w_days = sum((today - l.buy_date).days * l.cost for l in lots) / inv if inv else NAN
            lt_lots = [l for l in lots if add_months(l.buy_date, 12) < today]
            st_lots = [l for l in lots if add_months(l.buy_date, 12) >= today]
            gain_of = (lambda ls: sum((price - l.unit_cost) * l.qty for l in ls)) if pinfo else (lambda ls: NAN)
            series = PriceSeries(histories.get(data.series_keys.get(name, ""), []) or [])
            stale = bool(pinfo and (pinfo.day is None or (today - pinfo.day).days > STALE_PRICE_DAYS))
            rows.append({
                "name": name,
                "label": data.label(name),
                "category": data.category.get(name, "Other"),
                "house": data.house.get(name, ""),
                "equity": bool(data.is_equity(name)),
                "units": clean(units),
                "avg_cost": clean(inv / units) if units else None,
                "price": clean(price),
                "price_source": pinfo.source if pinfo else "no price",
                "price_date": pinfo.day.isoformat() if pinfo and pinfo.day else None,
                "stale": stale or not pinfo,
                "value": clean(value),
                "invested": clean(inv),
                "gain": clean(value - inv),
                "gain_pct": clean((value / inv - 1) * 100) if inv else None,
                "purchase_date": (today - timedelta(days=w_days)).isoformat() if not isnan(w_days) else None,
                "first_buy": min(l.buy_date for l in lots).isoformat(),
                "years_held": clean(w_days / 365.25),
                "annualized": clean(mine),
                "bench": clean(ref),
                "under_1yr": bool(not isnan(w_days) and w_days < 365),
                "unreal_st": clean(gain_of(st_lots)),
                "unreal_lt": clean(gain_of(lt_lots)),
                "changes": {k: clean(v) for k, v in period_changes(series).items()} if len(series) else {},
                "has_history": len(series) > 0,
            })
        total = sum(r["value"] or 0 for r in rows)
        for r in rows:
            r["weight_pct"] = clean((r["value"] or 0) / total * 100) if total else None
        return sorted(rows, key=lambda r: r["value"] or 0, reverse=True)

    # ------------------------------------------------------------------
    # Summary and gains
    # ------------------------------------------------------------------

    def _sales(self, data: AssetInput, fifo) -> list[dict]:
        out = []
        for s in fifo.sales:
            name = data.display_name.get(s.key, s.key)
            out.append({
                "fy": financial_year_label(s.sell_date), "name": name, "label": data.label(name),
                "buy_date": s.buy_date, "sell_date": s.sell_date, "qty": s.qty, "cost": s.cost,
                "proceeds": s.proceeds, "gain": s.gain, "long_term": s.long_term,
                "unmatched": s.unmatched, "equity": bool(data.is_equity(name)),
                "buyback": s.buyback,
                "buyback_dividend": s.buyback and s.sell_date >= date(*BUYBACK_DIVIDEND_FROM),
            })
        return out

    @staticmethod
    def _capital_gain(s: dict) -> float:
        """The part of a sale's gain that is a capital gain: an exempt buyback adds nothing;
        a buyback from Oct 2024 adds its cost as a loss (the proceeds are dividend income)."""
        if not s["buyback"]:
            return s["gain"]
        return -(s["cost"] or 0.0) if s["buyback_dividend"] else 0.0

    @staticmethod
    def _sale_row(s: dict) -> dict:
        if s["buyback"]:
            term = SaleTerm.BUYBACK_DIVIDEND if s["buyback_dividend"] else SaleTerm.BUYBACK_EXEMPT
        else:
            term = SaleTerm.UNKNOWN if s["unmatched"] else (SaleTerm.LONG if s["long_term"] else SaleTerm.SHORT)
        return {
            "fy": s["fy"], "name": s["name"], "label": s["label"],
            "buy_date": s["buy_date"].isoformat() if s["buy_date"] else None,
            "sell_date": s["sell_date"].isoformat(), "qty": clean(s["qty"]),
            "cost": clean(s["cost"]) if s["cost"] is not None else None, "proceeds": clean(s["proceeds"]),
            "gain": clean(s["gain"]) if s["gain"] is not None else None, "term": term, "equity": s["equity"],
        }

    def _summary(self, data: AssetInput, fifo, holdings: list[dict], bench: PriceSeries, today: date) -> dict:
        value = sum(h["value"] or 0 for h in holdings)
        invested = sum(h["invested"] or 0 for h in holdings)
        flows = list(data.flows)
        # Proceeds from shares the data never shows being bought are not your money's return
        flows += [(s.sell_date, -s.proceeds) for s in fifo.sales if s.unmatched]
        all_flows = flows + ([(today, value)] if value > 0 else [])
        realized = sum(s.gain for s in fifo.sales if not s.unmatched and s.gain is not None)
        return {
            "value": value, "invested": invested, "gain": value - invested,
            "gain_pct": (value / invested - 1) * 100 if invested else NAN,
            "realized": realized, "xirr": xirr(all_flows),
            "bench_xirr": pme_xirr(flows, bench, today) if flows else NAN,
        }

    def _gains_by_fy(self, sales: list[dict]) -> list[dict]:
        by_fy = defaultdict(list)
        for s in sales:
            by_fy[s["fy"]].append(s)
        change = date(*RATE_CHANGE_DATE)
        rows = []
        for fy, group in by_fy.items():
            matched = [s for s in group if not s["unmatched"]]
            eq = [s for s in matched if s["equity"]]
            st_g = sum(self._capital_gain(s) for s in eq if not s["long_term"])
            lt_g = sum(self._capital_gain(s) for s in eq if s["long_term"])
            start_year = int(fy[3:7])
            rule = dict(tax_rules(start_year))
            if start_year == 2024:
                # Rates changed on 23 Jul 2024: weight by sale date
                for kind, new, old in (("st", 0.20, 0.15), ("lt", 0.125, 0.10)):
                    pos = [s for s in eq if (s["long_term"] == (kind == "lt")) and self._capital_gain(s) > 0]
                    tot = sum(self._capital_gain(s) for s in pos)
                    if tot:
                        post = sum(self._capital_gain(s) for s in pos if s["sell_date"] >= change)
                        rule[kind] = (new * post + old * (tot - post)) / tot
            net_st, net_lt = st_g, lt_g
            if net_st < 0:                          # short-term loss sets off long-term gains
                net_lt += net_st
                net_st = 0.0
            net_lt = max(net_lt, 0.0)
            taxable_lt = max(0.0, net_lt - rule["exempt"]) if rule["lt"] else 0.0
            rows.append({
                "fy": fy, "stcg": clean(st_g), "ltcg": clean(lt_g),
                "non_equity": clean(sum(s["gain"] for s in matched if not s["equity"])),
                "unmatched_proceeds": clean(sum(s["proceeds"] for s in group if s["unmatched"])),
                "buyback_exempt_gain": clean(sum(s["gain"] for s in matched if s["buyback"] and not s["buyback_dividend"])),
                "buyback_dividend": clean(sum(s["proceeds"] for s in group if s["buyback_dividend"])),
                "exemption": rule["exempt"], "taxable_ltcg": clean(taxable_lt),
                "est_tax": clean(net_st * rule["st"] + taxable_lt * rule["lt"]),
            })
        return sorted(rows, key=lambda r: r["fy"], reverse=True)

    def _current_fy(self, sales: list[dict], today: date) -> dict:
        fy = financial_year_label(today)
        cur = [s for s in sales if s["fy"] == fy and not s["unmatched"] and s["equity"]]
        st_g = sum(self._capital_gain(s) for s in cur if not s["long_term"])
        lt_g = sum(self._capital_gain(s) for s in cur if s["long_term"])
        lt_now = lt_g + min(st_g, 0.0)
        exempt = tax_rules(financial_year_start(today).year)["exempt"]
        return {"fy": fy, "stcg": clean(st_g), "ltcg": clean(lt_g),
                "exemption_left": clean(max(0.0, exempt - max(lt_now, 0.0)))}

    def _lots_turning_lt(self, data: AssetInput, fifo, today: date) -> list[dict]:
        out = []
        for lot in fifo.lots:
            name = data.display_name.get(lot.key, lot.key)
            pinfo = data.prices.get(name)
            lt_from = long_term_from(lot.buy_date)
            if not pinfo or lt_from <= today or (lt_from - today).days > 366:
                continue
            gain = (pinfo.price - lot.unit_cost) * lot.qty
            if gain > 0:
                out.append({"name": name, "label": data.label(name), "units": clean(lot.qty),
                            "gain": clean(gain), "long_term_from": lt_from.isoformat()})
        return sorted(out, key=lambda r: r["long_term_from"])[:LOTS_TURNING_LT_LIMIT]

    # ------------------------------------------------------------------
    # Funds vs the Nifty, observations, data checks
    # ------------------------------------------------------------------

    @staticmethod
    def _category_gaps(holdings: list[dict]) -> list[dict]:
        groups = defaultdict(list)
        for h in holdings:
            groups[h["category"]].append(h)
        rows = []
        for cat, g in groups.items():
            with_gap = [(h, h["annualized"] - h["bench"]) for h in g
                        if h["annualized"] is not None and h["bench"] is not None]
            w = sum(h["value"] or 0 for h, _ in with_gap)
            behind = sorted([(h, gap) for h, gap in with_gap if gap < CATEGORY_BEHIND_GAP], key=lambda x: x[1])
            rows.append({
                "category": cat, "funds": len(g), "behind": len(behind),
                "value_pct": clean(sum(h["weight_pct"] or 0 for h in g)),
                "weighted_gap": clean(sum((h["value"] or 0) * gap for h, gap in with_gap) / w) if w else None,
                "funds_behind": [{"label": h["label"], "gap": clean(gap), "value": h["value"]} for h, gap in behind],
            })
        order = {c: i for i, c in enumerate(CATEGORY_ORDER)}
        return sorted(rows, key=lambda r: order.get(r["category"], 50))

    @staticmethod
    def _observations(asset: str, holdings: list[dict], summary: dict) -> list[str]:
        obs = []
        total = sum(h["value"] or 0 for h in holdings)
        scope = "your stocks" if asset == AssetType.STOCKS else "your mutual funds"
        for h in sorted(holdings, key=lambda h: h["value"] or 0, reverse=True)[:OBS_CONCENTRATION_TOP]:
            pct = (h["value"] or 0) / total * 100 if total else 0
            if pct >= OBS_CONCENTRATION_PCT:
                obs.append(M.OBS_CONCENTRATION.format(label=h["label"], pct=pct, scope=scope))
        down = sorted([h for h in holdings if (h["changes"].get("1 Year") or 0) < OBS_DOWN_1Y_PCT],
                      key=lambda h: h["changes"]["1 Year"])
        for h in down[:OBS_DOWN_LIST_MAX]:
            obs.append(M.OBS_DOWN_1Y.format(label=h["label"], pct=abs(h["changes"]["1 Year"]),
                                            value=inr_short(h["value"] or 0)))
        if len(down) > OBS_DOWN_LIST_MAX:
            obs.append(M.OBS_DOWN_MORE.format(count=len(down) - OBS_DOWN_LIST_MAX))

        if asset == AssetType.FUNDS and holdings:
            regular = [h for h in holdings if re.search(r"\bregular\b", h["name"], re.I)]
            if regular:
                obs.append(M.OBS_REGULAR.format(count=len(regular),
                                                value=inr_short(sum(h["value"] or 0 for h in regular))))
            by_cat = defaultdict(list)
            for h in holdings:
                by_cat[h["category"]].append(h)
            for cat, g in by_cat.items():
                if len(g) >= OBS_OVERLAP_MIN_FUNDS and cat != "Other":
                    v = sum(h["value"] or 0 for h in g)
                    obs.append(M.OBS_OVERLAP.format(count=len(g), category=cat, value=inr_short(v),
                                                    pct=v / total * 100 if total else 0))
            risky = sum(h["value"] or 0 for h in holdings if h["category"] in HIGH_VOLATILITY_CATEGORIES)
            if total and risky / total > OBS_HIGH_VOL_SHARE:
                obs.append(M.OBS_HIGH_VOL.format(pct=risky / total * 100))

        if asset == AssetType.STOCKS:
            tiny = [h for h in holdings if (h["value"] or 0) < OBS_TINY_POSITION]
            if len(tiny) >= OBS_TINY_MIN_COUNT:
                obs.append(M.OBS_TINY.format(count=len(tiny), value=inr_short(sum(h["value"] or 0 for h in tiny))))

        trail = [h for h in holdings if (h["years_held"] or 0) >= OBS_TRAIL_MIN_YEARS
                 and h["annualized"] is not None and h["bench"] is not None
                 and h["annualized"] - h["bench"] < OBS_TRAIL_GAP_PTS]
        if trail:
            trail.sort(key=lambda h: h["value"] or 0, reverse=True)
            obs.append(M.OBS_TRAIL.format(count=len(trail), value=inr_short(sum(h["value"] or 0 for h in trail)),
                                          names=", ".join(h["label"] for h in trail[:OBS_TRAIL_LIST_MAX])))
        x, b = summary["xirr"], summary["bench_xirr"]
        if not isnan(x) and not isnan(b):
            obs.append(M.OBS_XIRR.format(scope="Stocks" if asset == AssetType.STOCKS else "Mutual funds",
                                         xirr=x, bench=b, gap=abs(x - b), word="ahead" if x >= b else "behind"))
        return obs or [M.OBS_NOTHING]

    def _data_checks(self, data: AssetInput, fifo, holdings, sales, bench, splits, has_cache, today) -> list[str]:
        checks = list(data.notes)
        if not has_cache:
            checks.append(M.NO_MARKET_DATA)
        if not len(bench):
            checks.append(M.NO_BENCHMARK)
        unmatched = [s for s in sales if s["unmatched"]]
        if unmatched:
            checks.append(M.UNMATCHED_SALES.format(count=len(unmatched),
                                                   proceeds=inr_short(sum(s["proceeds"] for s in unmatched))))
        stale = [h["label"] for h in holdings if h["stale"]]
        if stale:
            checks.append(M.STALE_PRICES.format(count=len(stale), days=STALE_PRICE_DAYS,
                                                names=", ".join(stale[:15]) + (" ..." if len(stale) > 15 else "")))
        for m in data.matches:
            if m["status"] and not str(m["status"]).startswith((MatchStatus.VERIFIED, MatchStatus.OVERRIDE)):
                checks.append(M.FUND_UNVERIFIED.format(scheme=m["scheme"], status=m["status"]))
        if data.asset == AssetType.STOCKS:
            checks += self._unrecorded_splits(data, splits)
        return checks

    @staticmethod
    def _unrecorded_splits(data: AssetInput, splits) -> list[str]:
        if not splits:
            return []
        recorded = defaultdict(list)
        isin_symbol = {k: v for k, v in data.display_name.items()}
        for a in data.actions:
            for k in (a.src, a.dst):
                if k:
                    recorded[isin_symbol.get(k, k)].append(a.day)
        key_by_symbol = defaultdict(set)
        for k, v in data.display_name.items():
            key_by_symbol[v].add(k)
        out = []
        for ev in splits:
            if any(abs((d - ev.ex_date).days) <= SPLIT_MATCH_DAYS for d in recorded.get(ev.symbol, [])):
                continue
            keys = key_by_symbol.get(ev.symbol, set())
            held = sum(t.qty if t.side == "buy" else -t.qty for t in data.trades
                       if t.key in keys and t.day < ev.ex_date)
            if held > 0:
                out.append(M.YAHOO_SPLIT.format(symbol=ev.symbol, ex_date=ev.ex_date, ratio=ev.ratio))
        return out
