"""Phase 7 tests: wishlist toggle + verified reviews + product cards."""
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import Category, Product, RentalBooking, Review, Wishlist
from app.services import (
    auth_service,
    booking_service,
    product_service,
    review_service,
    wishlist_service,
)
from app.services.review_service import ReviewError
from tests.conftest import login


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def category(app):
    cat = Category(name="Cameras", slug="cameras", icon="camera", is_active=True)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def seller(app):
    return auth_service.create_user(
        username="seller1", email="s1@example.com", password="supersecret1",
        full_name="Seller One", role_name="SELLER",
    )


@pytest.fixture()
def renter(app):
    return auth_service.create_user(
        username="renter1", email="r1@example.com", password="supersecret1",
        full_name="Renter One", role_name="CUSTOMER",
    )


@pytest.fixture()
def product(app, seller, category):
    product = product_service.create_product(
        seller,
        {
            "title": "Test Camera Kit",
            "category_id": category.id,
            "description": "A perfectly decent camera kit for testing purposes.",
            "location": "Berlin",
            "daily_price": 40,
            "weekly_price": 240,
            "monthly_price": None,
            "security_deposit": 100,
            "min_rental_days": 1,
            "max_rental_days": 30,
            "is_active": True,
        },
    )
    product.approval_status = Product.APPROVED
    product.is_active = True
    db.session.commit()
    return product


def _make_completed_booking(renter, product):
    b = booking_service.create_booking(
        renter, product,
        date.today() + timedelta(days=10), date.today() + timedelta(days=13),
    )
    booking_service.transition(b, "approve", product.seller)
    from app.services import payment_service

    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "activate", product.seller)
    booking_service.transition(b, "complete", product.seller)
    return b


# ---------------------------------------------------------------------------
# Wishlist
# ---------------------------------------------------------------------------
def test_toggle_saves_then_unsaves(app, renter, product):
    assert wishlist_service.is_wished(renter, product) is False

    assert wishlist_service.toggle(renter, product) is True
    assert wishlist_service.is_wished(renter, product) is True

    assert wishlist_service.toggle(renter, product) is False
    assert wishlist_service.is_wished(renter, product) is False


def test_toggle_idempotent_on_double_click(app, renter, product):
    wishlist_service.toggle(renter, product)
    wishlist_service.toggle(renter, product)   # unsaved
    wishlist_service.toggle(renter, product)   # saved again

    rows = Wishlist.query.filter_by(
        user_id=renter.id, product_id=product.id
    ).all()
    assert len(rows) == 1                       # UNIQUE constraint holds


def test_items_for_excludes_hidden_products(app, renter, product, category):
    assert wishlist_service.toggle(renter, product) is True

    from app.models import Product
    hidden = Product(
        seller_id=product.seller_id, category_id=category.id,
        title="Hidden Listing", slug="hidden-list",
        description="Not public.", location="Berlin",
        daily_price=10, security_deposit=0,
        min_rental_days=1, max_rental_days=10,
        is_active=False, approval_status=Product.APPROVED,
    )
    db.session.add(hidden)
    db.session.commit()
    wishlist_service.toggle(renter, hidden)

    items = wishlist_service.items_for(renter)
    assert [i.product.id for i in items] == [product.id]


# ---------------------------------------------------------------------------
# Reviews
# ---------------------------------------------------------------------------
def test_only_renter_can_review(app, renter, seller, product):
    b = _make_completed_booking(renter, product)

    with pytest.raises(ReviewError, match="Only the renter"):
        review_service.create_review(seller, b, 5, "nice")

    review_service.create_review(renter, b, 4, "Great camera.")
    assert Review.query.filter_by(booking_id=b.id).count() == 1

    with pytest.raises(ReviewError, match="already reviewed"):
        review_service.create_review(renter, b, 1, "again")


def test_cannot_review_unfinished_booking(app, renter, product):
    b = booking_service.create_booking(
        renter, product,
        date.today() + timedelta(days=10), date.today() + timedelta(days=13),
    )
    booking_service.transition(b, "approve", product.seller)

    with pytest.raises(ReviewError, match="completed"):
        review_service.create_review(renter, b, 4, "too early")


def test_review_rating_clamped(app, renter, product):
    b = _make_completed_booking(renter, product)

    with pytest.raises(ReviewError):
        review_service.create_review(renter, b, 0, "no stars")
    with pytest.raises(ReviewError):
        review_service.create_review(renter, b, 6, "too many stars")

    review_service.create_review(renter, b, 1, "lowest ok")
    assert Review.query.first().rating == 1


def test_own_review_deletable_stranger_cannot(app, renter, seller, product):
    b = _make_completed_booking(renter, product)
    review_service.create_review(renter, b, 5, "love it")

    review = Review.query.first()
    with pytest.raises(ReviewError, match="own review"):
        review_service.delete_review(seller, review)   # seller is not admin

    review_service.delete_review(renter, review)
    assert Review.query.count() == 0


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def test_http_toggle_wishlist(client, renter, product):
    login(client, "r1@example.com", "supersecret1")
    resp = client.post(f"/products/{product.slug}/wishlist", follow_redirects=True)
    assert resp.status_code == 200
    assert b"Saved to your wishlist" in resp.data
    assert wishlist_service.is_wished(renter, product) is True


def test_http_create_review(client, renter, product):
    b = _make_completed_booking(renter, product)

    login(client, "r1@example.com", "supersecret1")
    resp = client.post(
        f"/products/{product.slug}/reviews",
        data={"booking_id": b.id, "rating": "4", "comment": "works well"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"review is live" in resp.data
    review = Review.query.filter_by(booking_id=b.id).first()
    assert review.rating == 4

    resp = client.get(f"/products/{product.slug}")
    assert b"works well" in resp.data


def test_http_create_review_requires_login(client, product):
    resp = client.post(
        f"/products/{product.slug}/reviews",
        data={"booking_id": 1, "rating": "5", "comment": "x"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_http_wishlist_page_shows_saved(client, renter, product):
    login(client, "r1@example.com", "supersecret1")
    client.post(f"/products/{product.slug}/wishlist")
    resp = client.get("/dashboard/wishlist")
    assert resp.status_code == 200
    assert b"Test Camera Kit" in resp.data
