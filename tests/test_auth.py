"""Authentication tests: registration, login, logout, hashing, sessions,
password reset and role-based authorization."""
import pytest
from werkzeug.exceptions import Forbidden

from tests.conftest import login, register


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
def test_register_page_loads(client):
    resp = client.get("/auth/register")
    assert resp.status_code == 200
    assert b"Create your account" in resp.data


def test_register_success_creates_user(client, db):
    from app.models import Role, User

    resp = register(client)
    assert resp.status_code == 302  # redirected after login

    user = User.query.filter_by(email="test@example.com").first()
    assert user is not None
    assert user.username == "testuser"
    assert user.role.name == Role.CUSTOMER
    assert user.is_active is True


def test_password_is_hashed_not_plaintext(client, db):
    from app.models import User

    register(client)
    user = User.query.filter_by(email="test@example.com").first()
    assert user.password_hash != "supersecret1"
    assert "supersecret1" not in user.password_hash
    # ...but the real password still works
    assert user.check_password("supersecret1") is True
    assert user.check_password("wrongpassword") is False


def test_register_duplicate_email_rejected(client, db):
    from app.models import User

    register(client)
    resp = register(client, username="othername")
    assert b"already exists" in resp.data
    assert User.query.filter_by(email="test@example.com").count() == 1


def test_register_duplicate_username_rejected(client, db):
    register(client)
    resp = register(client, email="other@example.com")
    assert b"already taken" in resp.data


def test_register_weak_password_rejected(client, db):
    from app.models import User

    resp = register(client, password="short", confirm_password="short")
    assert resp.status_code == 200  # form re-rendered with errors
    assert User.query.count() == 0


def test_register_password_mismatch_rejected(client, db):
    from app.models import User

    resp = register(client, confirm_password="differentpass1")
    assert b"do not match" in resp.data
    assert User.query.count() == 0


# ---------------------------------------------------------------------------
# Login / logout / sessions
# ---------------------------------------------------------------------------
def test_login_with_email(client):
    register(client)
    resp = login(client, "test@example.com", "supersecret1")
    assert resp.status_code == 302
    # ...and the session really works now
    assert client.get("/auth/profile").status_code == 200


def test_login_with_username(client):
    register(client)
    resp = login(client, "testuser", "supersecret1")
    assert resp.status_code == 302


def test_login_wrong_password_rejected(client):
    register(client)
    resp = login(client, "test@example.com", "wrongpassword")
    assert resp.status_code == 200  # stays on login page
    assert b"Invalid credentials" in resp.data


def test_login_unknown_user_rejected(client):
    resp = login(client, "nobody@example.com", "whatever123")
    assert b"Invalid credentials" in resp.data


def test_logout_clears_session(client):
    register(client)
    login(client, "test@example.com", "supersecret1")
    resp = client.post("/auth/logout", follow_redirects=False)
    assert resp.status_code == 302

    # After logout, protected pages redirect to login
    resp = client.get("/auth/profile", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_protected_page_requires_login(client):
    resp = client.get("/auth/profile", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_login_next_redirect_is_local_only(client):
    register(client)
    # External URL must NOT be honored (open-redirect protection)
    resp = client.post(
        "/auth/login?next=https://evil.example.com",
        data={"identifier": "test@example.com", "password": "supersecret1"},
    )
    assert "evil.example.com" not in resp.headers.get("Location", "")


def test_deactivated_account_cannot_login(client, db):
    from app.models import User

    register(client)
    user = User.query.filter_by(email="test@example.com").first()
    user.is_active = False
    db.session.commit()

    resp = login(client, "test@example.com", "supersecret1")
    assert b"deactivated" in resp.data


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------
def test_password_reset_flow(client, db):
    from app.models import User
    from app.services import auth_service

    register(client)
    with client.application.app_context():
        user = User.query.filter_by(email="test@example.com").first()
        token = auth_service.create_reset_token(user)

    ok, _msg = auth_service.reset_password(token, "brandnewpass1")
    assert ok is True

    resp = login(client, "test@example.com", "brandnewpass1")
    assert resp.status_code == 302


def test_reset_token_single_use(client, db):
    from app.models import User
    from app.services import auth_service

    register(client)
    with client.application.app_context():
        user = User.query.filter_by(email="test@example.com").first()
        token = auth_service.create_reset_token(user)

    auth_service.reset_password(token, "brandnewpass1")
    ok, msg = auth_service.reset_password(token, "anotherpass1")
    assert ok is False
    assert "already been used" in msg


def test_reset_token_garbage_rejected(client):
    from app.services import auth_service

    ok, msg = auth_service.reset_password("not-a-real-token", "whatever123")
    assert ok is False
    assert "invalid" in msg.lower()


# ---------------------------------------------------------------------------
# Role-based authorization
# ---------------------------------------------------------------------------
def test_roles_required_forbidden_for_wrong_role(app, client):
    from app.models import Role, User
    from app.utils.decorators import roles_required

    register(client)  # creates a CUSTOMER
    with app.app_context():
        user = User.query.filter_by(email="test@example.com").first()

        @roles_required(Role.ADMIN)
        def admin_only_view():
            return "secret data"

        with app.test_request_context():
            from flask_login import login_user

            login_user(user)
            with pytest.raises(Forbidden):   # 403, never the content
                admin_only_view()


def test_roles_required_redirects_anonymous(app, client):
    from app.models import Role
    from app.utils.decorators import roles_required

    @roles_required(Role.ADMIN)
    def admin_only_view():
        return "secret data"

    with app.test_request_context():
        resp = admin_only_view()
        assert resp.status_code == 302
        assert "/auth/login" in resp.headers["Location"]
