"""
Stock and mutual fund analysis endpoints.

POST /api/analysis/market-data/refresh        fetch price / NAV / Nifty history (about a minute)
GET  /api/analysis/market-data/status         what is cached and when it was refreshed
GET  /api/analysis/{asset}                    everything the analysis page shows
GET  /api/analysis/{asset}/price-history      price / NAV vs your purchases, for one holding

asset is 'stocks' or 'mutual-funds'.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from finance_tracker.constants.advisor_chat import DEFAULT_OWNER
from finance_tracker.constants.portfolio_analysis import Benchmark
from finance_tracker.database import get_session
from finance_tracker.models.market_data import MarketPriceHistory, MarketSeries
from finance_tracker.services.market_data_service import MarketDataService
from finance_tracker.services.portfolio_analytics import AnalysisError, PortfolioAnalysisService

router = APIRouter(prefix="/api/analysis", tags=["portfolio_analysis"])


class RefreshResponse(BaseModel):
    stocks_updated:  int
    stocks_failed:   list[str]
    funds_verified:  int
    funds_unmatched: list[str]
    benchmarks:      dict[str, int]
    errors:          list[str]
    seconds:         float


class SeriesStatus(BaseModel):
    kind:           str
    series:         int
    with_errors:    int
    last_refreshed: str | None


class StatusResponse(BaseModel):
    series:      list[SeriesStatus]
    price_rows:  int


@router.post("/market-data/refresh", response_model=RefreshResponse)
def refresh_market_data():
    s = MarketDataService().refresh()
    return RefreshResponse(**vars(s))


@router.get("/market-data/status", response_model=StatusResponse)
def market_data_status():
    with get_session() as session:
        rows = session.execute(
            select(MarketSeries.kind, func.count(MarketSeries.id),
                   func.count(MarketSeries.last_error), func.max(MarketSeries.last_refreshed))
            .group_by(MarketSeries.kind)
        ).all()
        price_rows = session.execute(select(func.count(MarketPriceHistory.id))).scalar() or 0
    return StatusResponse(
        series=[SeriesStatus(kind=k, series=n, with_errors=e,
                             last_refreshed=t.isoformat(timespec="minutes") if t else None)
                for k, n, e, t in rows],
        price_rows=price_rows,
    )


@router.get("/{asset}", response_model=dict)
def get_analysis(asset: str, owner: str = DEFAULT_OWNER,
                 benchmark: str = Query(Benchmark.TOTAL, pattern=f"^({'|'.join(Benchmark.ALL)})$")):
    try:
        return PortfolioAnalysisService().analyze(asset, owner, benchmark)
    except AnalysisError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{asset}/price-history", response_model=dict)
def get_price_history(asset: str, name: str, owner: str = DEFAULT_OWNER, years: int = Query(2, ge=1, le=6)):
    try:
        return PortfolioAnalysisService().price_history(asset, owner, name, years)
    except AnalysisError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
