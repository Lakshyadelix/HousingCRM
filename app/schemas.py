"""Input validation (Pydantic models).

Every piece of data entering the CRM, from a web form or the JSON API, passes through
one of these models first. Bad input is rejected here with a clear per-field message,
before any SQL runs. (The database constraints from M1 are the second line of defence.)
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
PHONE_PATTERN = r"^[0-9+() -]{6,20}$"
POSTCODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 -]{1,9}$"

PATTERN_MESSAGES = {
    "email": "Enter a valid email address, like name@example.com.",
    "phone": "Use 6–20 digits, spaces, +, - or brackets.",
    "postcode": "Enter a valid postcode (2–10 letters/numbers).",
}
DATE_ERROR_TYPES = {"date_parsing", "date_from_datetime_parsing", "date_from_datetime_inexact", "date_type"}


class FormModel(BaseModel):
    """Base for all input models: trims whitespace, treats blank strings as 'not provided'."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _blank_to_none(cls, data):
        if isinstance(data, dict):
            return {k: (None if isinstance(v, str) and not v.strip() else v) for k, v in data.items()}
        return data


# --------------------------------------------------------------------------- M2
PropertyType = Literal["house", "apartment_block", "hmo", "commercial", "other"]
UnitStatus = Literal["vacant", "occupied", "unavailable"]
TenantStatus = Literal["prospect", "active", "former"]


class PropertyIn(FormModel):
    name: str = Field(min_length=1, max_length=120)
    address_line1: str = Field(min_length=1, max_length=200)
    address_line2: str | None = Field(default=None, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    postcode: str = Field(pattern=POSTCODE_PATTERN)
    property_type: PropertyType = "apartment_block"
    notes: str | None = Field(default=None, max_length=2000)


class UnitIn(FormModel):
    property_id: int
    label: str = Field(min_length=1, max_length=50)
    bedrooms: int = Field(default=1, ge=0, le=20)
    market_rent_minor: int = Field(default=0, ge=0)
    status: UnitStatus = "vacant"


class TenantIn(FormModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: str | None = Field(default=None, max_length=254, pattern=EMAIL_PATTERN)
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)
    date_of_birth: date | None = None
    emergency_contact: str | None = Field(default=None, max_length=200)
    status: TenantStatus = "prospect"
    notes: str | None = Field(default=None, max_length=2000)


# --------------------------------------------------------------------------- M3
Role = Literal["admin", "manager", "viewer"]


class UserCreate(FormModel):
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    full_name: str = Field(min_length=1, max_length=120)
    role: Role = "viewer"
    password: str = Field(min_length=8, max_length=200)


class UserUpdate(FormModel):
    full_name: str = Field(min_length=1, max_length=120)
    role: Role
    is_active: bool = True


class PasswordChange(FormModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)
    confirm_password: str

    @model_validator(mode="after")
    def _passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("New password and confirmation don't match.")
        return self


# --------------------------------------------------------------------------- M5
PaymentMethod = Literal["bank_transfer", "card", "cash", "cheque", "other"]


class LeaseIn(FormModel):
    unit_id: int
    tenant_ids: list[int] = Field(min_length=1)   # first one is the primary tenant
    start_date: date
    end_date: date | None = None                   # None = rolling / periodic tenancy
    rent_minor: int = Field(gt=0)
    rent_frequency: Literal["weekly", "monthly"] = "monthly"
    rent_due_day: int = Field(default=1, ge=1, le=28)
    deposit_minor: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("End date can't be before the start date.")
        if len(set(self.tenant_ids)) != len(self.tenant_ids):
            raise ValueError("A tenant is listed twice.")
        return self


class PaymentIn(FormModel):
    paid_on: date
    amount_minor: int = Field(gt=0)
    method: PaymentMethod = "bank_transfer"
    reference: str | None = Field(default=None, max_length=100)


class LeaseEnd(FormModel):
    end_date: date
    terminated: bool = False   # False = ended normally, True = terminated early


# --------------------------------------------------------------------------- M6
Category = Literal["plumbing", "electrical", "heating", "appliance", "structural", "pest", "general"]
Priority = Literal["low", "medium", "high", "emergency"]
MaintenanceStatus = Literal["open", "assigned", "in_progress", "on_hold", "resolved", "closed", "cancelled"]


class MaintenanceIn(FormModel):
    unit_id: int
    reported_by_tenant_id: int | None = None
    title: str = Field(min_length=3, max_length=150)
    description: str | None = Field(default=None, max_length=4000)
    category: Category = "general"
    priority: Priority = "medium"
    assigned_to: str | None = Field(default=None, max_length=120)
    cost_minor: int | None = Field(default=None, ge=0)


class StatusChange(FormModel):
    status: MaintenanceStatus
    note: str | None = Field(default=None, max_length=2000)
    assigned_to: str | None = Field(default=None, max_length=120)


class NoteIn(FormModel):
    body: str = Field(min_length=1, max_length=2000)


def parse(model: type[BaseModel], data: dict):
    """Validate a form dict; on failure raise ValidationFailed carrying per-field messages."""
    from app.errors import ValidationFailed

    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ValidationFailed("Please fix the highlighted fields.", field_errors(exc)) from None


def field_errors(exc: ValidationError) -> dict[str, str]:
    """Turn Pydantic's error list into {field_name: friendly message} for forms."""
    out: dict[str, str] = {}
    for err in exc.errors():
        field = str(err["loc"][0]) if err["loc"] else "__all__"
        if err["type"] == "missing" or err.get("input") is None:
            message = "This field is required."
        elif err["type"] == "string_pattern_mismatch":
            message = PATTERN_MESSAGES.get(field, "Invalid format.")
        elif err["type"] in DATE_ERROR_TYPES:
            message = "Enter a date as YYYY-MM-DD, like 2026-01-31."
        else:
            message = err["msg"]
        out.setdefault(field, message)
    return out
