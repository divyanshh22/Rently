"""
User, Role and password-reset models.

Security notes:
- Passwords are stored only as salted hashes (Werkzeug scrypt/pbkdf2).
- Reset tokens are stored HASHED and expire, so a leaked database row
  cannot be used to take over an account.
"""
from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models.mixins import TimestampMixin, utcnow


class Role(db.Model):
    """Three roles drive every authorization decision in the app."""

    __tablename__ = "roles"

    ADMIN = "ADMIN"
    SELLER = "SELLER"
    CUSTOMER = "CUSTOMER"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(30), unique=True, nullable=False)
    description = db.Column(db.String(255))

    users = db.relationship("User", back_populates="role", lazy="dynamic")

    def __repr__(self) -> str:
        return f"<Role {self.name}>"


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    role_id = db.Column(
        db.Integer, db.ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    username = db.Column(db.String(50), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    avatar_url = db.Column(db.String(255))
    location = db.Column(db.String(100))           # city, used for filters
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_verified = db.Column(db.Boolean, nullable=False, default=False)
    last_login = db.Column(db.DateTime)

    __table_args__ = (
        db.Index("ix_users_role_active", "role_id", "is_active"),
    )

    # --- relationships ---
    role = db.relationship("Role", back_populates="users")
    products = db.relationship("Product", back_populates="seller", lazy="dynamic")
    bookings = db.relationship(
        "RentalBooking", back_populates="renter", foreign_keys="RentalBooking.renter_id"
    )
    reviews = db.relationship("Review", back_populates="reviewer", lazy="dynamic")
    wishlist_items = db.relationship("Wishlist", back_populates="user", lazy="dynamic")
    complaints = db.relationship("Complaint", back_populates="reporter", lazy="dynamic")

    # --- password helpers ---
    def set_password(self, raw_password: str) -> None:
        """Hash the password; the plain text is never stored or logged."""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    # --- authorization helpers used by decorators ---
    @property
    def role_name(self) -> str:
        return self.role.name if self.role else ""

    def has_role(self, *names: str) -> bool:
        return self.role_name in names

    @property
    def is_admin(self) -> bool:
        return self.role_name == Role.ADMIN

    @property
    def is_seller(self) -> bool:
        return self.role_name == Role.SELLER

    @property
    def is_customer(self) -> bool:
        return self.role_name == Role.CUSTOMER

    def __repr__(self) -> str:
        return f"<User {self.username} ({self.role_name})>"


class PasswordResetToken(db.Model):
    """Single-use, expiring reset token (hash stored, raw token emailed)."""

    __tablename__ = "password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", backref=db.backref("reset_tokens", lazy="dynamic"))

    @property
    def is_valid(self) -> bool:
        """Valid only if unused and not expired."""
        return self.used_at is None and self.expires_at > utcnow()
