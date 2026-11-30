"""Customer dashboard: stats, wishlist, rental history (Phase 6/7)."""
from flask import render_template
from flask_login import current_user, login_required

from app.customer import bp
from app.services import product_service, report_service, wishlist_service


@bp.route("/")
@login_required
def index():
    """One screen: how many rentals are active/pending, money spent,
    wishlist size, and the latest bookings."""
    stats = report_service.customer_dashboard(current_user)
    return render_template("customer/dashboard.html", stats=stats)


@bp.route("/wishlist")
@login_required
def wishlist():
    """Saved products, newest first (hidden/rejected ones are dropped)."""
    items = wishlist_service.items_for(current_user)
    products = [row.product for row in items]
    busy_ids = product_service.busy_product_ids([p.id for p in products])
    return render_template(
        "customer/wishlist.html",
        products=products,
        busy_ids=busy_ids,
        wished_ids={p.id for p in products},
    )
