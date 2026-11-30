"""Wishlist (saved products) — Phase 7.

Rules:
- one row per (user, product) — the UNIQUE constraint is the final guard,
  the service just turns a double-click into an idempotent toggle;
- only visible listings can be saved (a hidden/rejected product 404s);
- every function is safe for anonymous users (empty set / False).
"""
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Product, User, Wishlist


class WishlistError(Exception):
    """A wishlist problem that is safe to show to the user."""


def wished_ids(user: User | None) -> set[int]:
    """All product ids saved by this user — one query, used to paint
    hearts on listing grids without an N+1."""
    if user is None or not user.is_authenticated:
        return set()
    rows = (
        db.session.query(Wishlist.product_id)
        .filter(Wishlist.user_id == user.id)
        .all()
    )
    return {product_id for (product_id,) in rows}


def is_wished(user: User | None, product: Product) -> bool:
    if user is None or not user.is_authenticated:
        return False
    return (
        Wishlist.query.filter_by(user_id=user.id, product_id=product.id)
        .first()
        is not None
    )


def toggle(user: User, product: Product) -> bool:
    """Save or unsave a product. Returns True when it is now saved.

    Idempotent: clicking twice ends in the same state. The database
    UNIQUE(user_id, product_id) makes a concurrent double-submit safe —
    the loser's IntegrityError just means "already saved".
    """
    existing = Wishlist.query.filter_by(
        user_id=user.id, product_id=product.id
    ).first()
    if existing is not None:
        db.session.delete(existing)
        db.session.commit()
        return False

    db.session.add(Wishlist(user_id=user.id, product_id=product.id))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return True  # someone (a parallel click) saved it first
    return True


def items_for(user: User) -> list[Wishlist]:
    """Saved rows newest-first; hidden/rejected products are filtered out
    so the page never links to a 404."""
    rows = (
        Wishlist.query.filter_by(user_id=user.id)
        .order_by(Wishlist.created_at.desc())
        .all()
    )
    return [
        row
        for row in rows
        if row.product is not None
        and row.product.approval_status == Product.APPROVED
        and row.product.is_active
    ]
