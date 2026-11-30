"""Dashboard aggregates — read-only reporting queries (no writes).

Each function returns a plain dict of numbers/rows so the dashboards stay
thin: routes only call these and hand the dict to the template.

All money goes through Decimal (never float) and every query is a single
GROUP BY or COUNT — no N+1 loops in views.
"""
from decimal import Decimal

from sqlalchemy import func

from app.extensions import db
from app.models import (
    Payment,
    Product,
    Refund,
    RentalBooking,
    Review,
    User,
    Wishlist,
)


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


# ===========================================================================
# Customer dashboard
# ===========================================================================
def customer_dashboard(user: User) -> dict:
    """Bookings by status, money spent, wishlist size, recent activity."""
    status_rows = (
        db.session.query(RentalBooking.status, func.count(RentalBooking.id))
        .filter(RentalBooking.renter_id == user.id)
        .group_by(RentalBooking.status)
        .all()
    )
    by_status = {status: count for status, count in status_rows}

    spent = _money(
        db.session.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.payer_id == user.id, Payment.status == Payment.SUCCESS)
        .scalar()
    )
    refunded = _money(
        db.session.query(func.coalesce(func.sum(Refund.amount), 0))
        .join(Payment, Refund.payment_id == Payment.id)
        .filter(Payment.payer_id == user.id, Refund.status == Refund.PROCESSED)
        .scalar()
    )

    return {
        "by_status": by_status,
        "active": by_status.get(RentalBooking.ACTIVE, 0),
        "upcoming": by_status.get(RentalBooking.APPROVED, 0),
        "pending": by_status.get(RentalBooking.PENDING, 0),
        "completed": by_status.get(RentalBooking.COMPLETED, 0),
        "total_bookings": sum(by_status.values()),
        "spent": spent,
        "refunded": refunded,
        "wishlist_count": Wishlist.query.filter_by(user_id=user.id).count(),
        "review_count": Review.query.filter_by(reviewer_id=user.id).count(),
        "recent": (
            RentalBooking.query.filter_by(renter_id=user.id)
            .order_by(RentalBooking.created_at.desc())
            .limit(5)
            .all()
        ),
    }


# ===========================================================================
# Seller dashboard
# ===========================================================================
def seller_dashboard(user: User) -> dict:
    """Earnings from own listings, request queue, occupancy signals."""
    booking_status_rows = (
        db.session.query(RentalBooking.status, func.count(RentalBooking.id))
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == user.id)
        .group_by(RentalBooking.status)
        .all()
    )
    by_status = {status: count for status, count in booking_status_rows}

    # Gross earnings: SUCCESS payments on bookings of MY products.
    # (payments.payer is the renter; we join via booking -> product owner)
    earned = _money(
        db.session.query(func.coalesce(func.sum(Payment.amount), 0))
        .join(RentalBooking, Payment.booking_id == RentalBooking.id)
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(
            Product.seller_id == user.id,
            Payment.status.in_([Payment.SUCCESS, Payment.REFUNDED]),
        )
        .scalar()
    )
    refunded_out = _money(
        db.session.query(func.coalesce(func.sum(Refund.amount), 0))
        .join(Payment, Refund.payment_id == Payment.id)
        .join(RentalBooking, Payment.booking_id == RentalBooking.id)
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == user.id, Refund.status == Refund.PROCESSED)
        .scalar()
    )
    pending_refunds = (
        db.session.query(func.count(Refund.id))
        .join(Payment, Refund.payment_id == Payment.id)
        .join(RentalBooking, Payment.booking_id == RentalBooking.id)
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == user.id, Refund.status == Refund.REQUESTED)
        .scalar()
    )

    product_rows = (
        db.session.query(
            Product.id,
            Product.title,
            Product.approval_status,
            Product.is_active,
            Product.views_count,
            func.count(RentalBooking.id).label("booking_count"),
        )
        .outerjoin(RentalBooking, RentalBooking.product_id == Product.id)
        .filter(Product.seller_id == user.id)
        .group_by(Product.id)
        .order_by(func.count(RentalBooking.id).desc(), Product.views_count.desc())
        .all()
    )

    # Occupancy: booked days across blocking bookings.
    # Computed in Python (portable across MySQL and SQLite test DBs —
    # dialect-specific SQL like DATEDIFF would break the test suite).
    busy_days = 0
    blocking = (
        db.session.query(RentalBooking.start_date, RentalBooking.end_date)
        .join(Product, RentalBooking.product_id == Product.id)
        .filter(
            Product.seller_id == user.id,
            RentalBooking.status.in_(RentalBooking.BLOCKING_STATUSES),
        )
        .all()
    )
    for start, end in blocking:
        busy_days += (end - start).days + 1

    return {
        "by_status": by_status,
        "pending": by_status.get(RentalBooking.PENDING, 0),
        "active": by_status.get(RentalBooking.ACTIVE, 0),
        "completed": by_status.get(RentalBooking.COMPLETED, 0),
        "total_bookings": sum(by_status.values()),
        "earned": earned,
        "refunded_out": refunded_out,
        "net": _money(earned - refunded_out),
        "pending_refunds": pending_refunds,
        "product_count": len(product_rows),
        "pending_products": sum(
            1 for r in product_rows if r.approval_status == Product.PENDING
        ),
        "booked_days": busy_days,
        "products": product_rows,
        "recent": (
            db.session.query(RentalBooking)
            .join(Product, RentalBooking.product_id == Product.id)
            .filter(Product.seller_id == user.id)
            .order_by(RentalBooking.created_at.desc())
            .limit(5)
            .all()
        ),
    }


# ===========================================================================
# Admin dashboard
# ===========================================================================
def admin_dashboard() -> dict:
    """Platform health: users, listings in moderation, GMV, refund queue."""
    gmv = _money(
        db.session.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.status.in_([Payment.SUCCESS, Payment.REFUNDED]))
        .scalar()
    )
    refunded_total = _money(
        db.session.query(func.coalesce(func.sum(Refund.amount), 0))
        .filter(Refund.status == Refund.PROCESSED)
        .scalar()
    )

    booking_status_rows = (
        db.session.query(RentalBooking.status, func.count(RentalBooking.id))
        .group_by(RentalBooking.status)
        .all()
    )

    return {
        "user_count": User.query.filter_by(is_active=True).count(),
        "seller_count": _count_role("SELLER"),
        "product_count": Product.query.count(),
        "pending_products": Product.query.filter_by(
            approval_status=Product.PENDING
        )
        .order_by(Product.created_at.asc())
        .all(),
        "booking_count": RentalBooking.query.count(),
        "by_status": {s: c for s, c in booking_status_rows},
        "gmv": gmv,
        "refunded_total": refunded_total,
        "net_revenue": _money(gmv - refunded_total),
        "refund_queue": (
            Refund.query.filter_by(status=Refund.REQUESTED)
            .order_by(Refund.created_at.asc())
            .all()
        ),
        "recent_bookings": RentalBooking.query.order_by(
            RentalBooking.created_at.desc()
        )
        .limit(8)
        .all(),
        "newest_users": User.query.order_by(User.created_at.desc()).limit(5).all(),
    }


def _count_role(role_name: str) -> int:
    from app.models import Role

    return (
        db.session.query(func.count(User.id))
        .join(Role, User.role_id == Role.id)
        .filter(Role.name == role_name, User.is_active.is_(True))
        .scalar()
    )
