"""Public routes: homepage, About page and safe serving of uploaded product images."""
import os

from flask import abort, current_app, render_template, send_from_directory
from flask_login import current_user

from app.main import bp
from app.services import product_service, wishlist_service


@bp.route("/")
def index():
    data = product_service.homepage_data()
    # Paint hearts on the grids for logged-in users (one extra query)
    data["wished_ids"] = wishlist_service.wished_ids(current_user)
    return render_template("main/index.html", **data)


@bp.route("/about")
def about():
    """About page — static content only, no database access."""
    return render_template("main/about.html")


@bp.route("/media/products/<path:filename>")
def product_media(filename):
    """Serve product images from uploads/products ONLY.

    send_from_directory blocks path traversal (e.g. ../../.env), and
    this route never exposes other upload folders (avatars, documents).
    """
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], "products")
    if os.path.isfile(os.path.join(folder, filename)):
        return send_from_directory(folder, filename, max_age=3600)
    if filename.startswith("seed/"):
        seed_folder = os.path.join(current_app.static_folder, "images", "products")
        return send_from_directory(seed_folder, filename, max_age=3600)
    abort(404)
