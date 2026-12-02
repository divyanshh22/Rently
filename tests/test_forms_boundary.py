"""Input validation, boundaries, uploads and payload-size limits."""
import io

from tests.conftest import login


def _product_payload(**overrides):
    data = {
        "title": "Aurora Tripod Kit",
        "category_id": "1",
        "description": "A sturdy aluminium tripod for travel and studio work.",
        "location": "Bhopal",
        "daily_price": "100",
        "weekly_price": "",
        "monthly_price": "",
        "security_deposit": "500",
        "min_rental_days": "1",
        "max_rental_days": "30",
        "is_active": "y",
    }
    data.update(overrides)
    return data


def _create_product(client, **overrides):
    return client.post(
        "/seller/products/new",
        data=_product_payload(**overrides),
        follow_redirects=False,
    )


# --------------------------------------------------------------------------
# Product form
# --------------------------------------------------------------------------
def test_seller_can_create_product(seller_client, app):
    from app.models import Product

    resp = _create_product(seller_client)
    assert resp.status_code == 302
    product = Product.query.filter_by(title="Aurora Tripod Kit").first()
    assert product is not None
    assert product.approval_status == Product.PENDING  # moderation first


def test_title_too_short_rejected(seller_client):
    resp = _create_product(seller_client, title="ab")
    assert resp.status_code == 200  # form re-rendered with errors
    from app.models import Product

    assert Product.query.filter_by(title="ab").first() is None


def test_title_too_long_rejected(seller_client):
    resp = _create_product(seller_client, title="x" * 151)
    assert resp.status_code == 200
    from app.models import Product

    assert Product.query.filter_by(title="x" * 151).first() is None


def test_description_too_short_rejected(seller_client):
    resp = _create_product(seller_client, description="too short")
    assert resp.status_code == 200
    from app.models import Product

    assert Product.query.count() == 16  # only seed products


def test_zero_price_rejected(seller_client):
    resp = _create_product(seller_client, daily_price="0")
    assert resp.status_code == 200
    from app.models import Product

    assert Product.query.filter_by(title="Aurora Tripod Kit").first() is None


def test_negative_price_rejected(seller_client):
    resp = _create_product(seller_client, daily_price="-5")
    assert resp.status_code == 200


def test_invalid_price_string_rejected(seller_client):
    resp = _create_product(seller_client, daily_price="abc")
    assert resp.status_code == 200


def test_weekly_rate_must_be_cheaper(seller_client):
    resp = _create_product(seller_client, weekly_price="700")  # 7 * 100
    assert resp.status_code == 200


def test_max_days_must_exceed_min_days(seller_client):
    resp = _create_product(seller_client, min_rental_days="10",
                           max_rental_days="5")
    assert resp.status_code == 200


def test_invalid_category_rejected(seller_client):
    resp = _create_product(seller_client, category_id="99999")
    assert resp.status_code == 200
    from app.models import Product

    assert Product.query.filter_by(title="Aurora Tripod Kit").first() is None


def test_overlong_location_rejected(seller_client):
    resp = _create_product(seller_client, location="x" * 101)
    assert resp.status_code == 200


def test_edit_resets_product_to_pending(app, seller_client, products):
    from app.extensions import db

    resp = seller_client.post(
        f"/seller/products/{products['macbook-pro-14'].id}/edit",
        data=_product_payload(title="MacBook Pro 14-inch (M3)",
                              category_id=str(products["macbook-pro-14"].category_id),
                              description=products["macbook-pro-14"].description,
                              location="Mumbai", daily_price="45"),
        follow_redirects=False,
    )
    assert resp.status_code == 302
    db.session.refresh(products["macbook-pro-14"])
    assert products["macbook-pro-14"].approval_status == "PENDING"


def test_delete_blocked_by_active_booking(seller_client, users, products):
    from datetime import date, timedelta

    from tests.conftest import make_booking

    make_booking(users["renter1"], products["macbook-pro-14"],
                 date.today() + timedelta(days=30),
                 date.today() + timedelta(days=32))
    resp = seller_client.post(
        f"/seller/products/{products['macbook-pro-14'].id}/delete",
        follow_redirects=True,
    )
    assert b"active bookings" in resp.data
    from app.models import Product

    assert Product.query.filter_by(id=products["macbook-pro-14"].id).first() is not None


# --------------------------------------------------------------------------
# Reviews
# --------------------------------------------------------------------------
def _completed_booking(app, users, products):
    from datetime import date, timedelta

    from tests.conftest import approve, make_booking, pay
    from app.services import booking_service

    b = make_booking(users["renter1"], products["macbook-pro-14"],
                     date.today() + timedelta(days=60),
                     date.today() + timedelta(days=62))
    approve(b, users["seller1"])
    pay(b, users["renter1"])
    booking_service.transition(b, "activate", users["seller1"])
    booking_service.transition(b, "complete", users["seller1"])
    return b


def test_review_rating_out_of_range_rejected(app, users, products,
                                             renter_client):
    from app.models import Review

    booking = _completed_booking(app, users, products)
    resp = renter_client.post(
        "/products/macbook-pro-14/reviews",
        data={"booking_id": str(booking.id), "rating": "9",
              "comment": "too high"},
        follow_redirects=True,
    )
    assert Review.query.filter_by(booking_id=booking.id).first() is None


def test_review_for_missing_rating_rejected(app, users, products,
                                            renter_client):
    from app.models import Review

    booking = _completed_booking(app, users, products)
    resp = renter_client.post(
        "/products/macbook-pro-14/reviews",
        data={"booking_id": str(booking.id), "rating": "",
              "comment": "no rating"},
        follow_redirects=True,
    )
    assert Review.query.filter_by(booking_id=booking.id).first() is None


def test_review_comment_length_limit(app, users, products, renter_client):
    from app.models import Review

    booking = _completed_booking(app, users, products)
    renter_client.post(
        "/products/macbook-pro-14/reviews",
        data={"booking_id": str(booking.id), "rating": "5",
              "comment": "x" * 2001},
        follow_redirects=True,
    )
    assert Review.query.filter_by(booking_id=booking.id).first() is None


def test_review_on_incomplete_booking_rejected(app, users, products,
                                               renter_client):
    from datetime import date, timedelta

    from app.models import Review
    from tests.conftest import make_booking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           date.today() + timedelta(days=30),
                           date.today() + timedelta(days=32))
    resp = renter_client.post(
        "/products/macbook-pro-14/reviews",
        data={"booking_id": str(booking.id), "rating": "5",
              "comment": "too early"},
        follow_redirects=True,
    )
    assert Review.query.filter_by(booking_id=booking.id).first() is None


def test_non_numeric_booking_id_returns_404(app, users, products,
                                            renter_client):
    """Hidden field must not raise ValueError -> 500 (BUG-04)."""
    resp = renter_client.post(
        "/products/macbook-pro-14/reviews",
        data={"booking_id": "abc", "rating": "5", "comment": "x"},
        follow_redirects=False,
    )
    assert resp.status_code == 404


def test_review_for_someone_elses_booking_rejected(app, users, products):
    from app.models import Review
    from app.services.review_service import ReviewError, create_review

    booking = _completed_booking(app, users, products)
    try:
        create_review(users["renter2"], booking, 5, "not mine")
    except ReviewError as exc:
        assert "renter" in str(exc)
    else:
        raise AssertionError("foreign review accepted")
    assert Review.query.filter_by(booking_id=booking.id).first() is None


def test_duplicate_review_rejected(app, users, products):
    from app.services.review_service import ReviewError, create_review

    booking = _completed_booking(app, users, products)
    create_review(users["renter1"], booking, 5, "first")
    try:
        create_review(users["renter1"], booking, 4, "second")
    except ReviewError as exc:
        assert "already" in str(exc)
    else:
        raise AssertionError("duplicate review accepted")


# --------------------------------------------------------------------------
# Image uploads
# --------------------------------------------------------------------------
def _png_bytes(color=(255, 0, 0)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue()


def _upload(client, product, files):
    return client.post(
        f"/seller/products/{product.id}/images",
        data={"images": files},
        follow_redirects=True,
    )


def test_upload_valid_image(app, seller_client, products):
    from app.models import ProductImage

    product = products["macbook-pro-14"]
    resp = _upload(seller_client, product,
                   [(io.BytesIO(_png_bytes()), "photo.png")])
    assert resp.status_code == 200
    assert ProductImage.query.filter_by(product_id=product.id).count() >= 1


def test_upload_rejects_wrong_extension(app, seller_client, products):
    from app.models import ProductImage

    product = products["macbook-pro-14"]
    before = ProductImage.query.filter_by(product_id=product.id).count()
    _upload(seller_client, product,
            [(io.BytesIO(b"#!/bin/sh\nrm -rf /"), "shell.sh")])
    assert (ProductImage.query
            .filter_by(product_id=product.id).count()) == before


def test_upload_rejects_fake_image_file(app, seller_client, products):
    """A .jpg that is actually text must be rejected by the Pillow check."""
    from app.models import ProductImage

    product = products["macbook-pro-14"]
    before = ProductImage.query.filter_by(product_id=product.id).count()
    _upload(seller_client, product,
            [(io.BytesIO(b"not an image at all"), "fake.jpg")])
    assert (ProductImage.query
            .filter_by(product_id=product.id).count()) == before


def test_upload_rejects_executable_disguised_as_png(app, seller_client,
                                                     products):
    from app.models import ProductImage

    product = products["macbook-pro-14"]
    before = ProductImage.query.filter_by(product_id=product.id).count()
    _upload(seller_client, product,
            [(io.BytesIO(b"MZ\x90\x00 fake exe"), "evil.png")])
    assert (ProductImage.query
            .filter_by(product_id=product.id).count()) == before


def test_upload_limit_of_eight_images(app, seller_client, products):
    """The form promises max 8 images — the server must enforce it."""
    from app.models import ProductImage

    product = products["macbook-pro-14"]
    files = [(io.BytesIO(_png_bytes((i, 10, 10))), f"img{i}.png")
             for i in range(12)]
    _upload(seller_client, product, files)
    count = ProductImage.query.filter_by(product_id=product.id).count()
    assert count <= 8, f"{count} images stored, limit is 8"


def test_upload_requires_seller_role(renter_client, products):
    resp = renter_client.post(
        f"/seller/products/{products['macbook-pro-14'].id}/images",
        data={"images": [(io.BytesIO(_png_bytes()), "photo.png")]},
    )
    assert resp.status_code == 403


# --------------------------------------------------------------------------
# Request size
# --------------------------------------------------------------------------
def test_oversized_request_is_rejected(client):
    resp = client.post(
        "/auth/register",
        data={"full_name": "x" * (9 * 1024 * 1024)},
        follow_redirects=False,
    )
    assert resp.status_code == 413
