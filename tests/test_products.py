"""Public browsing: search/filters, visibility rules, wishlist, media."""
from datetime import date, timedelta

from tests.conftest import login


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def test_homepage_renders(client):
    assert client.get("/").status_code == 200


def test_product_list_renders(client):
    assert client.get("/products/").status_code == 200


def test_search_filters_by_title(client):
    resp = client.get("/products/?q=macbook")
    assert resp.status_code == 200
    assert b"MacBook Pro" in resp.data
    assert b"Sony A7 III" not in resp.data


def test_search_with_no_results(client):
    resp = client.get("/products/?q=zzz-no-such-product")
    assert resp.status_code == 200


def test_category_filter(client):
    resp = client.get("/products/?category=cameras-photography")
    assert resp.status_code == 200
    assert b"Canon EOS R6" in resp.data
    assert b"MacBook Pro" not in resp.data


def test_price_range_filter(client):
    resp = client.get("/products/?min_price=1100&max_price=1300")
    assert resp.status_code == 200
    assert b"MacBook Pro" in resp.data      # ₹1200/day
    assert b"iPhone 14 Pro" not in resp.data  # ₹400/day


def test_invalid_price_params_are_ignored(client):
    resp = client.get("/products/?min_price=abc&max_price=-5")
    assert resp.status_code == 200


def test_location_filter(client):
    resp = client.get("/products/?location=Mumbai")
    assert resp.status_code == 200
    assert b"MacBook Pro" in resp.data


def test_unknown_sort_falls_back_to_newest(client):
    assert client.get("/products/?sort=DROP+TABLE").status_code == 200


def test_sort_by_price_asc(client):
    resp = client.get("/products/?sort=price_asc")
    assert resp.status_code == 200


def test_pagination_beyond_last_page_is_empty(client):
    resp = client.get("/products/?page=999")
    assert resp.status_code == 200


def test_negative_page_does_not_crash(client):
    assert client.get("/products/?page=-1").status_code == 200


def test_search_input_is_escaped(client):
    """Reflected XSS: user input must never reach the page unescaped."""
    payload = "<script>alert(1)</script>"
    resp = client.get(f"/products/?q={payload}")
    assert resp.status_code == 200
    assert b"<script>alert(1)</script>" not in resp.data
    assert b"&lt;script&gt;" in resp.data


# --------------------------------------------------------------------------
# Visibility rules (moderation)
# --------------------------------------------------------------------------
def _set_status(app, product, status):
    from app.extensions import db

    product.approval_status = status
    db.session.commit()


def test_pending_product_detail_is_404(client, app, products):
    _set_status(app, products["macbook-pro-14"], "PENDING")
    assert client.get("/products/macbook-pro-14").status_code == 404


def test_rejected_product_detail_is_404(client, app, products):
    _set_status(app, products["macbook-pro-14"], "REJECTED")
    assert client.get("/products/macbook-pro-14").status_code == 404


def test_hidden_product_detail_is_404(client, app, products):
    from app.extensions import db

    products["macbook-pro-14"].is_active = False
    db.session.commit()
    assert client.get("/products/macbook-pro-14").status_code == 404


def test_pending_product_not_in_listing(client, app, products):
    _set_status(app, products["macbook-pro-14"], "PENDING")
    resp = client.get("/products/")
    assert b"MacBook Pro" not in resp.data


def test_unknown_slug_is_404(client):
    assert client.get("/products/no-such-product").status_code == 404


def test_approved_product_detail_200(client, products):
    assert client.get("/products/macbook-pro-14").status_code == 200


def test_detail_page_increments_view_count(client, app, products):
    from app.extensions import db

    before = products["macbook-pro-14"].views_count
    client.get("/products/macbook-pro-14")
    db.session.refresh(products["macbook-pro-14"])
    assert products["macbook-pro-14"].views_count == before + 1


# --------------------------------------------------------------------------
# Wishlist
# --------------------------------------------------------------------------
def test_wishlist_requires_login(client, products):
    resp = client.post(f"/products/{products['macbook-pro-14'].slug}/wishlist")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_wishlist_toggle_add_and_remove(renter_client, app, products, users):
    from app.models import Wishlist

    slug = "macbook-pro-14"
    resp = renter_client.post(f"/products/{slug}/wishlist", follow_redirects=False)
    assert resp.status_code == 302
    assert Wishlist.query.filter_by(
        user_id=users["renter1"].id, product_id=products[slug].id
    ).count() == 1

    renter_client.post(f"/products/{slug}/wishlist", follow_redirects=False)
    assert Wishlist.query.filter_by(
        user_id=users["renter1"].id, product_id=products[slug].id
    ).count() == 0


def test_wishlist_requires_approved_product(renter_client, app, products):
    _set_status(app, products["macbook-pro-14"], "PENDING")
    resp = renter_client.post("/products/macbook-pro-14/wishlist")
    assert resp.status_code == 404


def test_wishlist_page_requires_login(client):
    resp = client.get("/dashboard/wishlist", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_wishlist_page_lists_saved_product(renter_client, app, products, users):
    from app.models import Wishlist
    from app.extensions import db

    db.session.add(Wishlist(user_id=users["renter1"].id,
                            product_id=products["macbook-pro-14"].id))
    db.session.commit()
    resp = renter_client.get("/dashboard/wishlist")
    assert resp.status_code == 200
    assert b"MacBook Pro" in resp.data


# --------------------------------------------------------------------------
# Media serving (path traversal)
# --------------------------------------------------------------------------
def test_seed_image_is_served(client):
    assert client.get("/media/products/seed/macbook-pro-14.jpg").status_code == 200


def test_unknown_media_is_404(client):
    assert client.get("/media/products/does-not-exist.jpg").status_code == 404


def test_media_path_traversal_is_blocked(client):
    """../../.env must never escape the upload folder."""
    resp = client.get("/media/products/../../.env")
    assert resp.status_code in (400, 404)


def test_media_encoded_traversal_is_blocked(client):
    resp = client.get("/media/products/%2e%2e/%2e%2e/.env")
    assert resp.status_code in (400, 404)


def test_other_upload_folder_is_not_served(client, app):
    from pathlib import Path

    secret = Path(app.config["UPLOAD_FOLDER"]) / "avatars" / "secret.txt"
    secret.write_text("top secret")
    assert client.get("/media/products/../avatars/secret.txt").status_code in (400, 404)
    assert client.get("/media/products/%2e%2e/avatars/secret.txt").status_code in (400, 404)


# --------------------------------------------------------------------------
# Reviews on the product page
# --------------------------------------------------------------------------
def test_review_requires_login(client, products):
    resp = client.post(
        f"/products/{products['macbook-pro-14'].slug}/reviews",
        data={"booking_id": "1", "rating": "5", "comment": "nice"},
    )
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")
