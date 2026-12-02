"""
Application factory.

create_app() builds a fresh Flask app for the given configuration, which
makes it easy for pytest to spin up isolated instances later.
"""
import os

from flask import Flask, render_template

from config import get_config
from app.extensions import csrf, db, login_manager, migrate
from app.utils.currency import format_inr


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(get_config(config_name))
    app.jinja_env.filters["inr"] = format_inr

    # Create upload folders (uploads/products, uploads/avatars, ...)
    config_cls = get_config(config_name)
    if hasattr(config_cls, "init_app"):
        config_cls.init_app(app)

    _init_extensions(app)
    _register_blueprints(app)
    _register_error_handlers(app)
    _register_security_headers(app)
    _register_shell_context(app)

    from app.commands import register_commands

    register_commands(app)

    return app


def _init_extensions(app: Flask) -> None:
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    # --- Flask-Login callbacks -------------------------------------------
    # user_loader: turns the user id stored in the session back into a
    # User object on every request. Returning None for unknown/disabled
    # ids safely logs the user out.
    @login_manager.user_loader
    def load_user(user_id: str):
        from app.models import User

        try:
            user = db.session.get(User, int(user_id))
        except (ValueError, TypeError):
            return None
        # Deactivated accounts must not stay logged in
        if user is None or not user.is_active:
            return None
        return user

    @login_manager.unauthorized_handler
    def unauthorized():
        from flask import flash, redirect, url_for

        flash("Please log in to access that page.", "error")
        return redirect(url_for("auth.login"))


def _register_blueprints(app: Flask) -> None:
    from app.main import bp as main_bp
    from app.auth import bp as auth_bp
    from app.products import bp as products_bp
    from app.bookings import bp as bookings_bp
    from app.customer import bp as customer_bp
    from app.seller import bp as seller_bp
    from app.admin import bp as admin_bp
    from app.payments import bp as payments_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(bookings_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(seller_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(payments_bp)


def _register_error_handlers(app: Flask) -> None:
    """Safe error handling: never leak internals to the user."""

    @app.errorhandler(403)
    def forbidden(_e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(_e):
        db.session.rollback()  # never leave a broken transaction open
        return render_template("errors/500.html"), 500


def _register_security_headers(app: Flask) -> None:
    """Hardening headers on every response, error pages included.

    setdefault keeps them overridable per-response if a view ever needs
    to relax one (none do today).
    """

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response


def _register_shell_context(app: Flask) -> None:
    """Expose db and models in `flask shell` for quick manual checks."""
    from app import models as _models  # noqa: F401  (ensures models are loaded)

    @app.shell_context_processor
    def make_shell_context():
        return {"db": db, "models": _models}
