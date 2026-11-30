"""Rental booking lifecycle — the heart of the marketplace.

Double-booking prevention (3 defenses, per PHASE1_PLAN §5):
  1. Overlap query against BLOCKING statuses (PENDING/APPROVED/ACTIVE)
  2. `SELECT product FOR UPDATE` inside one transaction — serializes
     concurrent requests for the SAME product on MySQL (no-op on SQLite
     tests, where the single-writer lock already serializes everything)
  3. DB CHECK constraint: end_date >= start_date (last line of defense)

Every status change writes a booking_status_history row (audit trail).
Business rules live here; routes only parse input and render output.
"""
from datetime import date

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import BookingStatusHistory, Product, RentalBooking, User
from app.services import availability_service, payment_service, pricing_service


class BookingError(Exception):
    """A booking problem that is safe to show to the user."""


# (from_statuses) -> allowed next statuses. Mirrors PHASE1_PLAN §4.
TRANSITIONS: dict[str, set[str]] = {
    RentalBooking.PENDING: {RentalBooking.APPROVED, RentalBooking.REJECTED, RentalBooking.CANCELLED},
    RentalBooking.APPROVED: {RentalBooking.ACTIVE, RentalBooking.CANCELLED},
    RentalBooking.ACTIVE: {RentalBooking.COMPLETED},
    RentalBooking.REJECTED: set(),
    RentalBooking.COMPLETED: set(),
    RentalBooking.CANCELLED: set(),
}

# Which roles may trigger which transition
SELLER_ACTIONS = {"approve", "reject", "activate", "complete"}
# Cancel is deliberately shared: either side (or an admin) may back out
# of a booking that has not started yet — REJECTED stays owner-only.
RENTER_ACTIONS = {"cancel"}
OWNER_CANCEL = {"cancel"}


def _new_reference() -> str:
    """Human-friendly unique reference, e.g. 'RNT-8F3K2M9X'."""
    import secrets

    return "RNT-" + secrets.token_hex(4).upper()


def check_bookable(product: Product, renter: User, start: date, end: date) -> None:
    """All validation that does not need the row lock. Raises BookingError."""
    if product.seller_id == renter.id:
        raise BookingError("You cannot rent your own product.")
    if not availability_service.is_bookable(product):
        raise BookingError("This product is not available for booking.")
    if start is None or end is None:
        raise BookingError("Please choose both a start and an end date.")
    if end < start:
        raise BookingError("The end date must be on or after the start date.")
    if start < date.today():
        raise BookingError("Bookings cannot start in the past.")
    days = pricing_service.rental_days(start, end)
    if days < product.min_rental_days:
        raise BookingError(
            f"Minimum rental is {product.min_rental_days} day(s)."
        )
    if days > product.max_rental_days:
        raise BookingError(
            f"Maximum rental is {product.max_rental_days} days."
        )


def create_booking(renter: User, product: Product, start: date, end: date) -> RentalBooking:
    """Create a PENDING booking with prices snapped from the product.

    The overlap re-check runs AFTER acquiring the row lock, so two
    simultaneous requests for the same dates cannot both succeed:
    the loser blocks on FOR UPDATE, then sees the winner's row.
    """
    check_bookable(product, renter, start, end)

    q = pricing_service.quote(
        daily=product.daily_price,
        weekly=product.weekly_price,
        monthly=product.monthly_price,
        start=start,
        end=end,
        deposit=product.security_deposit,
    )

    try:
        # --- Defense #2: lock THIS product row for the transaction ---
        locked = (
            db.session.query(Product)
            .filter(Product.id == product.id)
            .with_for_update()
            .first()
        )
        if locked is None:
            raise BookingError("This product no longer exists.")

        # Re-validate against the calendar *while holding the lock*
        conflict = availability_service.conflict_error(
            product.id, start, end
        )
        if conflict:
            raise BookingError(conflict)

        booking = RentalBooking(
            reference=_new_reference(),
            product_id=product.id,
            renter_id=renter.id,
            start_date=start,
            end_date=end,
            rental_days=q.days,
            daily_rate=product.daily_price,
            weekly_rate=product.weekly_price,
            monthly_rate=product.monthly_price,
            rental_price=q.rental_price,
            security_deposit=q.security_deposit,
            additional_charges=q.additional_charges,
            total_amount=q.total_amount,
            status=RentalBooking.PENDING,
        )
        db.session.add(booking)
        db.session.flush()  # get booking.id before writing history

        db.session.add(
            BookingStatusHistory(
                booking_id=booking.id,
                old_status=None,
                new_status=RentalBooking.PENDING,
                changed_by=renter.id,
                note="Booking requested",
            )
        )
        db.session.commit()
    except BookingError:
        db.session.rollback()
        raise
    except IntegrityError:
        db.session.rollback()
        raise BookingError("Could not create the booking — please try again.")

    return booking


def _require_transition(booking: RentalBooking, action: str, actor: User) -> str:
    """Validate state + permissions. Returns the new status."""
    if action in SELLER_ACTIONS:
        if not (actor.is_admin or booking.product.seller_id == actor.id):
            raise BookingError("Only the product owner can do that.")
    elif action in RENTER_ACTIONS:
        # cancel: renter, owner or admin; other actions in the set: renter only
        if action in OWNER_CANCEL:
            allowed = (
                actor.is_admin
                or booking.renter_id == actor.id
                or booking.product.seller_id == actor.id
            )
        else:
            allowed = actor.is_admin or booking.renter_id == actor.id
        if not allowed:
            raise BookingError(
                "Only the renter or the owner can cancel a booking."
            )
    else:
        raise BookingError("Unknown action.")

    new_statuses = TRANSITIONS.get(booking.status, set())
    planned = {
        "approve": RentalBooking.APPROVED,
        "reject": RentalBooking.REJECTED,
        "activate": RentalBooking.ACTIVE,
        "complete": RentalBooking.COMPLETED,
        "cancel": RentalBooking.CANCELLED,
    }.get(action)
    if planned is None or planned not in new_statuses:
        raise BookingError(
            f"A booking cannot go from {booking.status} to {action.upper()}."
        )
    return planned


def transition(
    booking: RentalBooking,
    action: str,
    actor: User,
    reason: str | None = None,
) -> RentalBooking:
    """Apply a status change + write the audit trail, atomically.

    Payment rules baked in (PHASE1_PLAN §7):
      - hand-over (activate) requires a verified SUCCESS payment
      - cancellation refunds everything paid (rental + deposit)
      - completion refunds the deposit only (rental earned)
    Refund rows are flushed here and committed with the status change, so
    a booking can never be CANCELLED without its refund request (or vice
    versa) — one transaction, one truth.
    """
    new_status = _require_transition(booking, action, actor)

    # Approving must re-check the calendar: blocked dates or another
    # PENDING booking may have appeared since this one was requested.
    if action == "approve":
        conflict = availability_service.conflict_error(
            booking.product_id,
            booking.start_date,
            booking.end_date,
            exclude_booking_id=booking.id,
        )
        if conflict:
            raise BookingError(conflict)

    # No verified payment -> the product never leaves the owner's hands.
    if action == "activate" and not payment_service.is_paid(booking):
        raise BookingError(
            "Payment must be received before the product can be handed over."
        )

    old_status = booking.status
    booking.status = new_status
    if action == "reject":
        booking.reject_reason = (reason or "").strip() or None
    if action == "cancel":
        booking.cancel_reason = (reason or "").strip() or None

    # --- money side-effects, same transaction as the status change -------
    if action == "cancel":
        payment_service.auto_refund_booking(
            booking, reason="Booking cancelled — full refund"
        )
    elif action == "complete":
        payment_service.auto_refund_booking(
            booking, reason="Deposit returned after completion",
            deposit_only=True,
        )

    db.session.add(
        BookingStatusHistory(
            booking_id=booking.id,
            old_status=old_status,
            new_status=new_status,
            changed_by=actor.id,
            note=(reason or "").strip() or None,
        )
    )
    db.session.commit()
    return booking


def get_booking(reference: str, actor: User) -> RentalBooking:
    """Fetch a booking the actor is allowed to see, or raise 403/404.

    Renters see their own bookings; sellers see bookings on their own
    products; admins see everything. Everyone else gets 404 first
    (never confirm that a reference exists) then 403.
    """
    from flask import abort

    booking = RentalBooking.query.filter_by(reference=reference).first()
    if booking is None:
        abort(404)
    allowed = (
        actor.is_admin
        or booking.renter_id == actor.id
        or booking.product.seller_id == actor.id
    )
    if not allowed:
        abort(403)
    return booking
