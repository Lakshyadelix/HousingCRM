"""Money helpers.

The database stores money as integer minor units (pence/cents): 125000 means 1,250.00.
These two functions are the ONLY places that convert between what people type/see
and what is stored, so rounding rules live in exactly one spot.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

SYMBOLS = {"GBP": "£", "USD": "$", "EUR": "€", "INR": "₹", "AUD": "A$", "CAD": "C$"}


def to_minor(text: str | int | float | Decimal | None, *, allow_zero: bool = True) -> int:
    """'1,250.50' -> 125050. Raises ValueError for blank, invalid or negative amounts."""
    if text is None or str(text).strip() == "":
        raise ValueError("Amount is required.")
    cleaned = str(text).strip().replace(",", "")
    for symbol in SYMBOLS.values():
        cleaned = cleaned.replace(symbol, "")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError("Enter an amount like 1250 or 1250.50.") from None
    if not amount.is_finite():
        raise ValueError("Enter an amount like 1250 or 1250.50.")
    if amount < 0:
        raise ValueError("Amount cannot be negative.")
    if amount == 0 and not allow_zero:
        raise ValueError("Amount must be more than zero.")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_minor(minor: int | None) -> str:
    """125050 -> '1250.50' (for pre-filling form inputs)."""
    if minor is None:
        return ""
    sign = "-" if minor < 0 else ""
    minor = abs(int(minor))
    return f"{sign}{minor // 100}.{minor % 100:02d}"


def format_money(minor: int | None, currency: str = "GBP") -> str:
    """125050 -> '£1,250.50' (for display)."""
    if minor is None:
        return "—"
    symbol = SYMBOLS.get(currency, f"{currency} ")
    sign = "-" if minor < 0 else ""
    minor = abs(int(minor))
    return f"{sign}{symbol}{minor // 100:,}.{minor % 100:02d}"
