"""Shared fixtures for the Rently test suite.

Runs against SQLite in-memory (TestingConfig) so tests never touch the
development MySQL data or the production database.

Layout of this suite:
    test_auth.py             registration / login / logout / password reset
    test_products.py         browsing, visibility, wishlist, media
    test_bookings.py         quote -> create -> lifecycle -> permissions
    test_payments.py         charging, verification, refunds, payouts
    test_rbac.py             role + ownership access-control matrix
    test_pricing_availability.py  pure pricing math + overlap rules
    test_forms_boundary.py   input validation / boundary / upload tests
    test_security.py         headers, CSRF, open redirect, rate limit, config
"""
import pytest
from flask import g, has_app_context
from flask.testing import FlaskClient

from app import create_app
from app.extensions import db as _db


class _FreshUserClient(FlaskClient):
    """Reset Flask-Login's cached user before every request.

    The ``app`` fixture keeps ONE application context open for the whole
    test, so ``flask.g`` — where Flask-Login caches ``_login_user`` — is
    shared by every request in that test. In production ``g`` dies with
    the request, so each request loads the user from its own session
    cookie. Without this reset, the first login poisons the cache and
    every later client silently acts as that first user.
    """

    def open(self, *args, **kwargs):
        if has_app_context():
            g.pop("_login_user", None)
        return super().open(*args, **kwargs)


def _seed_demo_data():
    """Populate roles, categories, demo users, products, reviews."""
    from app.commands import (
        _seed_categories,
        _seed_products,
        _seed_reviews,
        _seed_users,
    )
    from app.services.auth_service import ensure_roles

    ensure_roles()
    cats = _seed_categories()
    users = _seed_users()
    products = _seed_products(cats, users)
    _seed_reviews(products, users)
    return cats, users, products


@pytest.fixture()
def app(tmp_path):
    application = create_app("testing")
    application.config.update(
        UPLOAD_FOLDER=str(tmp_path / "uploads"),
        WTF_CSRF_ENABLED=False,
        PROPAGATE_EXCEPTIONS=False,   # assertions see real HTTP codes
        LOGIN_RATE_LIMIT=None,       # opt-in per test (see test_security)
    )
    application.test_client_class = _FreshUserClient
    # Config.init_app created subfolders under the DEFAULT upload folder
    # before the override above — recreate them for the temp folder.
    for _sub in ("products", "avatars", "documents"):
        (tmp_path / "uploads" / _sub).mkdir(parents=True, exist_ok=True)
    with application.app_context():
        _db.create_all()
        _seed_demo_data()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture(autouse=True)
def _clean_rate_limiter(app):
    """Login brute-force state must not leak between tests."""
    from app.auth import routes as auth_routes

    clear = getattr(auth_routes, "clear_login_attempts", None)
    if clear:
        clear()
    yield
    if clear:
        clear()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def users(app):
    from app.models import User

    return {u.username: u for u in User.query.all()}


@pytest.fixture()
def products(app):
    from app.models import Product

    return {p.slug: p for p in Product.query.all()}


def login(client, identifier: str, password: str = "demo12345"):
    """POST the login form (CSRF is off in the test config).

    Logs out first: /auth/login deliberately refuses to switch users
    while already authenticated (same as production), so a client that
    must change identity has to log out before logging back in.
    """
    client.post("/auth/logout", follow_redirects=False)  # 302 when anonymous
    return client.post(
        "/auth/login",
        data={"identifier": identifier, "password": password},
        follow_redirects=False,
    )


@pytest.fixture()
def renter_client(app, client, users):
    assert login(client, "renter1@rently.test").status_code == 302
    return client


@pytest.fixture()
def seller_client(app, client, users):
    assert login(client, "seller1@rently.test").status_code == 302
    return client


@pytest.fixture()
def admin_client(app, client, users):
    assert login(client, "admin@rently.test", "admin12345").status_code == 302
    return client


# --------------------------------------------------------------------------
# Domain helpers (service layer — used for arrange steps, not for assertions)
# --------------------------------------------------------------------------
def make_booking(renter, product, start, end):
    from app.services import booking_service

    return booking_service.create_booking(renter, product, start, end)


def approve(booking, seller):
    from app.services import booking_service

    return booking_service.transition(booking, "approve", seller)


def pay(booking, renter, card="4242424242424242"):
    from app.services import payment_service

    return payment_service.charge_booking(booking, renter, card)


@pytest.fixture()
def approved_paid_booking(app, users, products):
    """An APPROVED booking that has been paid in full (rental + deposit)."""
    from datetime import date, timedelta

    booking = make_booking(
        users["renter1"],
        products["macbook-pro-14"],
        date.today() + timedelta(days=30),
        date.today() + timedelta(days=33),
    )
    approve(booking, users["seller1"])
    pay(booking, users["renter1"])
    return booking
