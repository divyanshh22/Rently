"""Renter-facing booking routes: quote -> confirm -> history -> cancel.

Two-step creation is deliberate:
  1. GET  /bookings/quote      — server recomputes the price + availability
  2. POST /bookings/           — creates the PENDING booking from that quote
The browser's calculator is only a preview; money is decided here.
"""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.bookings import bp
from app.bookings.forms import BookingConfirmForm, BookingRequestForm, CancelBookingForm
from app.extensions import db
from app.models import Product, RentalBooking
from app.services import availability_service, booking_service, payment_service, pricing_service
from app.services.booking_service import BookingError


# --------------------------------------------------------------------------
# Quote (step 1)
# --------------------------------------------------------------------------
@bp.route("/quote")
@login_required
def quote():
    """Server-side price + availability check for the chosen dates."""
    form = BookingRequestForm(formdata=request.args)  # reads ?product_slug=&start_date=&end_date=
    product_slug = form.product_slug.data
    start, end = form.start_date.data, form.end_date.data
    if not (product_slug and start and end):
        flash("Please choose your rental dates first.", "error")
        return redirect(url_for("products.product_list"))

    product = Product.query.filter_by(slug=product_slug).first_or_404()
    if not availability_service.is_bookable(product):
        abort(404)

    try:
        booking_service.check_bookable(
            product, current_user, form.start_date.data, form.end_date.data
        )
        price = pricing_service.quote(
            daily=product.daily_price,
            weekly=product.weekly_price,
            monthly=product.monthly_price,
            start=form.start_date.data,
            end=form.end_date.data,
            deposit=product.security_deposit,
        )
        conflict = availability_service.conflict_error(
            product.id, form.start_date.data, form.end_date.data
        )
    except BookingError as exc:
        flash(str(exc), "error")
        return redirect(
            url_for("products.product_detail", slug=product.slug)
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("products.product_detail", slug=product.slug))

    confirm_form = BookingConfirmForm(
        product_id=product.id,
        start_date=price.start_date,
        end_date=price.end_date,
    )
    return render_template(
        "bookings/quote.html",
        product=product,
        price=price,
        conflict=conflict,
        form=confirm_form,
    )


# --------------------------------------------------------------------------
# Create (step 2)
# --------------------------------------------------------------------------
@bp.route("/", methods=["POST"])
@login_required
def create():
    form = BookingConfirmForm()
    if not form.validate_on_submit():
        flash("Invalid booking request.", "error")
        return redirect(url_for("products.product_list"))

    # hidden fields are attacker-controlled: a non-numeric id must 404,
    # never crash int() into a 500
    try:
        product_id = int(form.product_id.data)
    except (TypeError, ValueError):
        abort(404)
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)

    try:
        booking = booking_service.create_booking(
            current_user, product, form.start_date.data, form.end_date.data
        )
    except BookingError as exc:
        flash(str(exc), "error")
        return redirect(url_for("bookings.quote",
                                product_slug=product.slug,
                                start_date=form.start_date.data,
                                end_date=form.end_date.data))

    flash(f"Booking {booking.reference} requested — the owner will review it.", "success")
    return redirect(url_for("bookings.detail", reference=booking.reference))


# --------------------------------------------------------------------------
# History / detail
# --------------------------------------------------------------------------
@bp.route("/")
@login_required
def my_bookings():
    """The renter's own bookings (all statuses), newest first."""
    status = request.args.get("status", "")
    query = RentalBooking.query.filter_by(renter_id=current_user.id)
    if status in RentalBooking.ALL_STATUSES:
        query = query.filter_by(status=status)
    bookings = query.order_by(RentalBooking.created_at.desc()).all()
    return render_template(
        "bookings/my_bookings.html",
        bookings=bookings,
        active_status=status,
    )


@bp.route("/<reference>")
@login_required
def detail(reference):
    booking = booking_service.get_booking(reference, current_user)
    cancel_form = CancelBookingForm()

    # Payment state drives the sidebar CTA (Phase 6).
    # was_paid: a completed booking whose deposit was returned still shows
    # its receipt; the pay button only appears while money is missing.
    paid = payment_service.was_paid(booking)
    return render_template(
        "bookings/detail.html",
        booking=booking,
        cancel_form=cancel_form,
        paid=paid,
        can_pay=(
            booking.status == RentalBooking.APPROVED
            and not paid
            and current_user.id == booking.renter_id
        ),
        can_cancel=booking.status in (
            RentalBooking.PENDING,
            RentalBooking.APPROVED,
        )
        and (current_user.is_admin or booking.renter_id == current_user.id),
    )


@bp.route("/<reference>/cancel", methods=["POST"])
@login_required
def cancel(reference):
    booking = booking_service.get_booking(reference, current_user)
    form = CancelBookingForm()
    # validate_on_submit also re-enables CSRF for this POST in production
    if not form.validate_on_submit():
        flash("Invalid cancellation request.", "error")
        return redirect(url_for("bookings.detail", reference=reference))
    try:
        booking_service.transition(
            booking, "cancel", current_user, reason=form.reason.data
        )
        flash("Booking cancelled.", "success")
    except BookingError as exc:
        flash(str(exc), "error")
    return redirect(url_for("bookings.detail", reference=reference))
