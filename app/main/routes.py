"""Public routes: homepage and safe serving of uploaded product images."""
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


@bp.route("/media/products/<path:filename>")
def product_media(filename):
    """Serve product images from uploads/products ONLY.

    send_from_directory blocks path traversal (e.g. ../../.env), and
    this route never exposes other upload folders (avatars, documents).
    """
    folder = os.path.join(current_app.config["UPLOAD_FOLDER"], "products")
    if not os.path.isfile(os.path.join(folder, filename)):
        abort(404)
    return send_from_directory(folder, filename, max_age=3600)
