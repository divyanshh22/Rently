"""Customer dashboard: stats, wishlist, rental history (Phase 6)."""
from flask import Blueprint

bp = Blueprint("customer", __name__, url_prefix="/dashboard")

from app.customer import routes  # noqa: E402, F401
