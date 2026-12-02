"""Access-control matrix: every role against every protected surface."""
from datetime import date, timedelta

from tests.conftest import login, make_booking

ANONYMOUS_FORBIDDEN = [
    ("GET", "/dashboard/"),
    ("GET", "/dashboard/wishlist"),
    ("GET", "/bookings/"),
    ("GET", "/auth/profile"),
    ("GET", "/auth/password"),
    ("GET", "/seller/"),
    ("GET", "/seller/products"),
    ("GET", "/seller/products/new"),
    ("GET", "/seller/bookings"),
    ("GET", "/admin/"),
]

CUSTOMER_FORBIDDEN = [
    ("GET", "/seller/"),
    ("GET", "/seller/products"),
    ("GET", "/seller/products/new"),
    ("GET", "/seller/bookings"),
    ("GET", "/admin/"),
    ("POST", "/admin/products/1/approve"),
    ("POST", "/admin/products/1/reject"),
]

SELLER_FORBIDDEN = [
    ("GET", "/admin/"),
    ("POST", "/admin/products/1/approve"),
    ("POST", "/admin/products/1/reject"),
]


def _do(client, method, path):
    if method == "GET":
        return client.get(path, follow_redirects=False)
    return client.post(path, data={}, follow_redirects=False)


def test_anonymous_users_are_redirected_to_login(client):
    for method, path in ANONYMOUS_FORBIDDEN:
        resp = _do(client, method, path)
        assert resp.status_code in (301, 302), f"{method} {path} -> {resp.status_code}"
        assert "/auth/login" in resp.headers.get("Location", ""), path


def test_customer_cannot_open_seller_or_admin(client):
    login(client, "renter1@rently.test")
    for method, path in CUSTOMER_FORBIDDEN:
        resp = _do(client, method, path)
        assert resp.status_code == 403, f"{method} {path} -> {resp.status_code}"


def test_seller_cannot_open_admin(client):
    login(client, "seller1@rently.test")
    for method, path in SELLER_FORBIDDEN:
        resp = _do(client, method, path)
        assert resp.status_code == 403, f"{method} {path} -> {resp.status_code}"


def test_admin_can_open_admin_dashboard(admin_client):
    assert admin_client.get("/admin/").status_code == 200
    assert admin_client.get("/seller/").status_code == 200
    assert admin_client.get("/dashboard/").status_code == 200


def test_seller_can_open_seller_pages(seller_client):
    assert seller_client.get("/seller/").status_code == 200
    assert seller_client.get("/seller/products").status_code == 200
    assert seller_client.get("/seller/bookings").status_code == 200


def test_seller_cannot_edit_other_sellers_product(seller_client, users, products):
    """IDOR guard: seller2 editing seller1's listing -> 403."""
    login(seller_client, "seller2@rently.test")
    resp = seller_client.get(
        f"/seller/products/{products['macbook-pro-14'].id}/edit"
    )
    assert resp.status_code == 403


def test_seller_can_edit_own_product(seller_client, users, products):
    resp = seller_client.get(
        f"/seller/products/{products['macbook-pro-14'].id}/edit"
    )
    assert resp.status_code == 200


def test_seller_cannot_delete_other_sellers_product(seller_client, products):
    login(seller_client, "seller2@rently.test")
    resp = seller_client.post(
        f"/seller/products/{products['macbook-pro-14'].id}/delete"
    )
    assert resp.status_code == 403


def test_seller_product_create_requires_seller_role(renter_client, products):
    resp = renter_client.get("/seller/products/new")
    assert resp.status_code == 403


def test_admin_moderation_requires_admin(renter_client, products):
    resp = renter_client.post(
        f"/admin/products/{products['macbook-pro-14'].id}/approve"
    )
    assert resp.status_code == 403


def test_admin_can_approve_product(admin_client, products, app):
    from app.extensions import db

    products["macbook-pro-14"].approval_status = "PENDING"
    db.session.commit()
    resp = admin_client.post(
        f"/admin/products/{products['macbook-pro-14'].id}/approve",
        follow_redirects=False,
    )
    assert resp.status_code == 302
    db.session.refresh(products["macbook-pro-14"])
    assert products["macbook-pro-14"].approval_status == "APPROVED"


def test_admin_reject_blocks_active_bookings(admin_client, users, products):
    """A listing with blocking bookings must be hidden, not rejected."""
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           date.today() + timedelta(days=30),
                           date.today() + timedelta(days=32))
    resp = admin_client.post(
        f"/admin/products/{products['macbook-pro-14'].id}/reject",
        follow_redirects=True,
    )
    assert b"active bookings" in resp.data
    assert products["macbook-pro-14"].approval_status == "APPROVED"
    assert booking.id is not None


def test_customer_cannot_delete_someones_review(renter_client, users, products):
    """Review deletion: own review or admin only."""
    from app.models import Review

    review = Review.query.filter_by(
        product_id=products["macbook-pro-14"].id
    ).first()
    resp = renter_client.post(
        f"/products/reviews/{review.id}/delete", follow_redirects=True
    )
    # review by renter2 -> renter1 may not delete it
    assert Review.query.filter_by(id=review.id).first() is not None
    assert resp.status_code == 200


def test_owner_cannot_pay_for_someone_elses_booking(renter_client, users,
                                                     products):
    """Seller hitting the pay endpoint on a booking they don't rent."""
    from tests.conftest import approve

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           date.today() + timedelta(days=30),
                           date.today() + timedelta(days=32))
    approve(booking, users["seller1"])
    login(renter_client, "seller1@rently.test")
    resp = renter_client.post(
        f"/payments/{booking.reference}/pay",
        data={"card_number": "4242424242424242"},
        follow_redirects=True,
    )
    assert b"Only the renter can pay" in resp.data


def test_seller_cannot_see_foreign_booking_detail(seller_client, users,
                                                   products):
    # canon-eos-r6 belongs to seller2 (see PRODUCTS seed)
    booking = make_booking(users["renter1"], products["canon-eos-r6"],
                           date.today() + timedelta(days=30),
                           date.today() + timedelta(days=32))
    login(seller_client, "seller2@rently.test")
    resp = seller_client.get(f"/bookings/{booking.reference}")
    assert resp.status_code == 200

    login(seller_client, "seller1@rently.test")
    resp = seller_client.get(f"/bookings/{booking.reference}")
    assert resp.status_code == 403
