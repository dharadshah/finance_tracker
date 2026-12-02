"""
Fetches and caches the market data the analysis pages need:

- daily closes for every held stock from Yahoo Finance (split-adjusted, not
  dividend-adjusted, so they compare with split-adjusted cost), plus the
  split / bonus events Yahoo reports
- daily NAV history for every held fund from mfapi.in, after matching the
  Kuvera scheme name to an AMFI code. A candidate is accepted only if its NAV
  on a date you transacted is within 0.5% of the NAV Kuvera recorded, so a
  look-alike fund is never used by mistake (same rule as Dhara_portfolio.py)
- the Nifty 50: NIFTYBEES adjusted close (total return) and ^NSEI (price only)

Network calls run in a thread pool; database writes happen afterwards in
one session.
"""

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher

import httpx
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from finance_tracker.constants.portfolio_analysis import (
    BENCHMARK_LEAD_DAYS,
    FETCH_WORKERS,
    HISTORY_YEARS,
    HTTP_TIMEOUT_SECONDS,
    MATCH_CANDIDATES,
    MATCH_MIN_SCORE,
    MATCH_NAME_EXPANSIONS,
    MATCH_NAV_TOLERANCE,
    MATCH_NAV_WINDOW_DAYS,
    MATCH_PAYOUT_PATTERN,
    MATCH_STOP_WORDS,
    MFAPI_LIST_CACHE_HOURS,
    MFAPI_LIST_TIMEOUT_SECONDS,
    MFAPI_LIST_URL,
    MFAPI_SCHEME_URL,
    SCHEME_CODE_OVERRIDES,
    TICKER_OVERRIDES,
    YAHOO_CHART_URL,
    YAHOO_HEADERS,
    Benchmark,
    MatchStatus,
    SeriesKind,
    SeriesPrefix,
)
from finance_tracker.database import get_session
from finance_tracker.models.investment import MFHolding, MFTransaction, StockHolding, StockTransaction
from finance_tracker.models.market_data import MarketPriceHistory, MarketSeries, MarketSplitEvent
from finance_tracker.services.grandfathering import save_grandfathered_nav

logger = logging.getLogger(__name__)

PricePoints = list[tuple[date, float]]


def stock_key(symbol: str) -> str:
    return f"{SeriesPrefix.STOCK}{symbol}"


def fund_key(scheme_name: str) -> str:
    return f"{SeriesPrefix.FUND}{scheme_name}"


# ------------------------------------------------------------------
# HTTP clients
# ------------------------------------------------------------------

class YahooChartClient:

    def history(self, ticker: str, start: date, adjusted: bool = False) -> tuple[PricePoints, PricePoints]:
        """(closes, splits) since `start`. splits are (ex_date, shares after per share before)."""
        period1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
        period2 = int(time.time()) + 86400
        resp = httpx.get(
            YAHOO_CHART_URL.format(ticker=ticker),
            params={"period1": period1, "period2": period2, "interval": "1d",
                    "events": "split", "includeAdjustedClose": "true"},
            headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True,
        )
        resp.raise_for_status()
        result = (resp.json().get("chart", {}).get("result") or [None])[0]
        if not result or not result.get("timestamp"):
            return [], []
        offset = int(result.get("meta", {}).get("gmtoffset", 0))
        stamps = result["timestamp"]
        if adjusted:
            values = (result.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
        else:
            values = (result.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
        closes: dict[date, float] = {}
        for ts, v in zip(stamps, values):
            if v is not None and v > 0:
                closes[self._to_date(ts, offset)] = float(v)
        splits = []
        for ev in (result.get("events", {}).get("splits") or {}).values():
            num, den = ev.get("numerator"), ev.get("denominator")
            if num and den and num != den:
                splits.append((self._to_date(ev["date"], offset), float(num) / float(den)))
        return sorted(closes.items()), sorted(splits)

    @staticmethod
    def _to_date(ts: int, offset: int) -> date:
        return datetime.fromtimestamp(ts + offset, tz=timezone.utc).date()


class MfapiClient:

    _list_cache: tuple[float, list[tuple[int, str]]] | None = None

    def scheme_list(self) -> list[tuple[int, str]]:
        cached = MfapiClient._list_cache
        if cached and time.time() - cached[0] < MFAPI_LIST_CACHE_HOURS * 3600:
            return cached[1]
        resp = httpx.get(MFAPI_LIST_URL, headers=YAHOO_HEADERS,
                         timeout=MFAPI_LIST_TIMEOUT_SECONDS, follow_redirects=True)
        resp.raise_for_status()
        rows = []
        for item in resp.json():
            try:
                rows.append((int(item["schemeCode"]), str(item["schemeName"])))
            except (KeyError, TypeError, ValueError):
                continue
        MfapiClient._list_cache = (time.time(), rows)
        return rows

    def history(self, code: int) -> tuple[dict, PricePoints]:
        resp = httpx.get(MFAPI_SCHEME_URL.format(code=code), headers=YAHOO_HEADERS,
                         timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True)
        resp.raise_for_status()
        body = resp.json()
        points = []
        for r in body.get("data") or []:
            try:
                nav = float(r["nav"])
                d = datetime.strptime(r["date"], "%d-%m-%Y").date()
            except (KeyError, TypeError, ValueError):
                continue
            if nav > 0:
                points.append((d, nav))
        return body.get("meta") or {}, sorted(points)


# ------------------------------------------------------------------
# Scheme matching
# ------------------------------------------------------------------

def _core_tokens(name: str) -> list[str]:
    s = re.sub(r"[^a-z0-9]+", " ", str(name).lower().replace("&", " and "))
    words = s.split()
    for short, long in MATCH_NAME_EXPANSIONS:
        words = [long if w == short else w for w in words]
    s = " ".join(words)
    return [t for t in s.split() if t not in MATCH_STOP_WORDS]


def name_score(a: str, b: str) -> float:
    ta, tb = _core_tokens(a), _core_tokens(b)
    if not ta or not tb:
        return 0.0
    jac = len(set(ta) & set(tb)) / len(set(ta) | set(tb))
    seq = SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    return 0.6 * jac + 0.4 * seq


def nav_agrees(points: PricePoints, day: date, nav: float,
               window_days: int = MATCH_NAV_WINDOW_DAYS) -> bool:
    """True if any NAV within window_days of `day` is within MATCH_NAV_TOLERANCE of `nav`."""
    lo, hi = day - timedelta(days=window_days), day + timedelta(days=window_days)
    return any(lo <= d <= hi and abs(v / nav - 1) < MATCH_NAV_TOLERANCE for d, v in points if v)


def value_at(points: PricePoints, day: date) -> float | None:
    """Last value on or before `day`."""
    best = None
    for d, v in points:
        if d > day:
            break
        best = v
    return best


@dataclass
class FundMatch:
    scheme_name: str
    code:        int | None
    amfi_name:   str
    status:      str
    score:       float | None = None
    meta:        dict = field(default_factory=dict)
    history:     PricePoints = field(default_factory=list)


class SchemeMatcher:

    def __init__(self, client: MfapiClient):
        self._client = client

    def match(self, scheme_name: str, ref_date: date | None, ref_nav: float | None,
              schemes: list[tuple[int, str]]) -> FundMatch:
        if scheme_name in SCHEME_CODE_OVERRIDES:
            code = int(SCHEME_CODE_OVERRIDES[scheme_name])
            meta, hist = self._client.history(code)
            return FundMatch(scheme_name, code, meta.get("scheme_name", ""), MatchStatus.OVERRIDE,
                             None, meta, hist)

        direct = "direct" in scheme_name.lower()
        first = _core_tokens(scheme_name)[:1]
        candidates = []
        for code, amfi_name in schemes:
            low = amfi_name.lower()
            if ("direct" in low) != direct or "growth" not in low or MATCH_PAYOUT_PATTERN.search(low):
                continue
            if first and first[0] not in low:
                continue
            candidates.append((name_score(scheme_name, amfi_name), code, amfi_name))
        if not candidates:
            return FundMatch(scheme_name, None, "", MatchStatus.NO_CANDIDATE)
        candidates.sort(reverse=True)

        for score, code, amfi_name in candidates[:MATCH_CANDIDATES]:
            if score < MATCH_MIN_SCORE:
                break
            try:
                meta, hist = self._client.history(code)
            except Exception:
                continue
            if ref_date and ref_nav and nav_agrees(hist, ref_date, ref_nav):
                return FundMatch(scheme_name, code, amfi_name, MatchStatus.VERIFIED, score, meta, hist)

        score, code, amfi_name = candidates[0]
        return FundMatch(scheme_name, None, amfi_name,
                         f"{MatchStatus.UNVERIFIED} (best name match, NAV did not agree; score {score:.2f})",
                         score)


# ------------------------------------------------------------------
# Repository
# ------------------------------------------------------------------

class MarketDataRepository:

    def __init__(self, session: Session):
        self._s = session

    def upsert_series(self, key: str, **fields) -> None:
        row = self._s.execute(select(MarketSeries).where(MarketSeries.series_key == key)).scalar()
        if row is None:
            row = MarketSeries(series_key=key, **fields)
            self._s.add(row)
        else:
            for k, v in fields.items():
                setattr(row, k, v)

    def replace_history(self, key: str, points: PricePoints) -> None:
        if not points:
            return
        self._s.execute(delete(MarketPriceHistory).where(
            MarketPriceHistory.series_key == key, MarketPriceHistory.price_date >= points[0][0]))
        self._s.execute(insert(MarketPriceHistory), [
            {"series_key": key, "price_date": d, "close": v} for d, v in points
        ])

    def add_splits(self, symbol: str, splits: PricePoints) -> None:
        existing = set(self._s.execute(
            select(MarketSplitEvent.ex_date).where(MarketSplitEvent.symbol == symbol)).scalars())
        for d, ratio in splits:
            if d not in existing:
                self._s.add(MarketSplitEvent(symbol=symbol, ex_date=d, ratio=ratio))

    def load_history(self, keys: list[str], since: date | None = None) -> dict[str, PricePoints]:
        if not keys:
            return {}
        stmt = select(MarketPriceHistory.series_key, MarketPriceHistory.price_date,
                      MarketPriceHistory.close).where(MarketPriceHistory.series_key.in_(keys))
        if since:
            stmt = stmt.where(MarketPriceHistory.price_date >= since)
        out: dict[str, PricePoints] = {k: [] for k in keys}
        for key, d, close in self._s.execute(stmt.order_by(MarketPriceHistory.price_date)):
            out[key].append((d, float(close)))
        return out

    def series_info(self, keys: list[str] | None = None) -> dict[str, MarketSeries]:
        stmt = select(MarketSeries)
        if keys is not None:
            stmt = stmt.where(MarketSeries.series_key.in_(keys))
        return {r.series_key: r for r in self._s.execute(stmt).scalars()}

    def splits(self) -> list[MarketSplitEvent]:
        return list(self._s.execute(select(MarketSplitEvent)).scalars())


# ------------------------------------------------------------------
# Service
# ------------------------------------------------------------------

@dataclass
class RefreshSummary:
    stocks_updated:  int = 0
    stocks_failed:   list[str] = field(default_factory=list)
    funds_verified:  int = 0
    funds_unmatched: list[str] = field(default_factory=list)
    benchmarks:      dict[str, int] = field(default_factory=dict)
    errors:          list[str] = field(default_factory=list)
    seconds:         float = 0.0


@dataclass
class _StockFetch:
    symbol: str
    ticker: str | None
    closes: PricePoints
    splits: PricePoints
    error:  str | None


class MarketDataService:

    def __init__(self, yahoo: YahooChartClient | None = None, mfapi: MfapiClient | None = None):
        self._yahoo = yahoo or YahooChartClient()
        self._mfapi = mfapi or MfapiClient()

    def refresh(self, funds_only: bool = False, stocks_only: bool = False) -> RefreshSummary:
        """Fetch prices, NAVs and benchmarks. funds_only skips stocks (used by the
        Refresh NAV button and the advisor's refresh_fund_navs tool); stocks_only skips
        funds (the stock agent's refresh_stock_prices tool). The Nifty benchmarks are
        always refreshed, so comparisons stay current."""
        started = time.time()
        summary = RefreshSummary()
        symbols, funds, first_flow = self._targets()
        since = date.today() - timedelta(days=365 * HISTORY_YEARS)
        bench_since = (first_flow or since) - timedelta(days=BENCHMARK_LEAD_DAYS)

        with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
            stock_jobs = [] if funds_only else [pool.submit(self._fetch_stock, s, since) for s in symbols]
            bench_jobs = {b: pool.submit(self._fetch_benchmark, b, bench_since) for b in Benchmark.ALL}
            try:
                schemes = [] if stocks_only else self._mfapi.scheme_list()
            except Exception as exc:
                schemes = []
                summary.errors.append(f"mfapi.in scheme list: {exc}")
            matcher = SchemeMatcher(self._mfapi)
            fund_jobs = [pool.submit(self._match_fund, matcher, name, ref_d, ref_nav, schemes)
                         for name, (ref_d, ref_nav) in funds.items()] if schemes else []
            stocks = [j.result() for j in stock_jobs]
            benches = {b: j.result() for b, j in bench_jobs.items()}
            matches = [j.result() for j in fund_jobs]

        now = datetime.now()
        with get_session() as session:
            repo = MarketDataRepository(session)
            for f in stocks:
                key = stock_key(f.symbol)
                repo.upsert_series(key, kind=SeriesKind.STOCK, name=f.symbol, source_id=f.ticker,
                                   last_refreshed=now, last_error=f.error)
                if f.closes:
                    repo.replace_history(key, f.closes)
                    repo.add_splits(f.symbol, f.splits)
                    summary.stocks_updated += 1
                else:
                    summary.stocks_failed.append(f"{f.symbol}: {f.error or 'no data'}")

            for b, (points, error) in benches.items():
                src = Benchmark.SOURCES[b]
                repo.upsert_series(src["key"], kind=SeriesKind.INDEX, name=src["label"],
                                   source_id=src["ticker"], last_refreshed=now, last_error=error)
                repo.replace_history(src["key"], points)
                summary.benchmarks[b] = len(points)
                if error:
                    summary.errors.append(f"{src['ticker']}: {error}")

            for m in matches:
                key = fund_key(m.scheme_name)
                repo.upsert_series(
                    key, kind=SeriesKind.FUND, name=m.scheme_name,
                    source_id=str(m.code) if m.code else None, source_name=m.amfi_name,
                    fund_house=m.meta.get("fund_house"), category=m.meta.get("scheme_category"),
                    match_status=m.status, match_score=m.score, last_refreshed=now,
                    last_error=None if m.code else m.status,
                )
                if m.code and m.history:
                    repo.replace_history(key, [p for p in m.history if p[0] >= since])
                    summary.funds_verified += 1
                    save_grandfathered_nav(session, m.scheme_name, m.history, m.code, now)
                else:
                    summary.funds_unmatched.append(f"{m.scheme_name}: {m.status}")

        summary.seconds = round(time.time() - started, 1)
        logger.info("Market data refresh: %s", summary)
        return summary

    # ------------------------------------------------------------------

    @staticmethod
    def _targets() -> tuple[list[str], dict[str, tuple[date | None, float | None]], date | None]:
        with get_session() as session:
            symbols = sorted(set(session.execute(select(StockHolding.symbol)).scalars()))
            schemes = sorted(set(session.execute(select(MFHolding.scheme_name)).scalars()))
            funds = {}
            for name in schemes:
                ref = session.execute(
                    select(MFTransaction.txn_date, MFTransaction.nav)
                    .where(MFTransaction.scheme_name == name, MFTransaction.nav.is_not(None),
                           MFTransaction.nav > 0)
                    .order_by(MFTransaction.txn_date.desc()).limit(1)
                ).first()
                funds[name] = (ref[0], float(ref[1])) if ref else (None, None)
            firsts = [session.execute(select(func.min(StockTransaction.trade_date))).scalar(),
                      session.execute(select(func.min(MFTransaction.txn_date))).scalar()]
        firsts = [d for d in firsts if d]
        return symbols, funds, min(firsts) if firsts else None

    def _fetch_stock(self, symbol: str, since: date) -> _StockFetch:
        tickers = [TICKER_OVERRIDES[symbol]] if symbol in TICKER_OVERRIDES else [f"{symbol}.NS", f"{symbol}.BO"]
        error = None
        for ticker in tickers:
            try:
                closes, splits = self._yahoo.history(ticker, since)
                if closes:
                    return _StockFetch(symbol, ticker, closes, splits, None)
                error = f"{ticker}: no data"
            except Exception as exc:
                error = f"{ticker}: {str(exc)[:200]}"
        return _StockFetch(symbol, None, [], [], error)

    def _fetch_benchmark(self, which: str, since: date) -> tuple[PricePoints, str | None]:
        src = Benchmark.SOURCES[which]
        try:
            closes, _ = self._yahoo.history(src["ticker"], since, adjusted=src["adjusted"])
            return closes, None if closes else "no data"
        except Exception as exc:
            return [], str(exc)[:200]

    @staticmethod
    def _match_fund(matcher: SchemeMatcher, name: str, ref_d, ref_nav, schemes) -> FundMatch:
        try:
            return matcher.match(name, ref_d, ref_nav, schemes)
        except Exception as exc:
            return FundMatch(name, None, "", f"{MatchStatus.FAILED}: {str(exc)[:150]}")
