"""Availability: is a product free for a date range?

Three blockers can occupy a product's calendar:
  1. Bookings in a BLOCKING status (PENDING / APPROVED / ACTIVE)
  2. Seller-blocked dates (maintenance, personal use)
  3. The product itself must be bookable (approved + active)

REJECTED / CANCELLED / COMPLETED bookings never block the calendar.

The overlap rule is the classic half-open interval test:
    existing.start <= new.end AND existing.end >= new.start
(i.e. the two ranges share at least one day).
"""
from datetime import date

from app.extensions import db
from app.models import Product, ProductBlockedDate, RentalBooking


def overlapping_bookings(
    product_id: int,
    start: date,
    end: date,
    exclude_booking_id: int | None = None,
    for_update: bool = False,
) -> list[RentalBooking]:
    """Blocking bookings that share at least one day with [start, end].

    for_update=True locks the matching rows until the transaction ends
    (real row locks on MySQL; a harmless no-op on SQLite in tests).
    """
    query = db.session.query(RentalBooking).filter(
        RentalBooking.product_id == product_id,
        RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES),
        RentalBooking.start_date <= end,
        RentalBooking.end_date >= start,
    )
    if exclude_booking_id is not None:
        query = query.filter(RentalBooking.id != exclude_booking_id)
    if for_update:
        query = query.with_for_update()
    return query.all()


def blocked_dates_between(product_id: int, start: date, end: date) -> list[ProductBlockedDate]:
    """Dates the owner explicitly blocked inside the requested range."""
    return (
        ProductBlockedDate.query.filter(
            ProductBlockedDate.product_id == product_id,
            ProductBlockedDate.blocked_date >= start,
            ProductBlockedDate.blocked_date <= end,
        ).all()
    )


def is_bookable(product: Product) -> bool:
    """Publicly rentable = admin-approved AND not hidden by the owner."""
    return product.approval_status == Product.APPROVED and product.is_active


def conflict_error(
    product_id: int,
    start: date,
    end: date,
    exclude_booking_id: int | None = None,
) -> str | None:
    """None when the range is free, otherwise a safe user-facing reason."""
    if overlapping_bookings(product_id, start, end, exclude_booking_id):
        return "Those dates were just booked by someone else — please pick another range."
    if blocked_dates_between(product_id, start, end):
        return "The owner has blocked some of these dates — please pick another range."
    return None
