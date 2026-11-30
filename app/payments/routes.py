"""Renter payment routes: checkout page -> charge -> receipt.

The route never decides money: it parses input, calls
payment_service.charge_booking() (which verifies the gateway response
server-side) and renders the outcome. See PHASE1_PLAN §7.
"""
from flask import flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.models import RentalBooking
from app.payments import bp
from app.payments.forms import PayForm
from app.services import booking_service, payment_service
from app.services.payment_service import PaymentError


def _booking_or_404(reference: str) -> RentalBooking:
    """Booking the current user is allowed to see (renter/owner/admin)."""
    return booking_service.get_booking(reference, current_user)


@bp.route("/<reference>")
@login_required
def checkout(reference):
    """Payment page: amount due, card form (or receipt if already paid)."""
    booking = _booking_or_404(reference)
    payments = payment_service.payments_for(booking)
    paid = payment_service.was_paid(booking)

    if booking.status == RentalBooking.PENDING:
        flash("Pay once the owner approves your request.", "error")
        return redirect(url_for("bookings.detail", reference=reference))
    if booking.status in (RentalBooking.REJECTED, RentalBooking.CANCELLED):
        if not paid:
            # nothing was ever charged -> nothing to show here
            flash("This booking was not completed — no payment is due.", "error")
            return redirect(url_for("bookings.detail", reference=reference))
        # charged, then cancelled: fall through so the renter can see
        # their payment records and refund status (the receipt of truth)

    # Owner and admin get a read-only view (they may check "did the renter
    # pay?"); only the renter sees the card form.
    can_pay = current_user.id == booking.renter_id

    return render_template(
        "payments/checkout.html",
        booking=booking,
        payments=payments,
        paid=paid,
        can_pay=can_pay,
        form=PayForm(),
        refunds=[r for p in payments for r in p.refunds],
    )


@bp.route("/<reference>/pay", methods=["POST"])
@login_required
def pay(reference):
    """Charge the card. Success/failure comes from the verified gateway."""
    booking = _booking_or_404(reference)
    form = PayForm()
    if not form.validate_on_submit():
        flash("Please check the card details and try again.", "error")
        return redirect(url_for("payments.checkout", reference=reference))

    try:
        payment_service.charge_booking(
            booking, current_user, form.card_number.data
        )
        flash("Payment confirmed — the owner can now hand over the product.", "success")
    except PaymentError as exc:
        flash(str(exc), "error")
    return redirect(url_for("payments.checkout", reference=reference))
