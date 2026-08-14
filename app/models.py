"""ORM model for the expenses table (see docs/ARCHITECTURE.md)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint(
            "status IN ('submitted', 'approved', 'rejected')",
            name="ck_expenses_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    description: Mapped[str] = mapped_column(nullable=False)
    category: Mapped[str] = mapped_column(nullable=False)
    submitted_by: Mapped[str] = mapped_column(nullable=False)

    original_amount_minor: Mapped[int] = mapped_column(nullable=False)
    original_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    fx_rate_used: Mapped[str] = mapped_column(nullable=False)
    base_amount_minor: Mapped[int] = mapped_column(nullable=False)

    status: Mapped[str] = mapped_column(nullable=False, server_default="submitted")

    decided_by: Mapped[str | None] = mapped_column(default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    rejection_reason: Mapped[str | None] = mapped_column(default=None)

    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )
