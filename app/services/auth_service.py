"""
Authentication business logic (kept out of route handlers).

Covers: role bootstrap, user creation, credential checks and the
password-reset token lifecycle (tokens are stored HASHED and expire).
"""
import hashlib
import secrets
from datetime import timedelta

from app.extensions import db
from app.models import PasswordResetToken, Role, User
from app.models.mixins import utcnow

RESET_TOKEN_TTL_MINUTES = 30


# --------------------------------------------------------------------------
# Roles
# --------------------------------------------------------------------------
def ensure_roles() -> dict[str, Role]:
    """Create the three roles if they don't exist yet (idempotent)."""
    roles = {}
    for name, desc in (
        (Role.ADMIN, "Platform administrator"),
        (Role.SELLER, "Lists and rents out products"),
        (Role.CUSTOMER, "Books and rents products"),
    ):
        role = Role.query.filter_by(name=name).first()
        if role is None:
            role = Role(name=name, description=desc)
            db.session.add(role)
        roles[name] = role
    db.session.commit()
    return roles


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------
def create_user(
    *,
    username: str,
    email: str,
    password: str,
    full_name: str,
    role_name: str,
    phone: str | None = None,
    location: str | None = None,
) -> User:
    """Create a new user. Raises ValueError with a friendly message
    when the username/e-mail is already taken (defense in depth — the
    database UNIQUE constraints are the final guard)."""
    if role_name not in (Role.SELLER, Role.CUSTOMER):
        # ADMIN accounts are created by an admin only, never self-registered
        raise ValueError("Invalid account type.")

    ensure_roles()

    if User.query.filter_by(username=username).first():
        raise ValueError("That username is already taken.")
    if User.query.filter_by(email=email.lower()).first():
        raise ValueError("An account with that e-mail already exists.")

    user = User(
        username=username,
        email=email.lower(),
        full_name=full_name,
        phone=phone,
        location=location,
        role_id=Role.query.filter_by(name=role_name).first().id,
        is_active=True,
        # E-mail activation is enabled in a later phase; accounts are
        # usable immediately so local development stays simple.
        is_verified=True,
    )
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


# --------------------------------------------------------------------------
# Login
# --------------------------------------------------------------------------
def authenticate(identifier: str, password: str) -> tuple[User | None, str | None]:
    """Check credentials.

    Accepts either an e-mail or a username.
    Returns (user, None) on success or (None, reason) on failure.
    The reason is intentionally vague for bad credentials (no user
    enumeration) but specific for deactivated accounts.
    """
    identifier = identifier.strip().lower()
    user = User.query.filter(
        db.or_(User.email == identifier, db.func.lower(User.username) == identifier)
    ).first()

    if user is None or not user.check_password(password):
        return None, "Invalid credentials. Please check your e-mail/username and password."

    if not user.is_active:
        return None, "This account has been deactivated. Contact support."

    return user, None


# --------------------------------------------------------------------------
# Password reset
# --------------------------------------------------------------------------
def _hash_token(raw_token: str) -> str:
    """SHA-256 of the token — a leaked DB row can't be used directly."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_reset_token(user: User) -> str:
    """Invalidate old tokens, create a new one, return the RAW token
    (the raw value is the only thing we ever 'email' to the user)."""
    PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update(
        {"used_at": utcnow()}, synchronize_session=False
    )
    raw_token = secrets.token_urlsafe(32)
    token = PasswordResetToken(
        user_id=user.id,
        token_hash=_hash_token(raw_token),
        expires_at=utcnow() + timedelta(minutes=RESET_TOKEN_TTL_MINUTES),
    )
    db.session.add(token)
    db.session.commit()
    return raw_token


def reset_password(raw_token: str, new_password: str) -> tuple[bool, str]:
    """Validate a reset token and set the new password.

    Returns (success, message). The token is marked used immediately
    so it cannot be replayed.
    """
    token = PasswordResetToken.query.filter_by(
        token_hash=_hash_token(raw_token)
    ).first()

    if token is None:
        return False, "This reset link is invalid."
    if token.used_at is not None:
        return False, "This reset link has already been used."
    if token.expires_at <= utcnow():
        return False, "This reset link has expired. Please request a new one."

    user = token.user
    if user is None:
        return False, "This reset link is invalid."

    user.set_password(new_password)
    token.used_at = utcnow()
    db.session.commit()
    return True, "Your password has been changed. You can now log in."


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------
def update_profile(user: User, *, full_name: str, phone: str, location: str) -> None:
    user.full_name = full_name
    user.phone = phone or None
    user.location = location or None
    db.session.commit()


def change_password(user: User, current_password: str, new_password: str) -> tuple[bool, str]:
    if not user.check_password(current_password):
        return False, "Your current password is incorrect."
    user.set_password(new_password)
    db.session.commit()
    return True, "Your password has been updated."
