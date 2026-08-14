"""Pydantic v2 request/response models for the expenses API."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpenseCreate(BaseModel):
    """Request body for submitting a new expense."""

    description: str
    amount_minor: int = Field(gt=0)
    currency: str
    category: str
    submitted_by: str

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        """Normalise and enforce a 3-letter ISO 4217 currency code."""
        value = value.upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code")
        return value


class ExpenseApprove(BaseModel):
    """Request body for approving a submitted expense."""

    decided_by: str


class ExpenseReject(BaseModel):
    """Request body for rejecting a submitted expense."""

    decided_by: str
    reason: str


class ExpenseOut(BaseModel):
    """Full expense record returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    description: str
    category: str
    submitted_by: str
    original_amount_minor: int
    original_currency: str
    fx_rate_used: str
    base_amount_minor: int
    status: str
    decided_by: str | None
    decided_at: datetime | None
    rejection_reason: str | None
    created_at: datetime
