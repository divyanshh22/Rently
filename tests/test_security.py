"""Security controls: headers, CSRF, cookies, secrets, rate limiting,
and secret-handling in logs."""
import logging
import os
import subprocess

import pytest

from tests.conftest import login


# --------------------------------------------------------------------------
# Security headers
# --------------------------------------------------------------------------
def test_security_headers_are_set(client):
    """Clickjacking / MIME-sniffing / referrer-leak protections."""
    resp = client.get("/")
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN", "clickjacking"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("Referrer-Policy"), "reset token could leak"
    assert resp.status_code == 200


def test_security_headers_on_error_pages(client):
    resp = client.get("/definitely-not-a-page")
    assert resp.status_code == 404
    assert resp.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"


# --------------------------------------------------------------------------
# CSRF
# --------------------------------------------------------------------------
def test_csrf_is_enforced_when_enabled(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    resp = client.post(
        "/auth/login",
        data={"identifier": "renter1@rently.test", "password": "demo12345"},
    )
    assert resp.status_code == 400  # missing csrf_token


def test_csrf_token_present_in_forms(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    resp = client.get("/auth/login")
    assert b"csrf_token" in resp.data


# --------------------------------------------------------------------------
# Production configuration
# --------------------------------------------------------------------------
def test_production_refuses_to_boot_without_secret_key(monkeypatch, tmp_path):
    from flask import Flask

    from config import ProductionConfig

    monkeypatch.delenv("SECRET_KEY", raising=False)
    application = Flask("secret-check")
    application.config["UPLOAD_FOLDER"] = str(tmp_path)  # init_app needs it
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        ProductionConfig.init_app(application)


def test_production_cookie_flags():
    from config import ProductionConfig

    assert ProductionConfig.SESSION_COOKIE_SECURE is True
    assert ProductionConfig.DEBUG is False
    # remember-me cookie must be as hardened as the session cookie
    assert getattr(ProductionConfig, "REMEMBER_COOKIE_SECURE", False) is True
    assert ProductionConfig.SESSION_COOKIE_SAMESITE == "Lax"


def test_production_generates_https_external_urls():
    """Behind Render's TLS proxy, reset links must be https:// not http://."""
    from config import ProductionConfig

    assert getattr(ProductionConfig, "PREFERRED_URL_SCHEME", None) == "https"


def test_shared_config_hardens_cookies():
    from config import Config

    assert Config.SESSION_COOKIE_HTTPONLY is True
    assert Config.SESSION_COOKIE_SAMESITE == "Lax"
    assert Config.MAX_CONTENT_LENGTH == 8 * 1024 * 1024


def test_session_protection_is_strong():
    from app.extensions import login_manager

    assert login_manager.session_protection == "strong"


# --------------------------------------------------------------------------
# Secrets
# --------------------------------------------------------------------------
def test_env_file_is_not_tracked_by_git():
    """`.env` (real DB password + SECRET_KEY) must never be committed."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "--error-unmatch", ".env"],
            cwd=os.path.dirname(os.path.dirname(__file__)),
            capture_output=True, text=True, timeout=30,
        )
    except (FileNotFoundError, OSError):
        pytest.skip("git not available")
    if out.returncode == 0 and out.stdout.strip():
        raise AssertionError(".env is tracked by git — rotate the secrets!")


def test_password_hash_is_not_plaintext(app, users):
    from app.models import User

    user = User.query.filter_by(username="renter1").first()
    assert "demo12345" not in user.password_hash
    assert user.password_hash.startswith(("scrypt:", "pbkdf2:"))


def test_reset_token_never_reaches_logs(app, client, caplog, capsys):
    """BUG-05: the raw reset token is a credential — it must not be
    printed to stdout or written to the logs in a non-debug run."""
    caplog.set_level(logging.INFO)
    resp = client.post(
        "/auth/forgot-password",
        data={"email": "renter1@rently.test"},
        follow_redirects=False,
    )
    assert resp.status_code == 302

    from app.models import PasswordResetToken

    assert PasswordResetToken.query.count() == 1  # the link WAS generated

    stdout = capsys.readouterr().out
    assert "reset-password/" not in stdout, "raw token printed to stdout"
    assert "reset-password/" not in caplog.text, "raw token written to logs"


# --------------------------------------------------------------------------
# Brute-force protection
# --------------------------------------------------------------------------
def test_login_rate_limit_blocks_after_repeated_failures(app, client):
    app.config["LOGIN_RATE_LIMIT"] = (3, 600)  # 3 failures / 10 min

    for _ in range(3):
        resp = login(client, "renter1@rently.test", "wrong-password")
        assert resp.status_code == 200  # still shown the form

    blocked = login(client, "renter1@rently.test", "wrong-password")
    assert blocked.status_code == 429

    # even the CORRECT password is refused while the lock is active
    still_blocked = login(client, "renter1@rently.test", "demo12345")
    assert still_blocked.status_code == 429


def test_rate_limit_is_per_account_not_global(app, client):
    app.config["LOGIN_RATE_LIMIT"] = (3, 600)

    for _ in range(4):
        login(client, "renter1@rently.test", "wrong-password")

    assert login(client, "seller1@rently.test", "demo12345").status_code == 302


def test_rate_limit_allows_successful_login(app, client):
    app.config["LOGIN_RATE_LIMIT"] = (3, 600)
    assert login(client, "renter1@rently.test", "demo12345").status_code == 302


# --------------------------------------------------------------------------
# Seed hardening
# --------------------------------------------------------------------------
def test_reset_link_uses_configured_base_url(app, client):
    """Host-header poisoning (M-1): the emailed reset link must come from
    BASE_URL, never from the attacker-controlled Host header."""
    import contextlib
    import io
    import re

    app.config["BASE_URL"] = "https://rently.example"
    app.config["DEBUG"] = True  # console mailer prints the link in dev
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        resp = client.post(
            "/auth/forgot-password",
            data={"email": "renter1@rently.test"},
            headers={"Host": "evil.example"},
            follow_redirects=False,
        )
    assert resp.status_code == 302
    out = buf.getvalue()
    match = re.search(r"(https://[^\s\"']+/auth/reset-password/[A-Za-z0-9_\-]+)",
                      out)
    assert match, f"no reset link printed: {out!r}"
    assert match.group(1).startswith("https://rently.example/"), match.group(1)
    assert "evil.example" not in out


def test_seed_can_skip_demo_users(app, monkeypatch):
    """SEED_DEMO_USERS=0 must not create accounts with known passwords."""
    from app.extensions import db
    from app.models import Product, Role, User

    db.drop_all()
    db.create_all()
    monkeypatch.setenv("SEED_DEMO_USERS", "0")

    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0, result.output
    assert "no demo users/products created" in result.output
    assert User.query.count() == 0
    assert Product.query.count() == 0
    assert Role.query.count() == 3  # roles are still bootstrapped
