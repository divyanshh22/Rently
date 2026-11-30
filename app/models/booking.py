"""
RentalBooking and BookingStatusHistory models — the core of the marketplace.

Booking rules enforced here (business logic itself lives in services):
- end_date >= start_date        (CHECK constraint)
- overlap index supports the "no double booking" query
- price snapshots protect historical accuracy
- every status change is written to history
"""
from app.extensions import db
from app.models.mixins import TimestampMixin, utcnow


class RentalBooking(TimestampMixin, db.Model):
    __tablename__ = "rental_bookings"

    # --- status values (single source of truth for the booking lifecycle) ---
    PENDING = "PENDING"        # renter submitted, waiting for owner
    APPROVED = "APPROVED"      # owner accepted, awaiting payment/start
    REJECTED = "REJECTED"      # owner declined
    ACTIVE = "ACTIVE"          # rental in progress
    COMPLETED = "COMPLETED"    # product returned
    CANCELLED = "CANCELLED"    # cancelled by renter or owner before completion

    ALL_STATUSES = (PENDING, APPROVED, REJECTED, ACTIVE, COMPLETED, CANCELLED)

    # Statuses that occupy the product's calendar (block other bookings)
    BLOCKING_STATUSES = (PENDING, APPROVED, ACTIVE)

    id = db.Column(db.Integer, primary_key=True)
    reference = db.Column(db.String(20), unique=True, nullable=False, index=True)
    product_id = db.Column(
        db.Integer, db.ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    renter_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )

    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    rental_days = db.Column(db.SmallInteger, nullable=False)

    # --- price snapshot at booking time ---
    daily_rate = db.Column(db.Numeric(10, 2), nullable=False)
    weekly_rate = db.Column(db.Numeric(10, 2))
    monthly_rate = db.Column(db.Numeric(10, 2))
    rental_price = db.Column(db.Numeric(12, 2), nullable=False)
    security_deposit = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    additional_charges = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    total_amount = db.Column(db.Numeric(12, 2), nullable=False)

    status = db.Column(db.String(20), nullable=False, default=PENDING, index=True)
    reject_reason = db.Column(db.String(255))
    cancel_reason = db.Column(db.String(255))

    __table_args__ = (
        db.CheckConstraint("end_date >= start_date", name="ck_booking_dates"),
        db.CheckConstraint("rental_days >= 1", name="ck_booking_days"),
        db.CheckConstraint(
            "status IN ('PENDING','APPROVED','REJECTED','ACTIVE','COMPLETED','CANCELLED')",
            name="ck_booking_status",
        ),
        # Availability / overlap query
        db.Index("ix_booking_product_dates", "product_id", "start_date", "end_date"),
        # Customer dashboard counters
        db.Index("ix_booking_renter_status", "renter_id", "status"),
        # Admin dashboard counters + recent activity
        db.Index("ix_booking_status_created", "status", "created_at"),
    )

    # --- relationships ---
    product = db.relationship("Product", back_populates="bookings")
    renter = db.relationship("User", back_populates="bookings", foreign_keys=[renter_id])
    status_history = db.relationship(
        "BookingStatusHistory",
        back_populates="booking",
        cascade="all, delete-orphan",
        order_by="BookingStatusHistory.created_at",
    )
    payments = db.relationship("Payment", back_populates="booking", lazy="dynamic")
    refund_records = db.relationship("Refund", back_populates="booking", lazy="dynamic")
    review = db.relationship("Review", back_populates="booking", uselist=False)

    def occupies_calendar(self) -> bool:
        """True if this booking blocks the product for its date range."""
        return self.status in self.BLOCKING_STATUSES

    def __repr__(self) -> str:
        return f"<Booking {self.reference} ({self.status})>"


class BookingStatusHistory(db.Model):
    """Audit trail: who changed the booking status, when, and why."""

    __tablename__ = "booking_status_history"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(
        db.Integer, db.ForeignKey("rental_bookings.id", ondelete="CASCADE"), nullable=False,
        index=True,
    )
    old_status = db.Column(db.String(20))
    new_status = db.Column(db.String(20), nullable=False)
    changed_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL")
    )  # NULL = system event
    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    booking = db.relationship("RentalBooking", back_populates="status_history")
    changed_by_user = db.relationship("User", foreign_keys=[changed_by])

    def __repr__(self) -> str:
        return f"<History {self.old_status} -> {self.new_status}>"
