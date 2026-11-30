"""Product module tests: detail page, seller CRUD, image upload security,
ownership protection (URL guessing) and authorization."""
import io

import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage

from app.extensions import db
from app.models import Category, Product, User
from app.services import auth_service, product_service
from tests.conftest import login, register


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
    user = auth_service.create_user(
        username="seller1", email="s1@example.com", password="supersecret1",
        full_name="Seller One", role_name="SELLER",
    )
    return user


@pytest.fixture()
def other_seller(app):
    return auth_service.create_user(
        username="seller2", email="s2@example.com", password="supersecret1",
        full_name="Seller Two", role_name="SELLER",
    )


@pytest.fixture()
def customer(app):
    return auth_service.create_user(
        username="buyer1", email="b1@example.com", password="supersecret1",
        full_name="Buyer One", role_name="CUSTOMER",
    )


@pytest.fixture()
def product(app, seller, category):
    return product_service.create_product(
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


def _png_file() -> FileStorage:
    """A real 10x10 PNG as a properly-named upload.

    NOTE: a bare BytesIO has no usable .filename for Werkzeug's test
    client, so uploads must be wrapped in FileStorage.
    """
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), (79, 70, 229)).save(buf, format="PNG")
    buf.seek(0)
    return FileStorage(stream=buf, filename="pixel.png")


# ---------------------------------------------------------------------------
# Product detail page
# ---------------------------------------------------------------------------
def test_detail_page_loads(client, product):
    product.approval_status = Product.APPROVED
    db.session.commit()
    resp = client.get(f"/products/{product.slug}")
    assert resp.status_code == 200
    assert b"Test Camera Kit" in resp.data


def test_detail_404_for_unknown_slug(client):
    assert client.get("/products/no-such-product").status_code == 404


def test_detail_404_for_unapproved_product(client, product):
    """A PENDING product must not leak through a guessed URL."""
    assert product.approval_status == Product.PENDING
    resp = client.get(f"/products/{product.slug}")
    assert resp.status_code == 404


def test_detail_404_for_hidden_product(client, product):
    product.approval_status = Product.APPROVED
    product.is_active = False
    db.session.commit()
    assert client.get(f"/products/{product.slug}").status_code == 404


def test_detail_increments_views(client, product):
    product.approval_status = Product.APPROVED
    db.session.commit()
    client.get(f"/products/{product.slug}")
    client.get(f"/products/{product.slug}")
    db.session.refresh(product)
    assert product.views_count >= 2


# ---------------------------------------------------------------------------
# Listing discovery
# ---------------------------------------------------------------------------
def test_listing_shows_only_approved_active(client, product, seller, category):
    other = product_service.create_product(
        seller,
        {
            "title": "Hidden Gadget", "category_id": category.id,
            "description": "Should not appear in the public listing at all.",
            "location": "Berlin", "daily_price": 10,
            "security_deposit": 0, "min_rental_days": 1, "max_rental_days": 10,
            "is_active": True,
        },
    )
    product.approval_status = Product.APPROVED
    db.session.commit()

    resp = client.get("/products/")
    assert b"Test Camera Kit" in resp.data
    assert b"Hidden Gadget" not in resp.data
    assert other.approval_status == Product.PENDING


def test_listing_search_filters(client, product):
    product.approval_status = Product.APPROVED
    db.session.commit()
    assert b"Test Camera Kit" in client.get("/products/?q=test").data
    assert b"Test Camera Kit" not in client.get("/products/?q=zzzz").data


# ---------------------------------------------------------------------------
# Seller CRUD + authorization
# ---------------------------------------------------------------------------
def test_seller_product_list_requires_seller(client, seller, customer):
    # anonymous -> redirect to login
    assert client.get("/seller/products").status_code == 302
    # customer -> 403
    login(client, "b1@example.com", "supersecret1")
    assert client.get("/seller/products").status_code == 403


def test_seller_can_create_product(client, seller, category):
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(
        "/seller/products/new",
        data={
            "title": "My Tripod", "category_id": category.id,
            "description": "A sturdy tripod for video and long exposure work.",
            "location": "Berlin", "daily_price": "15",
            "security_deposit": "40", "min_rental_days": "1",
            "max_rental_days": "20", "is_active": "y",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    p = Product.query.filter_by(title="My Tripod").first()
    assert p is not None
    assert p.slug == "my-tripod"
    assert p.approval_status == Product.PENDING      # moderation required
    assert p.seller_id == seller.id


def test_customer_cannot_create_product(client, customer, category):
    login(client, "b1@example.com", "supersecret1")
    resp = client.post(
        "/seller/products/new",
        data={
            "title": "Hacked", "category_id": category.id,
            "description": "Customers must never be able to post listings.",
            "location": "Nowhere", "daily_price": "1",
            "min_rental_days": "1", "max_rental_days": "5",
        },
    )
    assert resp.status_code == 403
    assert Product.query.filter_by(title="Hacked").first() is None


def test_owner_can_edit_but_stranger_cannot(client, product, other_seller):
    # stranger (another seller) -> 403 even with the correct URL
    login(client, "s2@example.com", "supersecret1")
    assert client.get(f"/seller/products/{product.id}/edit").status_code == 403

    # the owner -> 200
    login(client, "s1@example.com", "supersecret1")
    assert client.get(f"/seller/products/{product.id}/edit").status_code == 200


def test_owner_can_delete(client, product):
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(f"/seller/products/{product.id}/delete")
    assert resp.status_code == 302
    assert db.session.get(Product, product.id) is None


def test_stranger_cannot_delete(client, product):
    login(client, "s2@example.com", "supersecret1")
    client.post(f"/seller/products/{product.id}/delete")
    assert db.session.get(Product, product.id) is not None


def test_invalid_price_rejected(client, seller, category):
    login(client, "s1@example.com", "supersecret1")
    client.post(
        "/seller/products/new",
        data={
            "title": "Bad Price", "category_id": category.id,
            "description": "Price below zero must be rejected by the server.",
            "location": "Berlin", "daily_price": "-5",
            "min_rental_days": "1", "max_rental_days": "10",
        },
    )
    assert Product.query.filter_by(title="Bad Price").first() is None


def test_weekly_rate_must_beat_seven_dailies(client, seller, category):
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(
        "/seller/products/new",
        data={
            "title": "Bad Weekly", "category_id": category.id,
            "description": "Weekly price above 7 daily rates is pointless.",
            "location": "Berlin", "daily_price": "10",
            "weekly_price": "70",                # 70 >= 7 * 10 → invalid
            "min_rental_days": "1", "max_rental_days": "10",
        },
    )
    assert b"cheaper than 7 days" in resp.data
    assert Product.query.filter_by(title="Bad Weekly").first() is None


# ---------------------------------------------------------------------------
# Image upload security
# ---------------------------------------------------------------------------
def test_valid_image_upload(client, product):
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(
        f"/seller/products/{product.id}/images",
        data={"images": (_png_file(),)},
    )
    assert resp.status_code == 302
    assert len(product.images) == 1
    assert product.images[0].is_primary is True      # first image = cover


def test_fake_image_rejected(client, product):
    """A text file renamed to .jpg must be rejected by Pillow."""
    login(client, "s1@example.com", "supersecret1")
    fake = FileStorage(stream=io.BytesIO(b"this is definitely not an image"),
                       filename="evil.jpg")
    client.post(
        f"/seller/products/{product.id}/images",
        data={"images": (fake,)},
    )
    assert len(product.images) == 0


def test_disallowed_extension_rejected(client, product):
    login(client, "s1@example.com", "supersecret1")
    bad = FileStorage(stream=io.BytesIO(b"<?php echo 1; ?>"), filename="shell.php")
    client.post(
        f"/seller/products/{product.id}/images",
        data={"images": (bad,)},
    )
    assert len(product.images) == 0


def test_stranger_cannot_upload_images(client, product, other_seller):
    login(client, "s2@example.com", "supersecret1")
    resp = client.post(
        f"/seller/products/{product.id}/images",
        data={"images": (_png_file(),)},
    )
    assert resp.status_code == 403
    assert len(product.images) == 0


# ---------------------------------------------------------------------------
# Price calculation (previews the Phase 5 pricing service)
# ---------------------------------------------------------------------------
def test_create_product_stores_exact_prices(client, product):
    assert float(product.daily_price) == 40.0
    assert float(product.weekly_price) == 240.0
    assert float(product.security_deposit) == 100.0
    assert product.weekly_price < product.daily_price * 7   # weekly beats 7 dailies
