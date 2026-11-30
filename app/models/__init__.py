"""
Central model registry.

Importing every model here (a) gives Flask-Migrate one place to discover
the full schema and (b) guarantees all relationships resolve.
"""
from app.models.mixins import TimestampMixin, utcnow  # noqa: F401
from app.models.user import PasswordResetToken, Role, User  # noqa: F401
from app.models.product import Category, Product, ProductBlockedDate, ProductImage  # noqa: F401
from app.models.booking import BookingStatusHistory, RentalBooking  # noqa: F401
from app.models.payment import Payment, Refund  # noqa: F401
from app.models.review import Complaint, Review, Wishlist  # noqa: F401

__all__ = [
    "Role",
    "User",
    "PasswordResetToken",
    "Category",
    "Product",
    "ProductImage",
    "ProductBlockedDate",
    "RentalBooking",
    "BookingStatusHistory",
    "Payment",
    "Refund",
    "Wishlist",
    "Review",
    "Complaint",
]
