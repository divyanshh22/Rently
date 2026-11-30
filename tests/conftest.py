"""Shared pytest fixtures: isolated app + database per test."""
import pytest

from app import create_app
from app.extensions import db as _db


@pytest.fixture()
def app():
    """Fresh application with an empty in-memory database."""
    app = create_app("testing")
    with app.app_context():
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def db(app):
    return _db


# ---------------------------------------------------------------------------
# Convenience helpers used across the test suite
# ---------------------------------------------------------------------------
def register(client, **overrides):
    """POST a valid registration and return the response.

    Always starts from a logged-out session: the register route
    redirects authenticated users, which would hide validation errors.
    """
    client.post("/auth/logout")
    data = {
        "full_name": "Test User",
        "username": "testuser",
        "email": "test@example.com",
        "password": "supersecret1",
        "confirm_password": "supersecret1",
        "role": "CUSTOMER",
    }
    data.update(overrides)
    return client.post("/auth/register", data=data, follow_redirects=False)


def login(client, identifier, password):
    """POST credentials from a clean (logged-out) session."""
    client.post("/auth/logout")
    return client.post(
        "/auth/login",
        data={"identifier": identifier, "password": password},
        follow_redirects=False,
    )
