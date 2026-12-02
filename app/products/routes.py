"""Public product browsing: list with filters/search, detail (Phase 4),
wishlist toggle + verified reviews (Phase 7)."""
from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Category, Product, Review
from app.products import bp
from app.products.forms import ReviewForm
from app.services import product_service, review_service, wishlist_service
from app.services.review_service import ReviewError


def _float_arg(name: str) -> float | None:
    try:
        value = request.args.get(name, type=float)
    except (TypeError, ValueError):
        return None
    return value if value is not None and value >= 0 else None


@bp.route("/<slug>")
def product_detail(slug):
    """Public product page: gallery, price calculator, owner, reviews.

    Only APPROVED + active listings are reachable — a pending or
    hidden product returns 404 even if someone guesses the URL.
    """
    product = Product.query.filter_by(slug=slug).first_or_404()
    if product.approval_status != Product.APPROVED or not product.is_active:
        abort(404)

    # Popularity signal for the "Most viewed" sort (one small write per view)
    product.views_count += 1
    db.session.commit()

    reviews = (
        Review.query.filter_by(product_id=product.id)
        .order_by(Review.created_at.desc())
        .limit(20)
        .all()
    )
    owner_product_count = Product.query.filter(
        Product.seller_id == product.seller_id,
        Product.approval_status == Product.APPROVED,
        Product.is_active.is_(True),
    ).count()

    busy_ids = product_service.busy_product_ids([product.id])

    # Phase 7: heart state + "you rented this, leave a review" prompt
    wished = wishlist_service.is_wished(current_user, product)
    pending_booking = review_service.pending_review_booking(current_user, product)

    return render_template(
        "products/detail.html",
        product=product,
        owner=product.seller,
        reviews=reviews,
        owner_product_count=owner_product_count,
        available_today=product.id not in busy_ids,
        avg_rating=product.average_rating,
        review_count=len(reviews),
        wished=wished,
        review_form=ReviewForm(booking_id=pending_booking.id if pending_booking else ""),
        pending_booking=pending_booking,
    )


@bp.route("/")
def product_list():
    """Discovery page: search + filters + sort + pagination.

    Everything is a plain GET so the URL is shareable/bookmarkable
    and works without JavaScript.
    """
    q = (request.args.get("q") or "").strip() or None
    category = (request.args.get("category") or "").strip() or None
    location = (request.args.get("location") or "").strip() or None
    min_price = _float_arg("min_price")
    max_price = _float_arg("max_price")
    available_only = request.args.get("available") == "1"
    sort = request.args.get("sort", "newest")
    page = request.args.get("page", 1, type=int) or 1

    query = product_service.browse_query(
        q=q,
        category=category,
        min_price=min_price,
        max_price=max_price,
        location=location,
        available_only=available_only,
        sort=sort,
    )

    per_page = current_app.config["PRODUCTS_PER_PAGE"]
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    products = pagination.items

    # Availability badges for this page in a single query
    busy_ids = product_service.busy_product_ids([p.id for p in products])
    wished_ids = wishlist_service.wished_ids(current_user)

    categories = Category.query.filter_by(is_active=True).order_by(Category.name).all()
    locations = (
        db.session.query(Product.location)
        .filter(Product.approval_status == Product.APPROVED,
                Product.is_active.is_(True))
        .distinct()
        .order_by(Product.location)
        .all()
    )

    # Query args to preserve when paginating (skip empty defaults)
    filters_query = {}
    for key, value in (("q", q), ("category", category), ("location", location)):
        if value:
            filters_query[key] = value
    if min_price is not None:
        filters_query["min_price"] = f"{min_price:g}"
    if max_price is not None:
        filters_query["max_price"] = f"{max_price:g}"
    if available_only:
        filters_query["available"] = "1"
    if sort != "newest":
        filters_query["sort"] = sort

    return render_template(
        "products/list.html",
        products=products,
        pagination=pagination,
        busy_ids=busy_ids,
        wished_ids=wished_ids,
        categories=categories,
        locations=[loc[0] for loc in locations],
        filters_query=filters_query,
        filters={
            "q": q or "",
            "category": category or "",
            "location": location or "",
            "min_price": "" if min_price is None else f"{min_price:g}",
            "max_price": "" if max_price is None else f"{max_price:g}",
            "available": available_only,
            "sort": sort,
        },
        sort_label=product_service.SORTS.get(sort, product_service.SORTS["newest"])[0],
    )


# --------------------------------------------------------------------------
# Wishlist (Phase 7)
# --------------------------------------------------------------------------
@bp.route("/<slug>/wishlist", methods=["POST"])
@login_required
def toggle_wishlist(slug):
    """Save/unsave a product. Idempotent — the DB unique constraint
    makes a double-click safe. Redirects back to where you came from."""
    product = Product.query.filter_by(slug=slug).first_or_404()
    if product.approval_status != Product.APPROVED or not product.is_active:
        abort(404)

    saved = wishlist_service.toggle(current_user, product)
    flash(
        "Saved to your wishlist." if saved else "Removed from your wishlist.",
        "success",
    )
    # request.referrer can be an external URL — only follow same-site paths
    back = request.referrer or ""
    if not back.startswith(request.host_url):
        back = url_for("products.product_detail", slug=slug)
    return redirect(back)


# --------------------------------------------------------------------------
# Reviews (Phase 7) — verified rentals only
# --------------------------------------------------------------------------
@bp.route("/<slug>/reviews", methods=["POST"])
@login_required
def create_review(slug):
    """Write a review for a COMPLETED rental of this product.

    The hidden booking_id is re-checked server-side: it must be the
    current user's own completed booking (review_service enforces it).
    """
    product = Product.query.filter_by(slug=slug).first_or_404()
    form = ReviewForm()
    if not form.validate_on_submit():
        flash("Please choose a rating between 1 and 5.", "error")
        return redirect(url_for("products.product_detail", slug=slug))

    from app.models import RentalBooking

    # hidden field is attacker-controlled: non-numeric must 404, not 500
    try:
        booking_id = int(form.booking_id.data)
    except (TypeError, ValueError):
        abort(404)
    booking = db.session.get(RentalBooking, booking_id)
    if booking is None or booking.product_id != product.id:
        abort(404)

    try:
        review_service.create_review(
            current_user, booking, form.rating.data, form.comment.data
        )
        flash("Thanks — your review is live.", "success")
    except ReviewError as exc:
        flash(str(exc), "error")
    return redirect(
        url_for("products.product_detail", slug=slug) + "#reviews"
    )


@bp.route("/reviews/<int:review_id>/delete", methods=["POST"])
@login_required
def delete_review(review_id):
    """Remove your own review (admins may remove any)."""
    review = db.session.get(Review, review_id)
    if review is None:
        abort(404)
    slug = review.product.slug
    try:
        review_service.delete_review(current_user, review)
        flash("Review removed.", "success")
    except ReviewError as exc:
        flash(str(exc), "error")
    return redirect(url_for("products.product_detail", slug=slug) + "#reviews")
