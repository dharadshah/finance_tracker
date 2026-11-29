"""
Target share of the Indian equity part of the portfolio for one bucket
(Large, Mid, Small Cap, Flexi/ELSS/Focused, Sectoral) and one owner.
See constants/category_targets.py.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from finance_tracker.database import Base


class CategoryTarget(Base):

    __tablename__ = "category_targets"
    __table_args__ = (UniqueConstraint("owner", "bucket", name="uq_category_target"),)

    id:         Mapped[int]      = mapped_column(primary_key=True, autoincrement=True)
    owner:      Mapped[str]      = mapped_column(String(100), nullable=False)
    bucket:     Mapped[str]      = mapped_column(String(60), nullable=False)
    target_pct: Mapped[Decimal]  = mapped_column(Numeric(5, 2), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    def __repr__(self) -> str:
        return f"<CategoryTarget {self.owner} {self.bucket} {self.target_pct}%>"
