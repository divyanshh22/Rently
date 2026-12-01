"""Pure pricing math — no database, no Flask, just dates and money.

The algorithm (mirrored by the JS calculator on the product page):

    duration  -> full months -> full weeks -> remaining days
    rental    = months*monthly + weeks*weekly + days*daily
    total     = rental + additional charges + refundable deposit

A missing weekly/monthly rate simply skips that tier, which is exactly
the same as charging daily*7 / daily*30 (i.e. no discount) — so the
total never changes depending on which optional rates exist.

Everything is Decimal: float rounding must never reach the database.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from app.utils.currency import format_inr


def _money(value) -> Decimal:
    """Normalise int/float/str/None into a 2-dp Decimal."""
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def rental_days(start: date, end: date) -> int:
    """Inclusive day count: Jan 1 -> Jan 1 is a 1-day rental."""
    return (end - start).days + 1


@dataclass
class Quote:
    """Server-computed price for one date range (never trust the client)."""

    start_date: date
    end_date: date
    days: int
    months: int
    weeks: int
    remaining_days: int
    lines: list = field(default_factory=list)   # [(label, amount), ...]
    rental_price: Decimal = Decimal("0.00")
    security_deposit: Decimal = Decimal("0.00")
    additional_charges: Decimal = Decimal("0.00")
    total_amount: Decimal = Decimal("0.00")


def quote(
    daily,
    weekly,
    monthly,
    start: date,
    end: date,
    deposit=0,
    additional_charges=0,
) -> Quote:
    """Split a rental into months/weeks/days and price each tier.

    Raises ValueError when the range is invalid — callers (forms, the
    quote page, create_booking) surface that message to the user.
    """
    if start is None or end is None:
        raise ValueError("Please choose both a start and an end date.")
    days = rental_days(start, end)
    if days < 1:
        raise ValueError("The end date must be on or after the start date.")

    daily = _money(daily)
    weekly = _money(weekly) if weekly else None
    monthly = _money(monthly) if monthly else None

    months = (days // 30) if monthly else 0
    rest = days - months * 30
    weeks = (rest // 7) if weekly else 0
    remaining = rest - weeks * 7

    q = Quote(
        start_date=start,
        end_date=end,
        days=days,
        months=months,
        weeks=weeks,
        remaining_days=remaining,
        security_deposit=_money(deposit),
        additional_charges=_money(additional_charges),
    )

    if months:
        amount = _money(months * monthly)
        q.rental_price += amount
        q.lines.append((f"{months} month(s) x {format_inr(monthly)}", amount))
    if weeks:
        amount = _money(weeks * weekly)
        q.rental_price += amount
        q.lines.append((f"{weeks} week(s) x {format_inr(weekly)}", amount))
    if remaining:
        amount = _money(remaining * daily)
        q.rental_price += amount
        q.lines.append((f"{remaining} day(s) x {format_inr(daily)}", amount))

    q.total_amount = q.rental_price + q.additional_charges + q.security_deposit
    return q
