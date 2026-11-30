"""Main blueprint: public pages (homepage, static content)."""
from flask import Blueprint

bp = Blueprint("main", __name__)

from app.main import routes  # noqa: E402, F401  (routes register themselves on bp)
