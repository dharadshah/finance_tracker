from fastapi import APIRouter, UploadFile, File, Form
from pydantic import BaseModel
from datetime import date
from decimal import Decimal
from sqlalchemy import select
import tempfile, os
from pathlib import Path
from finance_tracker.services.nav_fetcher import NAVFetcher, AMFI_URL
import httpx

from finance_tracker.database import get_session
from finance_tracker.models.investment import MFTransaction, MFHolding
from finance_tracker.services.mf_import_service import MFImportService
from finance_tracker.services.nav_fetcher import NAVFetcher
from finance_tracker.services.xirr import xirr as calculate_xirr


router = APIRouter(prefix="/api/mf", tags=["mutual_funds"])


class MFTransactionResponse(BaseModel):
    id:           int
    folio_number: str
    scheme_name:  str
    txn_date:     date
    units:        float
    amount:       float
    order_type:   str | None = None
    nav:          float | None = None
    current_nav:  float | None = None
    txn_type:     str | None = None
    direction:    str | None = None
    

    model_config = {"from_attributes": True}


class MFHoldingResponse(BaseModel):
    id:             int
    scheme_name:    str
    folio_number:   str
    units:          float
    avg_nav:        float
    invested_amount: float
    current_value:  float
    pnl:            float
    pnl_pct:        float
    xirr:           float | None = None
    sub_category:   str | None = None
    last_updated:   date

    model_config = {"from_attributes": True}


class MFImportSummaryResponse(BaseModel):
    transactions_inserted: int
    transactions_skipped:  int
    holdings_updated:      int
    funds_count:           int
    period_start:          date | None
    period_end:            date | None
    warnings: list[str]
    errors:   list[str]
    success:  bool


class NJIndiaImportSummaryResponse(BaseModel):
    transactions_inserted: int
    transactions_skipped:  int
    statement_period:      str
    warnings: list[str]
    errors:   list[str]
    success:  bool


@router.post("/import", response_model=MFImportSummaryResponse)
async def import_kuvera(
    file: UploadFile = File(...),
    account_id: int = Form(...),
):
    suffix = Path(file.filename).suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        service = MFImportService()
        summary = service.import_csv(tmp_path, account_id=account_id)
    finally:
        os.unlink(tmp_path)

    return MFImportSummaryResponse(
        transactions_inserted=summary.transactions_inserted,
        transactions_skipped=summary.transactions_skipped,
        holdings_updated=summary.holdings_updated,
        funds_count=summary.funds_count,
        period_start=summary.period_start,
        period_end=summary.period_end,
        warnings=summary.warnings,
        errors=summary.errors,
        success=summary.success,
    )


@router.post("/import/nj-india", response_model=NJIndiaImportSummaryResponse)
async def import_nj_india(
    file: UploadFile = File(...),
    account_id: int = Form(None),
):
    suffix = Path(file.filename).suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        from finance_tracker.services.import_service import ImportService
        service = ImportService()
        summary = service.import_mf_transactions(
            file_path=tmp_path,
            parser_key="nj_india",
            account_id=account_id,
        )
    finally:
        os.unlink(tmp_path)

    return NJIndiaImportSummaryResponse(
        transactions_inserted=summary.transactions_inserted,
        transactions_skipped=summary.transactions_skipped,
        statement_period=summary.statement_period,
        warnings=summary.warnings,
        errors=summary.errors,
        success=summary.success,
    )

def _classify_fund(scheme_category: str | None, scheme_name: str) -> str:
    """
    Display category such as Small Cap, Mid Cap, Flexi Cap.
    Uses the MFAPI category string first, then the fund name.
    More specific labels are checked first.
    """
    rules = [
        ("large & mid cap", "Large & Mid Cap"),
        ("large and mid cap", "Large & Mid Cap"),
        ("small cap", "Small Cap"),
        ("mid cap", "Mid Cap"),
        ("large cap", "Large Cap"),
        ("flexi cap", "Flexi Cap"),
        ("multi cap", "Multi Cap"),
        ("elss", "ELSS"),
        ("focused", "Focused"),
        ("value", "Value / Contra"),
        ("contra", "Value / Contra"),
        ("overseas", "International"),
        ("nasdaq", "International"),
        ("global", "International"),
        ("us equity", "International"),
        ("us bluechip", "International"),
        ("debt scheme", "Debt"),
        ("gilt", "Debt"),
        ("liquid", "Debt"),
        ("bond", "Debt"),
        ("gold", "Gold"),
        ("index", "Index"),
        ("sectoral", "Sectoral / Thematic"),
        ("thematic", "Sectoral / Thematic"),
        ("defence", "Sectoral / Thematic"),
        ("infrastructure", "Sectoral / Thematic"),
        ("psu", "Sectoral / Thematic"),
        ("banking", "Sectoral / Thematic"),
        ("technology", "Sectoral / Thematic"),
        ("digital", "Sectoral / Thematic"),
    ]
    spellings = (
        ("midcap", "mid cap"),
        ("smallcap", "small cap"),
        ("largecap", "large cap"),
        ("flexicap", "flexi cap"),
        ("multicap", "multi cap"),
    )
    for text in (scheme_category, scheme_name):
        if not text:
            continue
        t = text.lower()
        for old, new in spellings:
            t = t.replace(old, new)
        for keyword, label in rules:
            if keyword in t:
                return label
    return "Other"


@router.get("/holdings", response_model=list[MFHoldingResponse])
def list_holdings(owner: str | None = None, account_id: int | None = None):
    from finance_tracker.models.fund_metadata import FundMetadata

    with get_session() as session:
        stmt = select(MFHolding)

        if account_id:
            stmt = stmt.where(MFHolding.account_id == account_id)
        elif owner:
            from finance_tracker.models.account import Account
            account_ids = [
                a.id for a in session.execute(
                    select(Account).where(Account.owner == owner)
                ).scalars().all()
            ]
            stmt = stmt.where(MFHolding.account_id.in_(account_ids))

        holdings = session.execute(
            stmt.order_by(MFHolding.scheme_name)
        ).scalars().all()

        fetcher = NAVFetcher()
        latest_navs = fetcher.get_latest_navs(session)

        # Category lookup from fund_metadata (keyed by Kuvera scheme name)
        meta_rows = session.execute(select(FundMetadata)).scalars().all()
        category_by_name = {
            m.kuvera_scheme_name.lower().strip(): m.scheme_category
            for m in meta_rows
        }

        all_txns = session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date)
        ).scalars().all()

        from collections import defaultdict
        txn_map = defaultdict(list)
        for t in all_txns:
            txn_map[(t.folio_number, t.scheme_name)].append(t)

        result = []
        today = date.today()

        for h in holdings:
            invested = float(h.invested_amount or 0)

            nav_match = latest_navs.get(h.scheme_name.lower().strip())
            if nav_match:
                current_nav = float(nav_match[0])
                current_value = float(h.units) * current_nav
            else:
                current_nav = float(h.avg_nav)
                current_value = float(h.units) * current_nav

            pnl = current_value - invested
            pnl_pct = (pnl / invested * 100) if invested > 0 else 0

            txns = txn_map.get((h.folio_number, h.scheme_name), [])
            cashflows = []
            for t in txns:
                if t.order_type == "buy":
                    cashflows.append((t.txn_date, -float(t.amount)))
                elif t.order_type == "sell":
                    cashflows.append((t.txn_date, float(t.amount)))
            if cashflows and current_value > 0:
                cashflows.append((today, current_value))

            xirr_value = calculate_xirr(cashflows)

            result.append(MFHoldingResponse(
                id=h.id,
                scheme_name=h.scheme_name,
                folio_number=h.folio_number,
                units=float(h.units),
                avg_nav=float(h.avg_nav),
                invested_amount=invested,
                current_value=current_value,
                pnl=pnl,
                pnl_pct=pnl_pct,
                xirr=xirr_value,
                last_updated=h.last_updated,
                sub_category=_classify_fund(
                    category_by_name.get(h.scheme_name.lower().strip()),
                    h.scheme_name,
                ),
            ))
        return result


@router.get("/transactions", response_model=list[MFTransactionResponse])
def list_mf_transactions(
    scheme_name: str | None = None,
    folio: str | None = None,
):
    with get_session() as session:
        stmt = select(MFTransaction).order_by(MFTransaction.txn_date.desc())
        if scheme_name:
            stmt = stmt.where(MFTransaction.scheme_name.ilike(f"%{scheme_name}%"))
        if folio:
            stmt = stmt.where(MFTransaction.folio_number == folio)
        txns = session.execute(stmt).scalars().all()
        return [MFTransactionResponse.model_validate(t) for t in txns]

class MFMonthlySummaryRow(BaseModel):
    month_key:   str        # "2026-06" for sorting
    month_label: str        # "Jun 2026" for display
    investment:  float      # sum of lumpsum buys > 10000
    redemption:  float      # sum of all outflows
    net:         float      # redemption - investment


@router.get("/investment-summary", response_model=list[MFMonthlySummaryRow])
@router.get("/investment-summary", response_model=list[MFMonthlySummaryRow])
def get_investment_summary():
    """
    Monthly summary of:
    - Lumpsum MF investments (amount > 10000, order_type=buy)
    - Alternative investments (SpeedForce etc.)
    vs redemptions (direction=outflow, NJ India) + SpeedForce rental income.
    Net = Redemption - Investment.
    """
    with get_session() as session:
        from collections import defaultdict
        from datetime import datetime as dt
        from finance_tracker.models.transaction import Transaction

        monthly = defaultdict(lambda: {"investment": 0.0, "redemption": 0.0})

        # MF transactions
        txns = session.execute(
            select(MFTransaction).order_by(MFTransaction.txn_date)
        ).scalars().all()

        for t in txns:
            key = t.txn_date.strftime("%Y-%m")
            is_lumpsum_buy = (
                t.order_type == "buy"
                and t.amount is not None
                and float(t.amount) > 10000
            )
            is_redemption = t.direction == "outflow"
            if is_lumpsum_buy:
                monthly[key]["investment"] += float(t.amount)
            elif is_redemption:
                monthly[key]["redemption"] += float(t.amount)

        # Alternative investments (SpeedForce Rs. 5L in Jun 2026)
        from finance_tracker.repositories.alternative_investment_repository import (
            AlternativeInvestmentRepository,
        )
        alt_repo = AlternativeInvestmentRepository(session)
        alt_by_month = alt_repo.get_total_invested_by_month()
        for key, amount in alt_by_month.items():
            monthly[key]["investment"] += amount

        # SpeedForce rental income from bank transactions
        # Any CR transaction categorized as "SpeedForce" counts as Redemption
        # (money received that needs to be reinvested)
        speedforce_txns = session.execute(
            select(Transaction).where(
                Transaction.category == "SpeedForce",
                Transaction.dr_cr == "CR",
            )
        ).scalars().all()

        for t in speedforce_txns:
            key = t.txn_date.strftime("%Y-%m")
            monthly[key]["redemption"] += float(t.amount)

        result = []
        for key in sorted(monthly.keys(), reverse=True):
            label = dt.strptime(key, "%Y-%m").strftime("%b %Y")
            inv = monthly[key]["investment"]
            red = monthly[key]["redemption"]
            result.append(MFMonthlySummaryRow(
                month_key=key,
                month_label=label,
                investment=inv,
                redemption=red,
                net=red - inv,
            ))

        return result
    
class NAVFetchSummary(BaseModel):
    fetched:         int
    matched:         int
    already_current: int
    errors:          list[str]


@router.post("/nav/refresh", response_model=NAVFetchSummary)
def refresh_nav():
    with get_session() as session:
        fetcher = NAVFetcher()
        summary = fetcher.fetch_and_store(session)
        return NAVFetchSummary(**summary)


@router.get("/nav/latest", response_model=dict)
def get_latest_nav():
    with get_session() as session:
        fetcher = NAVFetcher()
        navs = fetcher.get_latest_navs(session)
        return {k: {"nav": float(v[0]), "date": str(v[1])} for k, v in navs.items()}


@router.get("/nav/debug")
def debug_nav():
    with get_session() as session:
        fetcher = NAVFetcher()
        navs = fetcher.get_latest_navs(session)
        holdings = session.execute(select(MFHolding)).scalars().all()
        return {
            "nav_keys": list(navs.keys())[:5],
            "holding_names": [h.scheme_name.lower().strip() for h in holdings][:5],
        }


@router.get("/nav/search")
def search_nav(q: str):
    try:
        response = httpx.get(AMFI_URL, timeout=30, follow_redirects=True)
        lines = response.text.splitlines()
    except Exception as e:
        return {"error": str(e)}

    matches = []
    for line in lines:
        parts = line.strip().split(";")
        if len(parts) < 6:
            continue
        if q.lower() in parts[3].lower():
            matches.append({"code": parts[0], "name": parts[3], "nav": parts[4]})
    return matches[:20]

class FundMetadataResponse(BaseModel):
    id:                 int
    scheme_code:        str
    amfi_scheme_name:   str
    kuvera_scheme_name: str
    fund_house:         str | None
    scheme_type:        str | None
    scheme_category:    str | None
    asset_class:        str | None
    sub_category:       str | None
    last_refreshed:     str

    model_config = {"from_attributes": True}


class FundMetadataRefreshSummary(BaseModel):
    total:   int
    updated: int
    skipped: int
    errors:  list[str]

class FundRecommendationResponse(BaseModel):
    action:    str
    fund_name: str
    folio:     str | None
    reason:    str
    urgency:   str
    tax_note:  str | None
    switch_to: str | None


class AllocationActionResponse(BaseModel):
    asset_class: str
    current_pct: float
    target_pct:  float
    gap_pct:     float
    action:      str
    how:         str


class RebalancingReportResponse(BaseModel):
    owner:                str
    report_date:          date
    confidence_score:     int
    executive_summary:    str
    key_issues:           list[str]
    fund_recommendations: list[FundRecommendationResponse]
    allocation_actions:   list[AllocationActionResponse]
    advisor_explanation:  str
    warnings:             list[str]
    total_value:          float
    total_invested:       float
    total_pnl:            float

@router.post("/metadata/refresh", response_model=FundMetadataRefreshSummary)
def refresh_fund_metadata():
    """
    Fetches fund metadata from MFAPI for all schemes in mf_holdings.
    Triggered manually via the Rebalance page refresh button.
    """
    from finance_tracker.services.fund_metadata_fetcher import FundMetadataFetcher
    with get_session() as session:
        fetcher = FundMetadataFetcher()
        summary = fetcher.fetch_and_store(session)
        return FundMetadataRefreshSummary(**summary)


@router.get("/metadata", response_model=list[FundMetadataResponse])
def list_fund_metadata():
    """Returns all fund metadata records."""
    from finance_tracker.models.fund_metadata import FundMetadata
    with get_session() as session:
        records = session.execute(
            select(FundMetadata).order_by(FundMetadata.sub_category)
        ).scalars().all()
        return [
            FundMetadataResponse(
                id=r.id,
                scheme_code=r.scheme_code,
                amfi_scheme_name=r.amfi_scheme_name,
                kuvera_scheme_name=r.kuvera_scheme_name,
                fund_house=r.fund_house,
                scheme_type=r.scheme_type,
                scheme_category=r.scheme_category,
                asset_class=r.asset_class,
                sub_category=r.sub_category,
                last_refreshed=r.last_refreshed.strftime("%d %b %Y %H:%M"),
            )
            for r in records
        ]

@router.post("/rebalance", response_model=RebalancingReportResponse)
def run_rebalancing_analysis(owner: str = "Dhara"):
    """
    Runs the full rebalancing pipeline:
    1. Portfolio analysis (Phase 3)
    2. Groq LLM agent (Phase 4)
    Returns structured recommendations with advisor explanation.
    """
    from finance_tracker.services.portfolio_analyzer import PortfolioAnalyzer
    from finance_tracker.services.rebalancing_agent import RebalancingAgent

    analyzer = PortfolioAnalyzer()
    analysis = analyzer.analyze(owner)

    agent  = RebalancingAgent()
    report = agent.generate_report(analysis)

    return RebalancingReportResponse(
        owner=report.owner,
        report_date=report.report_date,
        confidence_score=report.confidence_score,
        executive_summary=report.executive_summary,
        key_issues=report.key_issues,
        fund_recommendations=[
            FundRecommendationResponse(
                action=r.action,
                fund_name=r.fund_name,
                folio=r.folio,
                reason=r.reason,
                urgency=r.urgency,
                tax_note=r.tax_note,
                switch_to=r.switch_to,
            )
            for r in report.fund_recommendations
        ],
        allocation_actions=[
            AllocationActionResponse(
                asset_class=a.asset_class,
                current_pct=a.current_pct,
                target_pct=a.target_pct,
                gap_pct=a.gap_pct,
                action=a.action,
                how=a.how,
            )
            for a in report.allocation_actions
        ],
        advisor_explanation=report.advisor_explanation,
        warnings=report.warnings,
        total_value=analysis.total_value,
        total_invested=analysis.total_invested,
        total_pnl=analysis.total_pnl,
    )