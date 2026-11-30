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
    return (
        f"mysql+pymysql://{quote_plus(user)}:{quote_plus(password)}"
        f"@{host}:{port}/{name}?charset=utf8mb4"
    )


class Config:
    """Shared settings used by every environment."""

    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-secret-change-me"

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # pre_ping avoids "server has gone away" errors; recycle stale connections
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 3600}

    # --- Uploads ---
    UPLOAD_FOLDER = str(BASE_DIR / "uploads")
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # 8 MB hard limit per request
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

    # --- Session / cookie security ---
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True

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


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = True      # cookies only sent over HTTPS
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or _mysql_uri(
        "DB_NAME", "rental_marketplace"
    )

    @classmethod
    def init_app(cls, app):
        Config.init_app(app)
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
