"""Product service: browse, create, update, availability and pricing.

Rules:
- create_product() returns PENDING (moderation) products — seller must approve before visible
- weekly price must be cheaper than 7 dailies; monthly cheaper than 4 weeks
- browse_query() applies all filters + sorting + availability filtering
- homepage_data() returns stats + categories + popular/recent lists (+ Phase 7 wishlist hearts)
"""
from datetime import date, timedelta

from app.extensions import db
from app.models import Category, Product, ProductImage, RentalBooking
from app.services.booking_service import availability_service
from app.utils.uploads import save_product_image, delete_product_image as _delete_product_image_file


# ---------------------------------------------------------------------------
# Sorting options for the listing page
# ---------------------------------------------------------------------------
SORTS = {
    "newest": ("Newest first", "created_at desc"),
    "price_asc": ("Price: low to high", "daily_price asc"),
    "price_desc": ("Price: high to low", "daily_price desc"),
    "popular": ("Most viewed", "views_count desc"),
}


# ---------------------------------------------------------------------------
# Create / update / delete
# ---------------------------------------------------------------------------
def create_product(seller, data: dict) -> Product:
    """Create a PENDING listing. Raises ValueError on invalid data."""
    _validate_prices(data.get("daily_price"), data.get("weekly_price"), data.get("monthly_price"))

    product = Product(
        seller_id=seller.id,
        category_id=data["category_id"],
        title=data["title"],
        slug=data.get("slug") or _slugify(data["title"]),
        description=data["description"],
        location=data["location"],
        daily_price=data["daily_price"],
        weekly_price=data.get("weekly_price"),
        monthly_price=data.get("monthly_price"),
        security_deposit=data.get("security_deposit", 0),
        min_rental_days=data.get("min_rental_days", 1),
        max_rental_days=data.get("max_rental_days", 90),
        is_active=data.get("is_active", True),
        approval_status=Product.PENDING,
    )
    db.session.add(product)
    db.session.commit()
    return product


def update_product(product: Product, data: dict) -> Product:
    """Update an editable listing's fields; resets it to PENDING for re-moderation."""
    _validate_prices(data.get("daily_price"), data.get("weekly_price"), data.get("monthly_price"))

    product.category_id = data["category_id"]
    product.title = data["title"]
    product.slug = data.get("slug") or _slugify(data["title"])
    product.description = data["description"]
    product.location = data["location"]
    product.daily_price = data["daily_price"]
    product.weekly_price = data.get("weekly_price")
    product.monthly_price = data.get("monthly_price")
    product.security_deposit = data.get("security_deposit", 0)
    product.min_rental_days = data.get("min_rental_days", 1)
    product.max_rental_days = data.get("max_rental_days", 90)
    product.is_active = data.get("is_active", True)
    # Editing re-opens moderation — the admin must re-approve
    product.approval_status = Product.PENDING
    db.session.commit()
    return product


def delete_product(product: Product) -> None:
    """Remove a listing; raises ValueError if blocking bookings exist."""
    blocking = (
        RentalBooking.query.filter_by(product_id=product.id)
        .filter(RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES))
        .first()
    )
    if blocking:
        raise ValueError("This listing has active bookings — cannot delete it.")

    # remove image files first
    for image in product.images:
        delete_product_image_record(image)

    db.session.delete(product)
    db.session.commit()


def owned_product_or_none(product_id: int, user) -> Product | None:
    """Fetch a product the current user is allowed to manage, or None."""
    if user.is_admin:
        return db.session.get(Product, product_id)
    return Product.query.filter_by(id=product_id, seller_id=user.id).first()


# ---------------------------------------------------------------------------
# Gallery images
# ---------------------------------------------------------------------------
# Mirrors the promise in ProductImageForm: "max 8 total".
MAX_IMAGES_PER_PRODUCT = 8


def add_product_images(product: Product, files) -> list:
    """Validate, store and link upload images. Returns saved records."""
    saved = []
    files = [f for f in files if f and f.filename]
    # Enforced server-side: the browser-side hint is not a control.
    if len(product.images) + len(files) > MAX_IMAGES_PER_PRODUCT:
        raise ValueError(
            f"A listing can have at most {MAX_IMAGES_PER_PRODUCT} images."
        )
    # max() is None for a gallery with no rows, but 0 for a product whose
    # only image sits at sort_order 0 — `or 0` would restart at 0 and
    # trip the (product_id, sort_order) UNIQUE constraint.
    max_order = (
        db.session.query(db.func.max(ProductImage.sort_order))
        .filter_by(product_id=product.id)
        .scalar()
    )
    next_order = 0 if max_order is None else max_order + 1
    for file in files:
        if not file or not file.filename:
            continue
        filename = save_product_image(file)
        image = ProductImage(
            product_id=product.id,
            filename=filename,
            sort_order=next_order,
            is_primary=(next_order == 0 and product.primary_image is None),
        )
        next_order += 1
        db.session.add(image)
        saved.append(image)
    db.session.commit()
    return saved


def delete_product_image_record(image: ProductImage) -> None:
    """Delete an image record (and its file if it was the last copy)."""
    filename = image.filename
    db.session.delete(image)
    db.session.commit()
    _delete_product_image_file(filename)


def set_primary_image(image: ProductImage) -> None:
    """Flip the primary flag to this image, clearing others."""
    product = image.product
    for img in product.images:
        img.is_primary = False
    image.is_primary = True
    db.session.commit()


# ---------------------------------------------------------------------------
# Availability
# ---------------------------------------------------------------------------
def busy_product_ids(product_ids: list[int]) -> set[int]:
    """Products with a blocking-status booking covering today."""
    if not product_ids:
        return set()
    today = date.today()
    rows = (
        db.session.query(RentalBooking.product_id)
        .filter(
            RentalBooking.product_id.in_(product_ids),
            RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES),
            RentalBooking.start_date <= today,
            RentalBooking.end_date >= today,
        )
        .distinct()
        .all()
    )
    return {product_id for (product_id,) in rows}


def is_bookable(product: Product, start: date, end: date) -> bool:
    """Check calendar availability + product availability status."""
    if not availability_service.is_bookable(product):
        return False
    # availability_service.is_bookable takes only the product — the date
    # range belongs to conflict_error (passing it through crashed with a
    # TypeError the moment this helper was called).
    return availability_service.conflict_error(product.id, start, end) is None


# ---------------------------------------------------------------------------
# Homepage
# ---------------------------------------------------------------------------
def homepage_data() -> dict:
    """Stats + categories + popular/recent lists for the homepage."""
    categories = Category.query.filter_by(is_active=True).order_by(Category.name).all()
    cat_counts = {
        c.id: Product.query.filter_by(category_id=c.id, approval_status=Product.APPROVED, is_active=True).count()
        for c in categories
    }
    popular = (
        Product.query.filter_by(approval_status=Product.APPROVED, is_active=True)
        .order_by(Product.views_count.desc())
        .limit(6)
        .all()
    )
    recent = (
        Product.query.filter_by(approval_status=Product.APPROVED, is_active=True)
        .order_by(Product.created_at.desc())
        .limit(6)
        .all()
    )
    busy_ids = busy_product_ids([p.id for p in popular + recent])
    from flask_login import current_user

    wished_ids = set()
    if current_user.is_authenticated:
        from app.services import wishlist_service

        wished_ids = wishlist_service.wished_ids(current_user)

    return {
        "categories": categories,
        "cat_counts": cat_counts,
        "stats": {
            "products": Product.query.filter_by(approval_status=Product.APPROVED, is_active=True).count(),
            "owners": db.session.query(Product.seller_id)
            .filter_by(approval_status=Product.APPROVED, is_active=True)
            .distinct()
            .count(),
            "categories": len(categories),
        },
        "popular": popular,
        "recent": recent,
        "busy_ids": busy_ids,
        "wished_ids": wished_ids,
    }


# ---------------------------------------------------------------------------
# Listing page query
# ---------------------------------------------------------------------------
def browse_query(
    q: str | None,
    category: str | None,
    min_price: float | None,
    max_price: float | None,
    location: str | None,
    available_only: bool,
    sort: str,
):
    """Query of APPROVED + active products with filters + sorting."""
    query = Product.query.filter_by(approval_status=Product.APPROVED, is_active=True)
    if q:
        query = query.filter(Product.title.ilike(f"%{q}%"))
    if category:
        query = query.join(Category).filter(Category.slug == category)
    if min_price is not None:
        query = query.filter(Product.daily_price >= min_price)
    if max_price is not None:
        query = query.filter(Product.daily_price <= max_price)
    if location:
        query = query.filter(Product.location.ilike(f"%{location}%"))
    if available_only:
        today = date.today()
        query = query.filter(
            db.exists().where(
                RentalBooking.product_id == Product.id,
                RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES),
                RentalBooking.start_date <= today,
                RentalBooking.end_date >= today,
            ).__neg__()
        )
    sort_key = SORTS.get(sort, SORTS["newest"])[1]
    query = query.order_by(db.text(sort_key))
    return query


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _slugify(title: str) -> str:
    import re

    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return slug or "listing"


def _validate_prices(daily, weekly, monthly) -> None:
    try:
        daily = float(daily)
    except (TypeError, ValueError):
        raise ValueError("Daily price must be a number.")
    if daily <= 0:
        raise ValueError("Daily price must be greater than zero.")
    if weekly is not None:
        weekly = float(weekly)
        if weekly >= daily * 7:
            raise ValueError("Weekly rate must be cheaper than 7 daily rates.")
    if monthly is not None:
        monthly = float(monthly)
        weekly = float(weekly) if weekly is not None else daily * 7
        if monthly >= weekly * 4:
            raise ValueError("Monthly rate must be cheaper than 4 weekly rates.")


def available_products() -> list:
    """All APPROVED + active products."""
    return (
        Product.query.filter_by(approval_status=Product.APPROVED, is_active=True)
        .order_by(Product.created_at.desc())
        .all()
    )


def search_products(query: str) -> list:
    """Products whose title contains query."""
    return (
        Product.query.filter_by(approval_status=Product.APPROVED, is_active=True)
        .filter(Product.title.ilike(f"%{query}%"))
        .order_by(Product.created_at.desc())
        .all()
    )


def available_by_category(category_id: int) -> list:
    """APPROVED + active products in a category."""
    return (
        Product.query.filter_by(category_id=category_id, approval_status=Product.APPROVED, is_active=True)
        .order_by(Product.created_at.desc())
        .all()
    )
