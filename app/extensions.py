"""
Flask extensions are created here WITHOUT an app instance, then
initialized inside the application factory (app/__init__.py).

This "extensions pattern" avoids circular imports when blueprints and
services need to use db / login_manager.
"""
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf import CSRFProtect
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
csrf = CSRFProtect()
login_manager = LoginManager()

# Flask-Login settings: where to send anonymous users, and the flash
# category used when access is denied.
login_manager.login_view = "auth.login"
login_manager.login_message_category = "error"
login_manager.session_protection = "strong"
