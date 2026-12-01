"""Payment capture, verification and refunds — PHASE1_PLAN §7.

Rules enforced here:
  1. A payment is SUCCESS **only after server-side verification** of the
     gateway response (signature + amount). The browser never decides.
  2. `transaction_ref` is UNIQUE and (booking_id, payment_type) is UNIQUE —
     double-charging the same booking is rejected by the database itself.
  3. Refunds are rows with their own lifecycle (REQUESTED -> PROCESSED /
     REJECTED); a payment only becomes REFUNDED once processed refunds
     cover its full amount.

Money model: one checkout authorization is recorded as up to TWO payment
rows — RENTAL (rental price + extra charges) and DEPOSIT (refundable
security deposit) — so each part can be refunded independently later
(deposit is returned after COMPLETED; everything is returned after a
CANCELLATION).

SIMULATED GATEWAY
-----------------
This project has no external payment provider (local-only stack), so
`gateway_charge()` stands in for a real one (Stripe, PayPal, ...).
Everything *around* it — the signed response, the verification gate, the
idempotency keys, decline handling — is the real integration code:
to go live, replace `gateway_charge()` with the provider's API call and
verify their webhook signature the same way.
"""
import hmac
import re
import secrets
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Payment, Refund, RentalBooking
from app.models.mixins import utcnow
from app.utils.currency import format_inr


class PaymentError(Exception):
    """A payment problem that is safe to show to the user."""


def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _sign(payload: str) -> str:
    """HMAC-SHA256 signature — the shared secret lives server-side only.

    Uses Flask's SECRET_KEY, the same mechanism real gateways use to sign
    webhooks: the client never sees the key, so it cannot forge a response.
    """
    import hashlib

    from flask import current_app

    secret = current_app.config["SECRET_KEY"].encode()
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()


# ===========================================================================
# 1. The (simulated) payment gateway
# ===========================================================================
def gateway_charge(amount: Decimal, card_number: str, merchant_ref: str) -> dict:
    """Charge a card at the simulated gateway.

    Returns a SIGNED response dict exactly like a real provider would
    deliver via webhook/redirect:

        {"transaction_ref", "amount", "status", "signature"}

    Test-card conventions (mirroring Stripe's test cards):
        ...4242  -> succeeds
        ...0000  -> declined by the issuer
    """
    digits = re.sub(r"\D", "", card_number or "")
    if not 12 <= len(digits) <= 19:
        raise PaymentError("That card number doesn't look valid.")

    status = "declined" if digits.endswith("0000") else "succeeded"
    ref = "ch_" + secrets.token_hex(8)
    amount_str = f"{_money(amount):.2f}"

    payload = f"{ref}|{amount_str}|{status}"
    return {
        "transaction_ref": ref,
        "amount": amount_str,
        "status": status,
        "signature": _sign(payload),
    }


def verify_gateway_response(response: dict, expected_amount: Decimal) -> str:
    """Server-side verification gate (§7: never fake success).

    Checks, in order:
      1. signature  — recomputed HMAC must match (tamper-proof),
      2. amount     — must equal what WE asked the gateway to charge,
      3. returns the verified status ("succeeded" / "declined").

    Raises PaymentError if anything does not verify. An unverifiable
    response is discarded entirely — nothing is recorded.
    """
    try:
        payload = f"{response['transaction_ref']}|{response['amount']}|{response['status']}"
    except (KeyError, TypeError):
        raise PaymentError("The gateway response could not be read.")

    if not hmac.compare_digest(_sign(payload), response.get("signature", "")):
        raise PaymentError("Gateway response failed signature verification.")

    if Decimal(response["amount"]) != _money(expected_amount):
        raise PaymentError("Gateway amount does not match the order — payment rejected.")

    if response["status"] not in ("succeeded", "declined"):
        raise PaymentError("Gateway returned an unknown status.")

    return response["status"]


# ===========================================================================
# 2. Reading payment state
# ===========================================================================
def payments_for(booking: RentalBooking) -> list[Payment]:
    """All payment rows for a booking (RENTAL + DEPOSIT)."""
    return (
        Payment.query.filter_by(booking_id=booking.id)
        .order_by(Payment.payment_type)
        .all()
    )


def payment_for(booking: RentalBooking, payment_type: str = Payment.RENTAL):
    return Payment.query.filter_by(
        booking_id=booking.id, payment_type=payment_type
    ).first()


def is_paid(booking: RentalBooking) -> bool:
    """True when every expected payment row exists and is SUCCESS.

    Means "money is currently held" — used to gate hand-over (activate).
    """
    rows = payments_for(booking)
    if not rows:
        return False
    expected = 2 if booking.security_deposit and booking.security_deposit > 0 else 1
    return len(rows) >= expected and all(p.status == Payment.SUCCESS for p in rows)


def was_paid(booking: RentalBooking) -> bool:
    """True when the booking was charged in full at some point (rows are
    SUCCESS **or** already REFUNDED).

    Display-only: a COMPLETED booking whose deposit was returned still
    deserves its receipt, while a refunded payment must never re-open the
    hand-over gate (that stays is_paid's job).
    """
    rows = payments_for(booking)
    if not rows:
        return False
    expected = 2 if booking.security_deposit and booking.security_deposit > 0 else 1
    return len(rows) >= expected and all(
        p.status in (Payment.SUCCESS, Payment.REFUNDED) for p in rows
    )


def refundable_remaining(payment: Payment) -> Decimal:
    """Amount still refundable: total minus non-rejected refund rows."""
    used = sum(
        (r.amount for r in payment.refunds if r.status != Refund.REJECTED),
        Decimal("0.00"),
    )
    return _money(payment.amount) - _money(used)


# ===========================================================================
# 3. Charging a booking
# ===========================================================================
def _split_amounts(booking: RentalBooking) -> list[tuple[str, Decimal]]:
    """[(type, amount)] — rental part first, deposit part only if > 0."""
    rental = _money(booking.rental_price) + _money(booking.additional_charges)
    parts = [(Payment.RENTAL, rental)]
    deposit = _money(booking.security_deposit)
    if deposit > 0:
        parts.append((Payment.DEPOSIT, deposit))
    return parts


def _ensure_pending(booking: RentalBooking, payer) -> list[Payment]:
    """Get-or-create PENDING rows for this checkout (commits).

    The UNIQUE(booking_id, payment_type) constraint makes this the
    database-level guard against charging one booking twice: a concurrent
    second checkout hits IntegrityError here.
    """
    rows = []
    try:
        for pay_type, amount in _split_amounts(booking):
            row = payment_for(booking, pay_type)
            if row is None:
                row = Payment(
                    booking_id=booking.id,
                    payer_id=payer.id,
                    amount=amount,
                    payment_type=pay_type,
                    method="CARD",
                    status=Payment.PENDING,
                )
                db.session.add(row)
            elif row.status in (Payment.SUCCESS, Payment.REFUNDED):
                raise PaymentError("This booking has already been paid.")
            else:
                # retrying a previous PENDING/FAILED attempt
                row.amount = amount
                row.method = "CARD"
                row.status = Payment.PENDING
            rows.append(row)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise PaymentError("This booking has already been charged.")
    except PaymentError:
        db.session.rollback()
        raise
    return rows


def charge_booking(booking: RentalBooking, payer, card_number: str) -> list[Payment]:
    """Charge the renter for an APPROVED booking.

    Flow (each step guarded):
      0. booking must be APPROVED and payer must be its renter
      1. upsert PENDING rows            (DB blocks double-charging)
      2. call the gateway                (external boundary)
      3. verify signature + amount       (server-side, §7)
      4. declined  -> rows FAILED, raise a safe message
         succeeded -> rows SUCCESS + paid_at, single commit
    """
    if booking.status != RentalBooking.APPROVED:
        raise PaymentError("Payment is only available for approved bookings.")
    if payer.id != booking.renter_id:
        raise PaymentError("Only the renter can pay for this booking.")
    if is_paid(booking):
        raise PaymentError("This booking has already been paid.")

    total = _money(sum((a for _, a in _split_amounts(booking)), Decimal("0.00")))
    if total != _money(booking.total_amount):
        # Snapshot integrity check — should never fire; if it does, the
        # booking rows disagree with their own totals: refuse to charge.
        raise PaymentError("Booking totals are inconsistent — payment refused.")

    rows = _ensure_pending(booking, payer)

    # --- external boundary: real I/O would happen here -------------------
    response = gateway_charge(total, card_number, booking.reference)

    try:
        status = verify_gateway_response(response, total)
    except PaymentError:
        # Unverifiable response: keep the PENDING rows (retryable),
        # record nothing about the suspicious attempt.
        db.session.rollback()
        raise

    if status != "succeeded":
        base_ref = response["transaction_ref"]
        for row in rows:
            row.status = Payment.FAILED
            # Same related-ref scheme as the success path: transaction_ref
            # is UNIQUE, so both rows must differ.
            row.transaction_ref = (
                base_ref
                if row.payment_type == Payment.RENTAL
                else f"{base_ref}-DEP"
            )
        db.session.commit()
        raise PaymentError(
            "Your card was declined — try a different card."
        )

    # --- genuine, verified success ---------------------------------------
    base_ref = response["transaction_ref"]
    paid_at = utcnow()
    for row in rows:
        row.status = Payment.SUCCESS
        # One gateway authorization, two ledger rows: related unique refs.
        row.transaction_ref = (
            base_ref if row.payment_type == Payment.RENTAL else f"{base_ref}-DEP"
        )
        row.paid_at = paid_at
    db.session.commit()
    return rows


# ===========================================================================
# 4. Refunds
# ===========================================================================
def queue_refund(payment: Payment, amount, reason: str) -> Refund:
    """Add a REQUESTED refund row to the session — caller commits.

    Used inside booking_service.transition() so the status change and the
    refund request land in ONE transaction. processed_by stays NULL until
    an admin actually handles the request.
    """
    amount = _money(amount)
    if amount <= 0:
        raise PaymentError("Refund amount must be positive.")
    if payment.status not in (Payment.SUCCESS, Payment.REFUNDED):
        raise PaymentError("Only successful payments can be refunded.")

    remaining = refundable_remaining(payment)
    if amount > remaining:
        raise PaymentError(
            f"Refund exceeds the refundable amount ({format_inr(remaining)})."
        )

    refund = Refund(
        payment_id=payment.id,
        booking_id=payment.booking_id,
        amount=amount,
        status=Refund.REQUESTED,
        reason=(reason or "").strip() or None,
    )
    db.session.add(refund)
    db.session.flush()
    return refund


def auto_refund_booking(
    booking: RentalBooking, reason: str, *, deposit_only: bool = False
) -> list[Refund]:
    """Queue refunds for every SUCCESS payment of a booking.

    Called by booking_service.transition():
      - CANCELLED -> full amount back (rental + deposit), deposit_only=False
      - COMPLETED -> deposit only (rental earned),      deposit_only=True
    Rows are flushed, NOT committed — the caller owns the transaction.
    """
    refunds = []
    for payment in payments_for(booking):
        if payment.status != Payment.SUCCESS:
            continue
        if deposit_only and payment.payment_type != Payment.DEPOSIT:
            continue
        remaining = refundable_remaining(payment)
        if remaining > 0:
            refunds.append(queue_refund(payment, remaining, reason))
    return refunds


def process_refund(refund: Refund, admin) -> Refund:
    """Admin approves the payout: refund -> PROCESSED, payment -> REFUNDED
    once processed refunds cover its full amount."""
    if refund.status != Refund.REQUESTED:
        raise PaymentError("This refund has already been handled.")

    refund.status = Refund.PROCESSED
    refund.processed_by = admin.id
    refund.processed_at = utcnow()

    payment = refund.payment
    processed = sum(
        (r.amount for r in payment.refunds if r.status == Refund.PROCESSED),
        Decimal("0.00"),
    )
    if _money(processed) >= _money(payment.amount):
        payment.status = Payment.REFUNDED

    db.session.commit()
    return refund


def reject_refund(refund: Refund, admin) -> Refund:
    """Admin denies the payout: refund -> REJECTED (amount becomes
    refundable again for a future request)."""
    if refund.status != Refund.REQUESTED:
        raise PaymentError("This refund has already been handled.")

    refund.status = Refund.REJECTED
    refund.processed_by = admin.id
    refund.processed_at = utcnow()
    db.session.commit()
    return refund
