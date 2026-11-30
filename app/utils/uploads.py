"""
Safe image uploads.

Rules enforced here (never trust the browser):
1. Extension must be in the allow-list.
2. The file must actually open as an image (Pillow verifies it) —
   a .jpg that is really a script/EXE is rejected.
3. Images are re-encoded to JPEG at max 1600px: this strips hidden
   metadata (EXIF/GPS) and normalises format/size on disk.
4. Files get a random name — the original name is never used, so
   uploaded files can't overwrite app code or other uploads.
"""
import os
import secrets

from flask import current_app
from PIL import Image, UnidentifiedImageError

# Formats Pillow may re-encode (after the extension check)
SAFE_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_IMAGE_EDGE = 1600


def _products_folder() -> str:
    return os.path.join(current_app.config["UPLOAD_FOLDER"], "products")


def save_product_image(file) -> str:
    """Validate, normalise and store an upload.

    Returns the filename relative to uploads/products/ (what goes into
    ProductImage.filename). Raises ValueError with a user-friendly
    message when the file is not acceptable.
    """
    allowed = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
    name = (file.filename or "").strip()
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""

    if ext not in allowed:
        raise ValueError(f"Allowed image types: {', '.join(sorted(allowed))}.")

    try:
        img = Image.open(file.stream)
        img.load()                      # forces full decode → rejects corrupt files
    except (UnidentifiedImageError, OSError):
        raise ValueError("That file is not a valid image.")

    if img.format not in SAFE_FORMATS:
        raise ValueError("Unsupported image format.")

    # Normalise: strip EXIF (privacy), cap size, consistent format
    img = img.convert("RGB")
    img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))

    filename = f"{secrets.token_hex(16)}.jpg"
    img.save(os.path.join(_products_folder(), filename), "JPEG", quality=85)
    return filename


def delete_product_image(filename: str) -> None:
    """Remove a stored image file. Silently ignores missing files.

    Double-checks the resolved path stays inside the products folder
    (defense in depth against a poisoned DB value).
    """
    if not filename:
        return
    folder = os.path.realpath(_products_folder())
    path = os.path.realpath(os.path.join(folder, filename))
    if not path.startswith(folder + os.sep):
        return
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass  # log in production; never break the request
