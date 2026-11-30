"""Seller dashboard: product CRUD, booking requests, earnings (Phase 6)."""
from flask import Blueprint

bp = Blueprint("seller", __name__, url_prefix="/seller")

from app.seller import routes  # noqa: E402, F401
