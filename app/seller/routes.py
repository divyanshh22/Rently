"""Seller routes: product CRUD + gallery management + booking decisions.

Every route that touches a product verifies ownership through
product_service.owned_product_or_none() — changing the id in the URL
never exposes someone else's listing (403 instead).
"""
from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Category, Product, ProductImage, RentalBooking
from app.seller import bp
from app.seller.forms import ProductImageForm, ProductForm, RejectBookingForm
from app.services import booking_service, product_service, report_service
from app.services.booking_service import BookingError
from app.utils.decorators import roles_required


def _owned(product_id: int) -> Product:
    """Fetch a product the current user is allowed to manage, or 403/404."""
    product = product_service.owned_product_or_none(product_id, current_user)
    if product is None:
        # Distinguish "doesn't exist" from "not yours" only for owners;
        # everyone else just gets 404/403 without info leakage.
        if db.session.get(Product, product_id) is None:
            abort(404)
        abort(403)
    return product


def _categories():
    return Category.query.filter_by(is_active=True).order_by(Category.name).all()


# --------------------------------------------------------------------------
# Seller dashboard (earnings + request queue)
# --------------------------------------------------------------------------
@bp.route("/")
@login_required
@roles_required("SELLER", "ADMIN")
def dashboard():
    """Earnings, pending requests, occupancy and per-product performance."""
    stats = report_service.seller_dashboard(current_user)
    return render_template("seller/dashboard.html", stats=stats)


# --------------------------------------------------------------------------
# My products
# --------------------------------------------------------------------------
@bp.route("/products")
@login_required
@roles_required("SELLER", "ADMIN")
def my_products():
    products = (
        Product.query.filter_by(seller_id=current_user.id)
        .order_by(Product.created_at.desc())
        .all()
    )
    return render_template(
        "seller/products.html",
        products=products,
        product_form=ProductForm(),
    )


# --------------------------------------------------------------------------
# Create / edit
# --------------------------------------------------------------------------
def _handle_form(form: ProductForm, product: Product | None) -> Product | None:
    """Shared create/edit logic. Returns the product on success."""
    if not form.validate_on_submit():
        return None

    data = {
        "title": form.title.data,
        "category_id": form.category_id.data,
        "description": form.description.data,
        "location": form.location.data,
        "daily_price": form.daily_price.data,
        "weekly_price": form.weekly_price.data or None,
        "monthly_price": form.monthly_price.data or None,
        "security_deposit": form.security_deposit.data or 0,
        "min_rental_days": form.min_rental_days.data or 1,
        "max_rental_days": form.max_rental_days.data or 90,
        "is_active": form.is_active.data,
    }

    try:
        if product is None:
            product = product_service.create_product(current_user, data)
            flash("Product submitted for review. It appears publicly once approved.", "success")
        else:
            product = product_service.update_product(product, data)
            flash("Product updated.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
        return None
    return product


@bp.route("/products/new", methods=["GET", "POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def add_product():
    form = ProductForm()
    form.category_id.choices = [(c.id, c.name) for c in _categories()]

    product = _handle_form(form, None)
    if product is not None:
        return redirect(url_for("seller.edit_product", product_id=product.id))

    return render_template("seller/product_form.html", form=form, product=None)


@bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def edit_product(product_id):
    product = _owned(product_id)
    form = ProductForm(obj=product)
    form.category_id.choices = [(c.id, c.name) for c in _categories()]

    updated = _handle_form(form, product)
    if updated is not None:
        return redirect(url_for("seller.edit_product", product_id=product.id))

    image_form = ProductImageForm()
    return render_template(
        "seller/product_form.html",
        form=form,
        product=product,
        image_form=image_form,
    )


# --------------------------------------------------------------------------
# Delete
# --------------------------------------------------------------------------
@bp.route("/products/<int:product_id>/delete", methods=["POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def delete_product(product_id):
    product = _owned(product_id)
    try:
        product_service.delete_product(product)
        flash("Product deleted.", "success")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("seller.my_products"))


# --------------------------------------------------------------------------
# Gallery
# --------------------------------------------------------------------------
@bp.route("/products/<int:product_id>/images", methods=["POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def upload_images(product_id):
    product = _owned(product_id)
    form = ProductImageForm()
    if form.validate_on_submit():
        try:
            saved = product_service.add_product_images(product, form.images.data)
            flash(f"Uploaded {len(saved)} image(s).", "success")
        except ValueError as exc:
            flash(str(exc), "error")
    else:
        for errors in form.errors.values():
            for e in errors:
                flash(e, "error")
    return redirect(url_for("seller.edit_product", product_id=product_id))


@bp.route("/images/<int:image_id>/delete", methods=["POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def delete_image(image_id):
    image = db.session.get(ProductImage, image_id)
    if image is None:
        abort(404)
    product = _owned(image.product_id)
    product_service.delete_product_image_record(image)
    flash("Image removed.", "success")
    return redirect(url_for("seller.edit_product", product_id=product.id))


@bp.route("/images/<int:image_id>/primary", methods=["POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def set_primary_image(image_id):
    image = db.session.get(ProductImage, image_id)
    if image is None:
        abort(404)
    product = _owned(image.product_id)
    product_service.set_primary_image(image)
    flash("Cover image updated.", "success")
    return redirect(url_for("seller.edit_product", product_id=product.id))


# --------------------------------------------------------------------------
# Booking decisions (approve / reject / activate / complete)
# --------------------------------------------------------------------------
def _booking_or_404(booking_id: int) -> RentalBooking:
    """A booking on one of MY products (admins see all), else 403/404."""
    booking = db.session.get(RentalBooking, booking_id)
    if booking is None:
        abort(404)
    if not current_user.is_admin and booking.product.seller_id != current_user.id:
        abort(403)
    return booking


@bp.route("/bookings")
@login_required
@roles_required("SELLER", "ADMIN")
def booking_requests():
    """Incoming + historical bookings for this seller's products."""
    status = request.args.get("status", "")
    query = (
        db.session.query(RentalBooking)
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == current_user.id)
    )
    if status in RentalBooking.ALL_STATUSES:
        query = query.filter(RentalBooking.status == status)
    bookings = query.order_by(RentalBooking.created_at.desc()).all()

    # Per-status counters for the filter tabs (one grouped query)
    counters: dict[str, int] = {}
    rows = (
        db.session.query(RentalBooking.status, db.func.count(RentalBooking.id))
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == current_user.id)
        .group_by(RentalBooking.status)
        .all()
    )
    for row_status, count in rows:
        counters[row_status] = count

    return render_template(
        "seller/bookings.html",
        bookings=bookings,
        active_status=status,
        counters=counters,
        reject_form=RejectBookingForm(),
    )


@bp.route("/bookings/<int:booking_id>/<action>", methods=["POST"])
@login_required
@roles_required("SELLER", "ADMIN")
def decide_booking(booking_id, action):
    """One endpoint for the four seller transitions; the service decides
    whether the transition is legal from the current status."""
    booking = _booking_or_404(booking_id)

    reason = None
    if action == "reject":
        form = RejectBookingForm()
        if not form.validate_on_submit():
            flash("Please give the renter a reason for rejecting.", "error")
            return redirect(url_for("seller.booking_requests"))
        reason = form.reason.data

    try:
        booking_service.transition(booking, action, current_user, reason=reason)
        labels = {
            "approve": "Booking approved.",
            "reject": "Booking rejected.",
            "activate": "Rental marked as ACTIVE (handover done).",
            "complete": "Rental marked as COMPLETED (product returned).",
        }
        flash(labels.get(action, "Booking updated."), "success")
    except BookingError as exc:
        flash(str(exc), "error")
    return redirect(url_for("seller.booking_requests"))
