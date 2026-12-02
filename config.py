"""
Configuration classes for the Product Rental Marketplace.

Each environment gets its own class so that testing never touches the
real database and production can enforce stricter security settings.

All secrets come from environment variables (.env is loaded locally and
is git-ignored — see .env.example).
"""
import os
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

# Load .env from the project root (values already set in the real
# environment take precedence over .env entries).
load_dotenv(BASE_DIR / ".env")


def _mysql_uri(db_name_env: str, default_name: str) -> str:
    """Build a SQLAlchemy MySQL URI from environment variables."""
    user = os.environ.get("DB_USER", "root")
    password = os.environ.get("DB_PASSWORD", "")
    host = os.environ.get("DB_HOST", "127.0.0.1")
    port = os.environ.get("DB_PORT", "3306")
    name = os.environ.get(db_name_env, default_name)
    # quote_plus keeps special characters in the password safe inside the URI
    uri = (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{name}?charset=utf8mb4"
    )
    # Optional TLS: DB_SSL_CA points at a CA certificate file (PEM).
    ssl_ca = os.environ.get("DB_SSL_CA")
    if ssl_ca:
        uri += f"&ssl_ca={quote_plus(ssl_ca)}&ssl_verify_cert=true"
    return uri


def _production_uri() -> str:
    """Resolve the production database URI.

    - Render injects DATABASE_URL pointing at its managed PostgreSQL
      instance (Blueprint `fromDatabase` wiring in render.yaml).
    - Local production runs may instead use DATABASE_URL with a MySQL
      URL, or fall back to the individual DB_* variables (MySQL).

    Normalises legacy schemes so SQLAlchemy 2.x never sees the bare
    `postgres://` (driver removed) or driverless `mysql://` prefixes.
    """
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        return _mysql_uri("DB_NAME", "rental_marketplace")

    # Render hands out the legacy postgres:// scheme; SQLAlchemy needs a
    # driver-qualified URL. We ship psycopg (v3), not psycopg2.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    # Hosts that hand out bare mysql:// URLs (no driver segment)
    elif url.startswith("mysql://"):
        url = "mysql+pymysql://" + url[len("mysql://"):]

    if not url.startswith(("postgresql+psycopg://", "mysql+pymysql://")):
        raise RuntimeError(
            "DATABASE_URL must be a PostgreSQL (postgresql://) or MySQL "
            "(mysql+pymysql://) SQLAlchemy URL — see docs/DEPLOYMENT.md."
        )
    return url


class Config:
    """Shared settings used by every environment."""

    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-secret-change-me"

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # pre_ping avoids "server has gone away" errors; recycle stale connections
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 3600}

    # --- Uploads ---
    # Overridable so production can point at a persistent Render Disk
    # (e.g. UPLOAD_FOLDER=/var/data) instead of the ephemeral filesystem.
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or str(BASE_DIR / "uploads")
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB hard limit per request
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

    # Canonical public origin (e.g. https://rental-marketplace.onrender.com).
    # Password-reset links are built from it so a poisoned Host header
    # can never point victims at an attacker-controlled server (M-1).
    BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")

    # --- Session / cookie security ---
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    PREFERRED_URL_SCHEME = "http"   # production overrides to https

    # --- Login brute-force protection ---
    # (max failed attempts, window seconds) per identifier; None disables.
    LOGIN_RATE_LIMIT = (10, 900)

    # --- Pagination defaults ---
    PRODUCTS_PER_PAGE = 12
    BOOKINGS_PER_PAGE = 10

    @staticmethod
    def init_app(app):
        """Create upload folders if they do not exist yet."""
        for sub in ("products", "avatars", "documents"):
            path = os.path.join(app.config["UPLOAD_FOLDER"], sub)
            os.makedirs(path, exist_ok=True)


class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = _mysql_uri("DB_NAME", "rental_marketplace")
    SESSION_COOKIE_SECURE = False


class TestingConfig(Config):
    # Fast in-memory database for the pytest suite (Phase 8)
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False          # CSRF tokens are tested separately
    SESSION_COOKIE_SECURE = False
    SERVER_NAME = "localhost"         # allows url_for() outside a request
    LOGIN_RATE_LIMIT = None           # tests opt in explicitly


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True      # cookies only sent over HTTPS
    REMEMBER_COOKIE_SECURE = True     # remember-me as hardened as session
    PREFERRED_URL_SCHEME = "https"    # behind Render's TLS proxy

    @classmethod
    def init_app(cls, app):
        Config.init_app(app)
        # Resolved here (not at import time) so a bad DATABASE_URL only
        # breaks production boots, never development or tests.
        app.config["SQLALCHEMY_DATABASE_URI"] = _production_uri()
        # Fail fast: production must never run with a default secret
        if not os.environ.get("SECRET_KEY"):
            raise RuntimeError("SECRET_KEY environment variable is required in production.")


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(name: str | None = None):
    """Return a config class by name (defaults to development)."""
    name = (name or os.environ.get("APP_CONFIG") or "development").lower()
    if name not in CONFIGS:
        raise RuntimeError(f"Unknown configuration: {name!r}. Choose from {list(CONFIGS)}")
    return CONFIGS[name]
