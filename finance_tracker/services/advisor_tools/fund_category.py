"""
set_fund_category: save the category the user wants for one fund.

Data-changing tool: offered only when the user's message asks to change a
category (SET_CATEGORY_REQUEST_PATTERNS). The fund name must match exactly one
held scheme; otherwise the model is told to ask which one.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager

from sqlalchemy import select
from sqlalchemy.orm import Session

from finance_tracker.constants.advisor_tools import (
    AUTOMATIC_CATEGORY,
    SET_CATEGORY_REQUEST_PATTERNS,
    SET_FUND_CATEGORY_DESCRIPTION,
    ToolMessages,
    ToolName,
    ToolSummaries,
    set_fund_category_schema,
)
from finance_tracker.constants.fund_categories import FUND_CATEGORIES, AssetClass
from finance_tracker.database import get_session
from finance_tracker.models.investment import MFHolding
from finance_tracker.services.advisor_tools.base import AdvisorTool, ToolError
from finance_tracker.services.advisor_tools.fund_holdings import match_schemes
from finance_tracker.services.fund_categories import (
    FundCategoryResolver,
    asset_class_for,
    clear_fund_category,
    set_fund_category,
)

SessionFactory = Callable[[], AbstractContextManager[Session]]


def _pick(value: str, options: tuple[str, ...]) -> str | None:
    """Case-insensitive match against the allowed labels."""
    return next((o for o in options if o.lower() == value.strip().lower()), None)


class SetFundCategoryTool(AdvisorTool):
    name = ToolName.SET_FUND_CATEGORY
    description = SET_FUND_CATEGORY_DESCRIPTION
    input_schema = set_fund_category_schema(FUND_CATEGORIES, AssetClass.ALL)
    request_patterns = SET_CATEGORY_REQUEST_PATTERNS

    def __init__(self, session_factory: SessionFactory = get_session):
        self._session_factory = session_factory

    def run(self, args: dict) -> dict:
        query = str(args.get("fund_name") or "").strip()
        if not query:
            raise ToolError(ToolMessages.EMPTY_FUND_NAME)
        raw_category = str(args.get("category") or "")
        clearing = raw_category.strip().lower() == AUTOMATIC_CATEGORY.lower()
        category = None if clearing else _pick(raw_category, FUND_CATEGORIES)
        if not clearing and category is None:
            raise ToolError(ToolMessages.BAD_CATEGORY.format(
                value=raw_category, options=", ".join(FUND_CATEGORIES)))
        asset_class = None
        if args.get("asset_class"):
            asset_class = _pick(str(args["asset_class"]), AssetClass.ALL)
            if asset_class is None:
                raise ToolError(ToolMessages.BAD_ASSET_CLASS.format(
                    value=args["asset_class"], options=", ".join(AssetClass.ALL)))

        with self._session_factory() as session:
            schemes = sorted(set(session.execute(select(MFHolding.scheme_name)).scalars()))
            found = match_schemes(query, schemes)
            if not found:
                raise ToolError(ToolMessages.NO_FUND_MATCH.format(query=query))
            if len(found) > 1:
                raise ToolError(ToolMessages.AMBIGUOUS_FUND.format(query=query, names="; ".join(found)))
            scheme = found[0]
            before = FundCategoryResolver(session).resolve(scheme)

            if clearing:
                removed = clear_fund_category(session, scheme)
                message = ToolMessages.CATEGORY_CLEARED if removed else ToolMessages.NOTHING_TO_CLEAR
            else:
                set_fund_category(session, scheme, category,
                                  asset_class or asset_class_for(category, before.amfi_category))
                message = ToolMessages.CATEGORY_SET
            session.commit()
            after = FundCategoryResolver(session).resolve(scheme)

        return {
            "scheme_name": scheme,
            "before": {"category": before.sub_category, "asset_class": before.asset_class,
                       "source": before.source},
            "after": {"category": after.sub_category, "asset_class": after.asset_class,
                      "source": after.source},
            "amfi_category": after.amfi_category,
            "message": message,
        }

    def summarize(self, data: dict) -> str:
        return ToolSummaries.CATEGORY_SET.format(scheme=data["scheme_name"], before=data["before"]["category"],
                                                 after=data["after"]["category"])
