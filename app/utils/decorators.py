"""
Authorization decorators.

Usage:
    @bp.route("/seller/products")
    @login_required
    @roles_required(Role.SELLER)      # or roles_required("SELLER")
    def add_product(): ...

Rules:
- Unauthenticated users are sent to the login page (with ?next=).
- Authenticated users without the right role get a clean 403,
  never another user's private data.
"""
from functools import wraps

from flask import abort, flash, redirect, request, url_for
from flask_login import current_user


def roles_required(*allowed_roles: str):
    """Allow access only to users whose role is in *allowed_roles*."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                flash("Please log in to access that page.", "error")
                return redirect(url_for("auth.login", next=request.path))
            if not current_user.has_role(*allowed_roles):
                # Never reveal what the page contains
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def verified_required(view):
    """Require a verified account (used where trust matters)."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated:
            flash("Please log in to access that page.", "error")
            return redirect(url_for("auth.login", next=request.path))
        if not current_user.is_verified:
            flash("Please verify your account first.", "error")
            return redirect(url_for("main.index"))
        return view(*args, **kwargs)

    return wrapped
