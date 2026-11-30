"""
Wishlist (many-to-many junction), Review and Complaint models.
"""
from app.extensions import db
from app.models.mixins import TimestampMixin, utcnow


class Wishlist(db.Model):
    """users * -- * products  (junction table, no duplicates allowed)."""

    __tablename__ = "wishlist"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_id = db.Column(
        db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="wishlist_items")
    product = db.relationship("Product", back_populates="wishlisted_by")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),
    )

    def __repr__(self) -> str:
        return f"<Wishlist user={self.user_id} product={self.product_id}>"


class Review(TimestampMixin, db.Model):
    """Rating + comment on a product, ideally tied to a completed rental."""

    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(
        db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reviewer_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    booking_id = db.Column(
        db.Integer, db.ForeignKey("rental_bookings.id", ondelete="SET NULL")
    )  # verified-rental reviews; NULL allowed for general feedback
    rating = db.Column(db.SmallInteger, nullable=False)
    comment = db.Column(db.Text)

    __table_args__ = (
        db.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_review_rating"),
        # One review per user per rental
        db.UniqueConstraint("booking_id", "reviewer_id", name="uq_review_booking_reviewer"),
        db.Index("ix_reviews_product_rating", "product_id", "rating"),
    )

    product = db.relationship("Product", back_populates="reviews")
    reviewer = db.relationship("User", back_populates="reviews")
    booking = db.relationship("RentalBooking", back_populates="review")

    def __repr__(self) -> str:
        return f"<Review {self.rating}★ by user {self.reviewer_id}>"


class Complaint(db.Model):
    """Reported issues, handled by admins."""

    __tablename__ = "complaints"

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"

    id = db.Column(db.Integer, primary_key=True)
    reporter_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    booking_id = db.Column(
        db.Integer, db.ForeignKey("rental_bookings.id", ondelete="SET NULL")
    )
    subject = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default=OPEN, index=True)
    admin_note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    reporter = db.relationship("User", back_populates="complaints")
    booking = db.relationship("RentalBooking")

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('OPEN','IN_PROGRESS','RESOLVED','CLOSED')", name="ck_complaint_status"
        ),
    )

    def __repr__(self) -> str:
        return f"<Complaint #{self.id} {self.status}>"
