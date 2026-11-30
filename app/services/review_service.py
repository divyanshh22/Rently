"""Reviews — Phase 7.

Rules (PHASE1_PLAN §2: unique(booking_id, reviewer_id), CHECK 1..5):
- only the renter of a COMPLETED booking may review that rental —
  that's what makes the "verified rental" badge honest;
- one review per booking (DB unique constraint is the final guard);
- rating must be 1..5 (service check + DB CHECK + form validation);
- reviewers may delete their own review; admins may remove any.
"""
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Product, RentalBooking, Review, User


class ReviewError(Exception):
    """A review problem that is safe to show to the user."""


def review_for_booking(booking: RentalBooking) -> Review | None:
    return Review.query.filter_by(booking_id=booking.id).first()


def can_review(user: User | None, booking: RentalBooking) -> bool:
    """Show the review form only to the renter of a finished rental
    that doesn't have a review yet."""
    return (
        user is not None
        and user.is_authenticated
        and booking.renter_id == user.id
        and booking.status == RentalBooking.COMPLETED
        and review_for_booking(booking) is None
    )


def create_review(
    user: User, booking: RentalBooking, rating, comment: str | None
) -> Review:
    """Write the review for a completed rental. Raises ReviewError with
    a friendly message on any rule violation."""
    if booking.renter_id != user.id:
        raise ReviewError("Only the renter can review this rental.")
    if booking.status != RentalBooking.COMPLETED:
        raise ReviewError("Reviews open once the rental is completed.")
    if review_for_booking(booking) is not None:
        raise ReviewError("You have already reviewed this rental.")

    try:
        rating = int(rating)
    except (TypeError, ValueError):
        raise ReviewError("Please choose a rating between 1 and 5.")
    if not 1 <= rating <= 5:
        raise ReviewError("Please choose a rating between 1 and 5.")

    review = Review(
        product_id=booking.product_id,
        reviewer_id=user.id,
        booking_id=booking.id,
        rating=rating,
        comment=(comment or "").strip() or None,
    )
    db.session.add(review)
    try:
        db.session.commit()
    except IntegrityError:
        # unique(booking_id, reviewer_id) — a parallel double-submit
        db.session.rollback()
        raise ReviewError("You have already reviewed this rental.")
    return review


def delete_review(user: User, review: Review) -> None:
    """Own review only — admins may remove any (moderation)."""
    if review.reviewer_id != user.id and not user.is_admin:
        raise ReviewError("You can only remove your own review.")
    db.session.delete(review)
    db.session.commit()


def pending_review_booking(user: User | None, product: Product) -> RentalBooking | None:
    """The booking this user should review on this product page:
    their newest COMPLETED rental without a review yet (or None)."""
    if user is None or not user.is_authenticated:
        return None
    candidates = (
        RentalBooking.query.filter_by(
            product_id=product.id, renter_id=user.id,
            status=RentalBooking.COMPLETED,
        )
        .order_by(RentalBooking.created_at.desc())
        .all()
    )
    for booking in candidates:
        if review_for_booking(booking) is None:
            return booking
    return None
