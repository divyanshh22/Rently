"""
Payment and Refund models.

Rules:
- A payment is only SUCCESS after server-side verification (never assumed).
- transaction_ref is UNIQUE → double-submitting the same payment is rejected
  by the database, not just by application code.
"""
from app.extensions import db
from app.models.mixins import TimestampMixin, utcnow


class Payment(TimestampMixin, db.Model):
    __tablename__ = "payments"

    # payment_type
    RENTAL = "RENTAL"
    DEPOSIT = "DEPOSIT"

    # status
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    REFUNDED = "REFUNDED"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(
        db.Integer, db.ForeignKey("rental_bookings.id", ondelete="RESTRICT"), nullable=False,
        index=True,
    )
    payer_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_type = db.Column(db.String(20), nullable=False, default=RENTAL)
    method = db.Column(db.String(30))                    # CARD / BANK_TRANSFER / CASH / WALLET
    status = db.Column(db.String(20), nullable=False, default=PENDING, index=True)
    transaction_ref = db.Column(db.String(64), unique=True)  # gateway / manual reference
    paid_at = db.Column(db.DateTime)

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_payment_amount"),
        db.CheckConstraint(
            "payment_type IN ('RENTAL','DEPOSIT')", name="ck_payment_type"
        ),
        db.CheckConstraint(
            "status IN ('PENDING','SUCCESS','FAILED','REFUNDED')", name="ck_payment_status"
        ),
        # One rental payment + one deposit payment per booking
        db.UniqueConstraint("booking_id", "payment_type", name="uq_booking_payment_type"),
        db.Index("ix_payments_status_created", "status", "created_at"),
    )

    booking = db.relationship("RentalBooking", back_populates="payments")
    payer = db.relationship("User", foreign_keys=[payer_id])
    refunds = db.relationship(
        "Refund", back_populates="payment", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Payment {self.reference_display} {self.amount} {self.status}>"

    @property
    def reference_display(self) -> str:
        return self.transaction_ref or f"PAY-{self.id}"


class Refund(TimestampMixin, db.Model):
    __tablename__ = "refunds"

    REQUESTED = "REQUESTED"
    PROCESSED = "PROCESSED"
    REJECTED = "REJECTED"

    id = db.Column(db.Integer, primary_key=True)
    payment_id = db.Column(
        db.Integer, db.ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    booking_id = db.Column(
        db.Integer, db.ForeignKey("rental_bookings.id", ondelete="CASCADE"), nullable=False,
        index=True,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, default=REQUESTED)
    reason = db.Column(db.String(255))
    processed_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    processed_at = db.Column(db.DateTime)

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_refund_amount"),
        db.CheckConstraint(
            "status IN ('REQUESTED','PROCESSED','REJECTED')", name="ck_refund_status"
        ),
    )

    payment = db.relationship("Payment", back_populates="refunds")
    booking = db.relationship("RentalBooking", back_populates="refund_records")
    processor = db.relationship("User", foreign_keys=[processed_by])

    def mark_processed(self, admin_user_id: int) -> None:
        self.status = self.PROCESSED
        self.processed_by = admin_user_id
        self.processed_at = utcnow()

    def __repr__(self) -> str:
        return f"<Refund {self.amount} {self.status}>"
