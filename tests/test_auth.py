"""Authentication: registration, login, logout, password reset, open redirect."""
import re
from datetime import timedelta

from tests.conftest import login


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------
def test_register_page_renders(client):
    assert client.get("/auth/register").status_code == 200


def test_register_creates_customer(client, app):
    from app.models import Role, User

    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Test Person",
            "username": "testperson",
            "email": "test@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 302
    user = User.query.filter_by(username="testperson").first()
    assert user is not None
    assert user.role_name == Role.CUSTOMER
    assert user.password_hash != "supersecret1"


def test_register_seller_role_allowed(client):
    from app.models import Role

    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Seller Person",
            "username": "sellerperson",
            "email": "sellerp@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "SELLER",
        },
    )
    assert resp.status_code == 302
    from app.models import User

    assert User.query.filter_by(username="sellerperson").first().role_name == Role.SELLER


def test_register_rejects_admin_role_escalation(client):
    """A self-registered user must never become ADMIN (choice validation)."""
    from app.models import User

    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Evil Person",
            "username": "evilperson",
            "email": "evil@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "ADMIN",
        },
    )
    assert resp.status_code == 200  # form re-rendered with errors
    assert User.query.filter_by(username="evilperson").first() is None


def test_register_rejects_duplicate_username(client, users):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Dup Person",
            "username": "renter1",
            "email": "dup@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(email="dup@example.com").first() is None


def test_register_rejects_duplicate_email_case_insensitive(client):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Dup Mail",
            "username": "dupmail",
            "email": "RentEr1@RENTLY.test",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(username="dupmail").first() is None


def test_register_rejects_short_password(client):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Short Pw",
            "username": "shortpw",
            "email": "short@example.com",
            "password": "short",
            "confirm_password": "short",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(username="shortpw").first() is None


def test_register_rejects_bad_username_characters(client):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Bad Name",
            "username": "bad user!",
            "email": "bad@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(email="bad@example.com").first() is None


def test_register_rejects_mismatched_passwords(client):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "Mismatch",
            "username": "mismatch",
            "email": "mis@example.com",
            "password": "supersecret1",
            "confirm_password": "supersecret2",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(username="mismatch").first() is None


def test_register_rejects_invalid_email(client):
    resp = client.post(
        "/auth/register",
        data={
            "full_name": "No Mail",
            "username": "nomail",
            "email": "not-an-email",
            "password": "supersecret1",
            "confirm_password": "supersecret1",
            "role": "CUSTOMER",
        },
    )
    assert resp.status_code == 200
    from app.models import User

    assert User.query.filter_by(username="nomail").first() is None


def test_authenticated_user_cannot_open_register(client, app):
    login(client, "renter1@rently.test")
    resp = client.get("/auth/register", follow_redirects=False)
    assert resp.status_code == 302


# --------------------------------------------------------------------------
# Login
# --------------------------------------------------------------------------
def test_login_page_renders(client):
    assert client.get("/auth/login").status_code == 200


def test_login_with_email(client):
    assert login(client, "renter1@rently.test", "demo12345").status_code == 302


def test_login_with_username(client):
    assert login(client, "renter1", "demo12345").status_code == 302


def test_login_username_is_case_insensitive(client):
    assert login(client, "Renter1", "demo12345").status_code == 302


def test_login_wrong_password_is_rejected(client):
    resp = login(client, "renter1@rently.test", "wrongpassword")
    assert resp.status_code == 200  # stays on the form
    assert b"Invalid credentials" in resp.data


def test_login_unknown_user_message_is_generic(client, app):
    """No user enumeration: unknown e-mail and wrong password look alike."""
    unknown = login(client, "nobody@rently.test", "wrongpassword")
    wrong = login(client, "renter1@rently.test", "wrongpassword")

    assert unknown.status_code == wrong.status_code == 200
    # identical generic sentence for "no such user" and "wrong password"
    message = b"Invalid credentials. Please check your e-mail/username and password."
    assert message in unknown.data
    assert message in wrong.data


def test_login_deactivated_account(client, users, app):
    from app.extensions import db

    users["renter2"].is_active = False
    db.session.commit()

    resp = login(client, "renter2@rently.test", "demo12345")
    assert resp.status_code == 200
    assert b"deactivated" in resp.data.lower()


def test_deactivated_user_is_logged_out(client, users, app, renter_client):
    """user_loader must drop sessions of disabled accounts."""
    from app.extensions import db

    users["renter1"].is_active = False
    db.session.commit()

    resp = renter_client.get("/dashboard/", follow_redirects=False)
    assert resp.status_code in (302, 401)
    assert "/auth/login" in resp.headers.get("Location", "")


# --------------------------------------------------------------------------
# Logout
# --------------------------------------------------------------------------
def test_logout_requires_login(client):
    assert client.post("/auth/logout").status_code in (302, 401)


def test_logout_get_is_not_allowed(renter_client):
    assert renter_client.get("/auth/logout").status_code == 405


def test_logout_invalidates_session(renter_client, app):
    resp = renter_client.post("/auth/logout", follow_redirects=False)
    assert resp.status_code == 302
    resp2 = renter_client.get("/dashboard/", follow_redirects=False)
    assert resp2.status_code == 302
    assert "/auth/login" in resp2.headers.get("Location", "")


# --------------------------------------------------------------------------
# Password reset flow
# --------------------------------------------------------------------------
def _extract_reset_token(client, email):
    """POST forgot-password, then read the token out of the printed mail.

    The mailer withholds credential-bearing bodies unless DEBUG is on
    (production logs must never see the raw token), so enable DEBUG for
    exactly this request and restore it afterwards.
    """
    import contextlib
    import io

    app = client.application
    buf = io.StringIO()
    debug_was_on = app.config.get("DEBUG", False)
    app.config["DEBUG"] = True
    try:
        with contextlib.redirect_stdout(buf):
            resp = client.post(
                "/auth/forgot-password",
                data={"email": email},
                follow_redirects=False,
            )
    finally:
        app.config["DEBUG"] = debug_was_on
    assert resp.status_code == 302
    match = re.search(r"reset-password/([A-Za-z0-9_\-]+)", buf.getvalue())
    assert match, "reset link was not printed"
    return match.group(1)


def test_forgot_password_page_renders(client):
    assert client.get("/auth/forgot-password").status_code == 200


def test_forgot_password_unknown_email_is_indistinguishable(client, app):
    message = b"If that e-mail exists"
    # NOTE: the demo domain (.test) is a special-use TLD — the e-mail
    # validator must accept it or seeded accounts can never reset a
    # password (regression test for BUG-01).
    unknown = client.post(
        "/auth/forgot-password",
        data={"email": "nobody@example.com"},
        follow_redirects=True,
    )
    known = client.post(
        "/auth/forgot-password",
        data={"email": "renter1@rently.test"},
        follow_redirects=True,
    )
    assert message in unknown.data, "no confirmation flash for unknown e-mail"
    assert message in known.data, "no confirmation flash for a real e-mail"
    assert unknown.data == known.data


def test_reset_token_is_stored_hashed_not_raw(client, users, app):
    from app.models import PasswordResetToken

    token = _extract_reset_token(client, "renter1@rently.test")
    row = PasswordResetToken.query.first()
    assert row is not None
    assert token not in row.token_hash
    assert len(row.token_hash) == 64  # sha256 hex


def test_reset_password_with_valid_token(client, users, app):
    token = _extract_reset_token(client, "renter1@rently.test")
    resp = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
    )
    assert resp.status_code == 302
    # new password works, old one does not
    fresh = app.test_client()
    assert login(fresh, "renter1@rently.test", "brandnewpass1").status_code == 302
    assert login(fresh, "renter1@rently.test", "demo12345").status_code == 200


def test_reset_token_is_single_use(client, users, app):
    token = _extract_reset_token(client, "renter1@rently.test")
    client.post(
        f"/auth/reset-password/{token}",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
    )
    resp = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "anotherpass12", "confirm_password": "anotherpass12"},
    )
    assert resp.status_code == 200  # rejected, stays on form
    body = resp.data.lower()
    assert b"invalid" in body or b"expired" in body or b"used" in body


def test_reset_with_expired_token_fails(client, users, app):
    from app.extensions import db
    from app.models import PasswordResetToken

    token = _extract_reset_token(client, "renter1@rently.test")
    row = PasswordResetToken.query.first()
    from app.models.mixins import utcnow

    row.expires_at = utcnow() - timedelta(minutes=5)
    db.session.commit()

    resp = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
    )
    assert resp.status_code == 200
    assert login(app.test_client(), "renter1@rently.test", "demo12345").status_code == 302


def test_reset_with_garbage_token_shows_error(client):
    resp = client.post(
        "/auth/reset-password/not-a-real-token",
        data={"password": "brandnewpass1", "confirm_password": "brandnewpass1"},
    )
    assert resp.status_code == 200


def test_reset_requires_strong_enough_password(client, users):
    token = _extract_reset_token(client, "renter1@rently.test")
    resp = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "short", "confirm_password": "short"},
    )
    assert resp.status_code == 200


# --------------------------------------------------------------------------
# Post-login redirect (?next=) — open redirect protection
# --------------------------------------------------------------------------
def _login_with_next(client, next_value):
    resp = client.post(
        f"/auth/login?next={next_value}",
        data={"identifier": "renter1@rently.test", "password": "demo12345"},
        follow_redirects=False,
    )
    return resp.headers.get("Location", "")


def test_login_next_allows_local_path(client):
    location = _login_with_next(client, "/dashboard/")
    assert location == "/dashboard/"


def test_login_next_blocks_protocol_relative(client):
    location = _login_with_next(client, "//evil.example.com")
    assert "evil.example.com" not in location


def test_login_next_blocks_backslash_trick(client):
    """/\\evil.example.com must not become a protocol-relative redirect."""
    location = _login_with_next(client, "/%5Cevil.example.com")
    assert "evil.example.com" not in location


def test_login_next_blocks_absolute_external_url(client):
    location = _login_with_next(client, "https%3A%2F%2Fevil.example.com")
    assert "evil.example.com" not in location


def test_login_next_blocks_javascript_scheme(client):
    location = _login_with_next(client, "javascript%3Aalert(1)")
    assert not location.lower().startswith("javascript")


# --------------------------------------------------------------------------
# Change password
# --------------------------------------------------------------------------
def test_change_password_requires_correct_current_password(renter_client):
    resp = renter_client.post(
        "/auth/password",
        data={
            "current_password": "notthe password",
            "new_password": "brandnewpass1",
            "confirm_password": "brandnewpass1",
        },
    )
    assert resp.status_code == 200
    assert login(app_client_from(renter_client), "renter1@rently.test",
                 "demo12345").status_code == 302


def app_client_from(client):
    """A fresh client for the same app (used to re-check credentials)."""
    return client.application.test_client()


def test_change_password_with_correct_current_password(renter_client, users):
    resp = renter_client.post(
        "/auth/password",
        data={
            "current_password": "demo12345",
            "new_password": "brandnewpass1",
            "confirm_password": "brandnewpass1",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    fresh = renter_client.application.test_client()
    assert login(fresh, "renter1@rently.test", "brandnewpass1").status_code == 302


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------
def test_profile_requires_login(client):
    resp = client.get("/auth/profile", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_profile_update_persists(renter_client, users, app):
    resp = renter_client.post(
        "/auth/profile",
        data={"full_name": "Updated Name", "phone": "9999999999", "location": "Pune"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    from app.extensions import db

    db.session.refresh(users["renter1"])
    assert users["renter1"].full_name == "Updated Name"
    assert users["renter1"].location == "Pune"
