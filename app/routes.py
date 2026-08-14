"""API endpoints for submitting, listing, and deciding expenses."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.insights import generate_insight
from app.models import Expense
from app.schemas import ExpenseApprove, ExpenseCreate, ExpenseOut, ExpenseReject

router = APIRouter()


@router.post("/expenses", response_model=ExpenseOut, status_code=201)
def create_expense(expense: ExpenseCreate, db: Session = Depends(get_db)) -> Expense:
    """Submit a new expense, normalised to base currency (INR) on write."""
    # TODO: call the FX provider for expense.currency -> INR and use the
    # returned rate to compute base_amount_minor with round-half-up rounding.
    # Until then, base_amount_minor mirrors the original amount unconverted.
    db_expense = Expense(
        description=expense.description,
        category=expense.category,
        submitted_by=expense.submitted_by,
        original_amount_minor=expense.amount_minor,
        original_currency=expense.currency,
        fx_rate_used="1",
        base_amount_minor=expense.amount_minor,
    )
    db.add(db_expense)
    db.commit()
    db.refresh(db_expense)
    return db_expense


@router.get("/expenses", response_model=list[ExpenseOut])
def list_expenses(
    status: str | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
) -> list[Expense]:
    """List expenses, optionally filtered by status and/or category."""
    query = select(Expense)
    if status is not None:
        query = query.where(Expense.status == status)
    if category is not None:
        query = query.where(Expense.category == category)
    return list(db.scalars(query))


@router.get("/expenses/{expense_id}", response_model=ExpenseOut)
def get_expense(expense_id: int, db: Session = Depends(get_db)) -> Expense:
    """Fetch a single expense by id, or 404 if it doesn't exist."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    return expense


@router.post("/expenses/{expense_id}/approve", response_model=ExpenseOut)
def approve_expense(
    expense_id: int, decision: ExpenseApprove, db: Session = Depends(get_db)
) -> Expense:
    """Approve a submitted expense; 409 if it isn't currently submitted."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if expense.status != "submitted":
        raise HTTPException(status_code=409, detail="Expense is not in submitted state")
    expense.status = "approved"
    expense.decided_by = decision.decided_by
    expense.decided_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(expense)
    return expense


@router.post("/expenses/{expense_id}/reject", response_model=ExpenseOut)
def reject_expense(
    expense_id: int, decision: ExpenseReject, db: Session = Depends(get_db)
) -> Expense:
    """Reject a submitted expense; 409 if it isn't currently submitted."""
    expense = db.get(Expense, expense_id)
    if expense is None:
        raise HTTPException(status_code=404, detail="Expense not found")
    if expense.status != "submitted":
        raise HTTPException(status_code=409, detail="Expense is not in submitted state")
    expense.status = "rejected"
    expense.decided_by = decision.decided_by
    expense.decided_at = datetime.now(timezone.utc)
    expense.rejection_reason = decision.reason
    db.commit()
    db.refresh(expense)
    return expense


@router.get("/reports/insights")
def get_insights(db: Session = Depends(get_db)) -> dict[str, str]:
    """Return a short generated summary of spending insights across all expenses."""
    expenses = list(db.scalars(select(Expense)))
    expense_dicts = [ExpenseOut.model_validate(expense).model_dump() for expense in expenses]
    insight = generate_insight(expense_dicts)
    return {"insight": insight}
