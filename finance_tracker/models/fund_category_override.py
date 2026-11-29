"""
A fund category set by the user (from the advisor chat or the API).

Overrides the AMFI category and the fund-name guess everywhere a category is
shown: the MF Analysis page, the advisor summary and the advisor tools.
Keyed by the scheme name as it appears in mf_holdings.
"""

from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class FundCategoryOverride(Base):

    __tablename__ = "fund_category_overrides"

    id:           Mapped[int]        = mapped_column(primary_key=True, autoincrement=True)
    scheme_name:  Mapped[str]        = mapped_column(String(300), nullable=False, unique=True)
    sub_category: Mapped[str]        = mapped_column(String(100), nullable=False)
    asset_class:  Mapped[str]        = mapped_column(String(50), nullable=False)
    updated_at:   Mapped[datetime]   = mapped_column(DateTime, nullable=False)

    def __repr__(self) -> str:
        return f"<FundCategoryOverride {self.scheme_name!r} -> {self.sub_category} / {self.asset_class}>"
