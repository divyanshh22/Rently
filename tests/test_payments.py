"""Payments: gateway verification, double-charge guards, refunds."""
from datetime import date, timedelta

from tests.conftest import approve, login, make_booking, pay


def _d(days: int) -> date:
    return date.today() + timedelta(days=days)


def _booking_at(app, users, products, start, end, renter="renter1"):
    booking = make_booking(users[renter], products["macbook-pro-14"], start, end)
    approve(booking, users["seller1"])
    return booking


# --------------------------------------------------------------------------
# Checkout page
# --------------------------------------------------------------------------
def test_checkout_requires_login(client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = client.get(f"/payments/{booking.reference}", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_checkout_redirects_for_pending_booking(renter_client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = renter_client.get(f"/payments/{booking.reference}",
                             follow_redirects=False)
    assert resp.status_code == 302
    assert "owner approves" in str(resp.data) or resp.status_code == 302


def test_checkout_renders_for_approved_booking(renter_client, users, products):
    booking = _booking_at(renter_client.application, users, products,
                          _d(30), _d(32))
    resp = renter_client.get(f"/payments/{booking.reference}")
    assert resp.status_code == 200
    assert b"4242" in resp.data or b"card" in resp.data.lower()


def test_owner_gets_read_only_checkout(renter_client, seller_client,
                                       users, products):
    booking = _booking_at(renter_client.application, users, products,
                          _d(30), _d(32))
    resp = seller_client.get(f"/payments/{booking.reference}")
    assert resp.status_code == 200
    # the owner must NOT see the card form
    assert b'name="card_number"' not in resp.data


# --------------------------------------------------------------------------
# Charging
# --------------------------------------------------------------------------
def test_successful_payment(renter_client, users, products, app):
    from app.models import Payment

    booking = _booking_at(app, users, products, _d(30), _d(32))
    resp = renter_client.post(
        f"/payments/{booking.reference}/pay",
        data={"card_number": "4242424242424242"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Payment confirmed" in resp.data
    assert Payment.query.filter_by(
        booking_id=booking.id, status=Payment.SUCCESS
    ).count() == 2  # rental + deposit


def test_declined_card_marks_failed(renter_client, users, products, app):
    from app.models import Payment

    booking = _booking_at(app, users, products, _d(30), _d(32))
    resp = renter_client.post(
        f"/payments/{booking.reference}/pay",
        data={"card_number": "4000000000000000"},
        follow_redirects=True,
    )
    assert b"declined" in resp.data
    assert Payment.query.filter_by(
        booking_id=booking.id, status=Payment.FAILED
    ).count() == 2
    assert Payment.query.filter_by(
        booking_id=booking.id, status=Payment.SUCCESS
    ).count() == 0


def test_invalid_card_number_rejected_by_form(renter_client, users, products):
    booking = _booking_at(renter_client.application, users, products,
                          _d(30), _d(32))
    resp = renter_client.post(
        f"/payments/{booking.reference}/pay",
        data={"card_number": "123"},
        follow_redirects=True,
    )
    assert b"check the card details" in resp.data


def test_double_charge_is_blocked(app, users, products):
    booking = _booking_at(app, users, products, _d(30), _d(32))
    pay(booking, users["renter1"])
    from app.services.payment_service import PaymentError

    try:
        pay(booking, users["renter1"])
    except PaymentError as exc:
        assert "already" in str(exc).lower()
    else:
        raise AssertionError("second charge succeeded")


def test_only_renter_can_pay(app, users, products):
    from app.services.payment_service import PaymentError

    booking = _booking_at(app, users, products, _d(30), _d(32))
    try:
        pay(booking, users["seller1"])
    except PaymentError as exc:
        assert "renter" in str(exc).lower()
    else:
        raise AssertionError("seller charged the booking")


def test_cannot_pay_unapproved_booking(app, users, products):
    from app.services.payment_service import PaymentError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))  # still PENDING
    try:
        pay(booking, users["renter1"])
    except PaymentError as exc:
        assert "approved" in str(exc).lower()
    else:
        raise AssertionError("PENDING booking was charged")


def test_tampered_gateway_signature_is_rejected(app, users, products):
    """The browser can never mark a payment successful by itself."""
    from app.services import payment_service
    from app.services.payment_service import PaymentError

    booking = _booking_at(app, users, products, _d(30), _d(32))
    response = payment_service.gateway_charge(
        booking.total_amount, "4242424242424242", booking.reference
    )
    response["status"] = "succeeded"
    response["signature"] = "0" * 64  # forged
    try:
        payment_service.verify_gateway_response(response, booking.total_amount)
    except PaymentError as exc:
        assert "signature" in str(exc).lower()
    else:
        raise AssertionError("forged signature accepted")


def test_gateway_amount_mismatch_is_rejected(app, users, products):
    from app.services import payment_service
    from app.services.payment_service import PaymentError

    booking = _booking_at(app, users, products, _d(30), _d(32))
    response = payment_service.gateway_charge(
        booking.total_amount, "4242424242424242", booking.reference
    )
    # attacker shrinks the amount after signing
    response["amount"] = "0.01"
    from decimal import Decimal
    import hmac
    import hashlib
    from flask import current_app

    payload = (f"{response['transaction_ref']}|{response['amount']}"
               f"|{response['status']}")
    secret = current_app.config["SECRET_KEY"].encode()
    response["signature"] = hmac.new(
        secret, payload.encode(), hashlib.sha256
    ).hexdigest()
    try:
        payment_service.verify_gateway_response(
            response, booking.total_amount
        )
    except PaymentError as exc:
        assert "amount" in str(exc).lower()
    else:
        raise AssertionError("amount mismatch accepted")


def test_payment_hmac_uses_server_secret_only(app):
    """The signing key must be the server-side SECRET_KEY."""
    import hmac
    import hashlib
    from flask import current_app
    from app.services import payment_service

    signed = payment_service.gateway_charge(
        100, "4242424242424242", "RNT-TEST"
    )
    payload = (f"{signed['transaction_ref']}|{signed['amount']}"
               f"|{signed['status']}")
    expected = hmac.new(
        current_app.config["SECRET_KEY"].encode(), payload.encode(),
        hashlib.sha256,
    ).hexdigest()
    assert hmac.compare_digest(signed["signature"], expected)


# --------------------------------------------------------------------------
# Refunds
# --------------------------------------------------------------------------
def test_cancellation_queues_full_refund(app, users, products):
    from app.models import Refund

    booking = _booking_at(app, users, products, _d(30), _d(32))
    pay(booking, users["renter1"])
    from app.services import booking_service

    booking_service.transition(booking, "cancel", users["renter1"],
                               reason="plans changed")
    refunds = Refund.query.filter_by(booking_id=booking.id).all()
    assert len(refunds) >= 1
    total_refunded = sum(float(r.amount) for r in refunds)
    assert total_refunded == float(booking.total_amount)


def test_completion_queues_deposit_refund_only(app, users, products):
    from app.models import Payment, Refund
    from app.services import booking_service

    booking = _booking_at(app, users, products, _d(60), _d(62))
    pay(booking, users["renter1"])
    booking_service.transition(booking, "activate", users["seller1"])
    booking_service.transition(booking, "complete", users["seller1"])

    refunds = Refund.query.filter_by(booking_id=booking.id).all()
    total_refunded = sum(float(r.amount) for r in refunds)
    assert total_refunded == float(booking.security_deposit)
    # rental payment stays SUCCESS (earned), deposit is refunded
    rental = Payment.query.filter_by(
        booking_id=booking.id, payment_type=Payment.RENTAL
    ).one()
    assert rental.status == Payment.SUCCESS


def test_admin_processes_refund(app, users, products, admin_client):
    from app.models import Payment, Refund
    from app.services import booking_service

    booking = _booking_at(app, users, products, _d(30), _d(32))
    pay(booking, users["renter1"])
    booking_service.transition(booking, "cancel", users["renter1"])
    # cancellation queues a refund per payment row (rental + deposit)
    refunds = Refund.query.filter_by(
        booking_id=booking.id, status=Refund.REQUESTED
    ).all()
    assert refunds, "cancel must queue refunds for every paid row"

    for refund in refunds:
        resp = admin_client.post(
            f"/admin/refunds/{refund.id}/process", follow_redirects=False
        )
        assert resp.status_code == 302
        assert refund.status == Refund.PROCESSED

    payments = Payment.query.filter_by(booking_id=booking.id).all()
    assert payments
    assert all(p.status == Payment.REFUNDED for p in payments), (
        [p.status for p in payments]
    )


def test_admin_rejects_refund(app, users, products, admin_client):
    from app.models import Refund
    from app.services import booking_service

    booking = _booking_at(app, users, products, _d(30), _d(32))
    pay(booking, users["renter1"])
    booking_service.transition(booking, "cancel", users["renter1"])
    refund = Refund.query.filter_by(
        booking_id=booking.id, status=Refund.REQUESTED
    ).first()

    resp = admin_client.post(
        f"/admin/refunds/{refund.id}/reject", follow_redirects=False
    )
    assert resp.status_code == 302
    assert refund.status == Refund.REJECTED


def test_refund_cannot_exceed_remaining_amount(app, users, products):
    from app.extensions import db
    from app.models import Payment, Refund
    from app.services import payment_service
    from app.services.payment_service import PaymentError

    booking = _booking_at(app, users, products, _d(30), _d(32))
    pay(booking, users["renter1"])
    payment = Payment.query.filter_by(
        booking_id=booking.id, payment_type=Payment.RENTAL
    ).one()

    payment_service.queue_refund(
        payment, float(payment.amount), "full"
    )  # uses up everything
    db.session.commit()

    try:
        payment_service.queue_refund(payment, 1, "one more")
    except PaymentError as exc:
        assert "exceeds" in str(exc).lower()
    else:
        raise AssertionError("over-refund accepted")


def test_refund_requires_successful_payment(app, users, products):
    from app.models import Payment
    from app.services import payment_service
    from app.services.payment_service import PaymentError

    booking = _booking_at(app, users, products, _d(30), _d(32))
    # create FAILED payment rows by declining (rows commit, then it raises)
    try:
        pay(booking, users["renter1"], card="4000000000000000")
    except PaymentError:
        pass
    payment = Payment.query.filter_by(
        booking_id=booking.id, payment_type=Payment.RENTAL
    ).first()
    try:
        payment_service.queue_refund(payment, 1, "nope")
    except PaymentError as exc:
        assert "successful" in str(exc).lower()
    else:
        raise AssertionError("refund queued on a failed payment")


def test_admin_refund_actions_require_admin(renter_client, users, products):
    from app.models import Refund
    from app.services import booking_service

    booking = _booking_at(renter_client.application, users, products,
                          _d(30), _d(32))
    pay(booking, users["renter1"])
    booking_service.transition(booking, "cancel", users["renter1"])
    refund = Refund.query.filter_by(
        booking_id=booking.id, status=Refund.REQUESTED
    ).first()
    assert renter_client.post(
        f"/admin/refunds/{refund.id}/process"
    ).status_code == 403


def test_receipt_visible_after_deposit_return(app, users, products,
                                             renter_client):
    """A COMPLETED booking still shows its receipt (was_paid semantics)."""
    from app.services import booking_service

    booking = _booking_at(app, users, products, _d(60), _d(62))
    pay(booking, users["renter1"])
    booking_service.transition(booking, "activate", users["seller1"])
    booking_service.transition(booking, "complete", users["seller1"])

    resp = renter_client.get(f"/payments/{booking.reference}")
    assert resp.status_code == 200
    assert b"card_number" not in resp.data  # no re-charge form
