"""Admin routes: platform dashboard, product moderation, refund queue.

Everything here is ADMIN-only (@roles_required) and every action writes
an auditable record where the schema supports it (refunds track who
processed them; product moderation changes approval_status which the
seller sees on their listing).
"""
from flask import abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from app.admin import bp
from app.extensions import db
from app.models import Payment, Product, Refund, RentalBooking
from app.services import payment_service, report_service
from app.services.payment_service import PaymentError
from app.utils.decorators import roles_required
from app.utils.currency import format_inr


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@bp.route("/")
@login_required
@roles_required("ADMIN")
def dashboard():
    stats = report_service.admin_dashboard()
    return render_template("admin/dashboard.html", stats=stats)


# --------------------------------------------------------------------------
# Product moderation
# --------------------------------------------------------------------------
def _product_or_404(product_id: int) -> Product:
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)
    return product


@bp.route("/products/<int:product_id>/approve", methods=["POST"])
@login_required
@roles_required("ADMIN")
def approve_product(product_id):
    product = _product_or_404(product_id)
    product.approval_status = Product.APPROVED
    db.session.commit()
    flash(f"“{product.title}” is now live on the marketplace.", "success")
    return redirect(url_for("admin.dashboard"))


@bp.route("/products/<int:product_id>/reject", methods=["POST"])
@login_required
@roles_required("ADMIN")
def reject_product(product_id):
    product = _product_or_404(product_id)
    if RentalBooking.query.filter(
        RentalBooking.product_id == product.id,
        RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES),
    ).first():
        flash("This listing has active bookings — hide it instead.", "error")
        return redirect(url_for("admin.dashboard"))
    product.approval_status = Product.REJECTED
    db.session.commit()
    flash(f"“{product.title}” was rejected. The seller can edit and resubmit.", "success")
    return redirect(url_for("admin.dashboard"))


# --------------------------------------------------------------------------
# Refund queue
# --------------------------------------------------------------------------
def _refund_or_404(refund_id: int) -> Refund:
    refund = db.session.get(Refund, refund_id)
    if refund is None:
        abort(404)
    return refund


@bp.route("/refunds/<int:refund_id>/process", methods=["POST"])
@login_required
@roles_required("ADMIN")
def process_refund(refund_id):
    refund = _refund_or_404(refund_id)
    try:
        payment_service.process_refund(refund, current_user)
        flash(
            f"Refund of {format_inr(refund.amount)} processed — "
            f"payment {refund.payment.reference_display} is "
            f"{'REFUNDED' if refund.payment.status == Payment.REFUNDED else 'partially refunded'}.",
            "success",
        )
    except PaymentError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.dashboard"))


@bp.route("/refunds/<int:refund_id>/reject", methods=["POST"])
@login_required
@roles_required("ADMIN")
def reject_refund(refund_id):
    refund = _refund_or_404(refund_id)
    try:
        payment_service.reject_refund(refund, current_user)
        flash("Refund request rejected — the amount is no longer queued.", "success")
    except PaymentError as exc:
        flash(str(exc), "error")
    return redirect(url_for("admin.dashboard"))
