"""
Product, Category, ProductImage and ProductBlockedDate models.

Money fields use DECIMAL (never FLOAT) so values stay exact.
"""
from app.extensions import db
from app.models.mixins import TimestampMixin


class Category(db.Model):
    """Product categories (e.g. 'Cameras', 'Furniture').

    parent_id allows optional sub-categories (self-referencing one-to-many).
    """

    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(60), unique=True, nullable=False)
    slug = db.Column(db.String(80), unique=True, nullable=False, index=True)
    icon = db.Column(db.String(50))                 # Bootstrap Icons class
    parent_id = db.Column(
        db.Integer, db.ForeignKey("categories.id", ondelete="SET NULL")
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    parent = db.relationship("Category", remote_side=[id], back_populates="children")
    children = db.relationship("Category", back_populates="parent")
    products = db.relationship("Product", back_populates="category", lazy="dynamic")

    def __repr__(self) -> str:
        return f"<Category {self.name}>"


class Product(TimestampMixin, db.Model):
    """A rental listing owned by a SELLER."""

    __tablename__ = "products"

    # approval_status values (admin moderation)
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"

    id = db.Column(db.Integer, primary_key=True)
    seller_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    category_id = db.Column(
        db.Integer, db.ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False
    )
    title = db.Column(db.String(150), nullable=False, index=True)
    slug = db.Column(db.String(180), unique=True, nullable=False)
    description = db.Column(db.Text, nullable=False)
    location = db.Column(db.String(100), nullable=False, index=True)   # city

    # --- pricing (snapshot values are copied onto bookings) ---
    daily_price = db.Column(db.Numeric(10, 2), nullable=False)
    weekly_price = db.Column(db.Numeric(10, 2))                        # optional discount
    monthly_price = db.Column(db.Numeric(10, 2))                       # optional discount
    security_deposit = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    min_rental_days = db.Column(db.SmallInteger, nullable=False, default=1)
    max_rental_days = db.Column(db.SmallInteger, nullable=False, default=90)

    # --- state ---
    is_active = db.Column(db.Boolean, nullable=False, default=True)     # owner toggle
    approval_status = db.Column(
        db.String(20), nullable=False, default=PENDING, index=True
    )
    views_count = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.CheckConstraint("daily_price > 0", name="ck_product_daily_price"),
        db.CheckConstraint("security_deposit >= 0", name="ck_product_deposit"),
        db.CheckConstraint("min_rental_days >= 1", name="ck_product_min_days"),
        db.CheckConstraint("max_rental_days >= min_rental_days", name="ck_product_max_days"),
        # Main browse query: active + approved, sorted/filtered by price
        db.Index("ix_products_browse", "approval_status", "is_active", "daily_price"),
        db.Index("ix_products_category_status", "category_id", "approval_status", "is_active"),
    )

    # --- relationships ---
    seller = db.relationship("User", back_populates="products")
    category = db.relationship("Category", back_populates="products")
    images = db.relationship(
        "ProductImage",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductImage.sort_order",
    )
    blocked_dates = db.relationship(
        "ProductBlockedDate", back_populates="product", cascade="all, delete-orphan"
    )
    bookings = db.relationship(
        "RentalBooking", back_populates="product", lazy="dynamic"
    )
    reviews = db.relationship("Review", back_populates="product", lazy="dynamic")
    wishlisted_by = db.relationship(
        "Wishlist", back_populates="product", lazy="dynamic"
    )

    @property
    def primary_image(self):
        """Image shown on cards and as the gallery cover."""
        for image in self.images:
            if image.is_primary:
                return image
        return self.images[0] if self.images else None

    @property
    def average_rating(self):
        """Average of published reviews (None when there are none)."""
        from sqlalchemy import func

        from app.models.review import Review  # local import avoids circular import

        result = db.session.query(func.avg(Review.rating)).filter(
            Review.product_id == self.id
        ).scalar()
        return round(float(result), 1) if result else None

    def __repr__(self) -> str:
        return f"<Product {self.title!r}>"


class ProductImage(db.Model):
    """Gallery image; files live under uploads/products/."""

    __tablename__ = "product_images"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    filename = db.Column(db.String(255), nullable=False)
    sort_order = db.Column(db.SmallInteger, nullable=False, default=0)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=db.func.now())

    product = db.relationship("Product", back_populates="images")

    __table_args__ = (
        db.UniqueConstraint("product_id", "sort_order", name="uq_image_order"),
    )


class ProductBlockedDate(db.Model):
    """Dates an owner marks unavailable (maintenance, personal use...)."""

    __tablename__ = "product_blocked_dates"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    blocked_date = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(100))

    product = db.relationship("Product", back_populates="blocked_dates")

    __table_args__ = (
        db.UniqueConstraint("product_id", "blocked_date", name="uq_product_blocked_date"),
    )
