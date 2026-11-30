"""Payment recording, receipts and refunds (Phase 6)."""
from flask import Blueprint

bp = Blueprint("payments", __name__, url_prefix="/payments")

from app.payments import routes  # noqa: E402, F401
