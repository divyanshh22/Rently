"""Phase 6 tests: payment verification (§7), refunds, dashboards,
admin moderation and RBAC around them."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.models import (
    Category,
    Payment,
    Product,
    Refund,
    RentalBooking,
    Role,
    User,
)
from app.services import auth_service, booking_service, payment_service, report_service
from app.services.payment_service import PaymentError
from tests.conftest import login

TODAY = date.today()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def category(app):
    cat = Category(name="Cameras", slug="cameras", icon="camera", is_active=True)
    db.session.add(cat)
    db.session.commit()
    return cat


@pytest.fixture()
def seller(app):
    return auth_service.create_user(
        username="seller1", email="s1@example.com", password="supersecret1",
        full_name="Seller One", role_name="SELLER",
    )


@pytest.fixture()
def renter(app):
    return auth_service.create_user(
        username="renter1", email="r1@example.com", password="supersecret1",
        full_name="Renter One", role_name="CUSTOMER",
    )


@pytest.fixture()
def admin(app):
    """ADMIN bypasses create_user's role guard — create directly.

    ensure_roles() seeds the roles table (the test DB starts empty), and
    set_password() writes a real scrypt hash so HTTP login() works.
    """
    auth_service.ensure_roles()
    admin = User(
        username="admin1", email="a@example.com",
        full_name="Admin One",
        role_id=Role.query.filter_by(name=Role.ADMIN).first().id,
        is_active=True,
    )
    admin.set_password("supersecret1")
    db.session.add(admin)
    db.session.commit()
    return admin


@pytest.fixture()
def product(app, seller, category):
    p = Product(
        seller_id=seller.id, category_id=category.id,
        title="Test Camera", slug="test-camera",
        description="A camera used by the Phase 6 test suite.",
        location="Berlin",
        daily_price=40, weekly_price=240, monthly_price=900,
        security_deposit=100, min_rental_days=1, max_rental_days=60,
        is_active=True, approval_status=Product.APPROVED,
    )
    db.session.add(p)
    db.session.commit()
    return p


def make_approved_booking(product, renter, days=5):
    b = booking_service.create_booking(
        renter, product,
        TODAY + timedelta(days=10), TODAY + timedelta(days=10 + days - 1),
    )
    booking_service.transition(b, "approve", product.seller)
    return b


# ===========================================================================
# 1. Gateway verification (§7: SUCCESS only after server-side verification)
# ===========================================================================
def test_gateway_response_verifies_when_untampered(app):
    resp = payment_service.gateway_charge(
        Decimal("425.00"), "4242424242424242", "RNT-TEST"
    )
    assert resp["status"] == "succeeded"
    # verification passes with the exact amount we asked for
    assert payment_service.verify_gateway_response(resp, Decimal("425.00")) == "succeeded"


def test_tampered_amount_fails_signature_check(app):
    resp = payment_service.gateway_charge(
        Decimal("425.00"), "4242424242424242", "RNT-TEST"
    )
    resp["amount"] = "0.01"          # attacker changes the amount...
    with pytest.raises(PaymentError, match="signature"):
        payment_service.verify_gateway_response(resp, Decimal("425.00"))


def test_tampered_status_fails_signature_check(app):
    resp = payment_service.gateway_charge(
        Decimal("10.00"), "4000000000000000", "RNT-TEST"
    )
    assert resp["status"] == "declined"
    resp["status"] = "succeeded"     # attacker flips a decline to a success
    with pytest.raises(PaymentError, match="signature"):
        payment_service.verify_gateway_response(resp, Decimal("10.00"))


def test_amount_mismatch_rejected_even_with_valid_signature(app):
    # Signed response for $10 arriving against a $425 order
    resp = payment_service.gateway_charge(
        Decimal("10.00"), "4242424242424242", "RNT-TEST"
    )
    with pytest.raises(PaymentError, match="amount"):
        payment_service.verify_gateway_response(resp, Decimal("425.00"))


def test_declined_card_reports_declined(app):
    resp = payment_service.gateway_charge(
        Decimal("425.00"), "4000000000000000", "RNT-TEST"
    )
    assert resp["status"] == "declined"
    assert payment_service.verify_gateway_response(resp, Decimal("425.00")) == "declined"


# ===========================================================================
# 2. Charging a booking
# ===========================================================================
def test_successful_charge_creates_rental_and_deposit_rows(app, product, renter):
    b = make_approved_booking(product, renter)
    rows = payment_service.charge_booking(b, renter, "4242424242424242")

    assert len(rows) == 2
    by_type = {r.payment_type: r for r in rows}
    assert by_type[Payment.RENTAL].status == Payment.SUCCESS
    assert by_type[Payment.DEPOSIT].status == Payment.SUCCESS
    assert by_type[Payment.DEPOSIT].amount == Decimal("100.00")
    # unique, related transaction refs (one authorization, two rows)
    assert by_type[Payment.RENTAL].transaction_ref
    assert by_type[Payment.DEPOSIT].transaction_ref.endswith("-DEP")
    assert by_type[Payment.RENTAL].paid_at is not None
    assert payment_service.is_paid(b)


def test_declined_card_records_failed_attempt(app, product, renter):
    b = make_approved_booking(product, renter)
    with pytest.raises(PaymentError, match="declined"):
        payment_service.charge_booking(b, renter, "4000000000000000")

    rows = payment_service.payments_for(b)
    assert rows and all(r.status == Payment.FAILED for r in rows)
    assert not payment_service.is_paid(b)

    # retry with a good card on the SAME rows (unique constraint holds)
    payment_service.charge_booking(b, renter, "4242424242424242")
    assert payment_service.is_paid(b)
    assert Payment.query.filter_by(booking_id=b.id).count() == 2


def test_double_charging_is_blocked(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    with pytest.raises(PaymentError, match="already been paid"):
        payment_service.charge_booking(b, renter, "4242424242424242")


def test_cannot_pay_unapproved_booking(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=20), TODAY + timedelta(days=24))
    with pytest.raises(PaymentError, match="approved"):
        payment_service.charge_booking(b, renter, "4242424242424242")
    assert Payment.query.count() == 0


def test_only_the_renter_can_pay(app, product, renter, seller):
    b = make_approved_booking(product, renter)
    with pytest.raises(PaymentError, match="renter"):
        payment_service.charge_booking(b, seller, "4242424242424242")


def test_invalid_card_shape_rejected(app, product, renter):
    b = make_approved_booking(product, renter)
    with pytest.raises(PaymentError, match="card number"):
        payment_service.charge_booking(b, renter, "123")
    assert not payment_service.is_paid(b)


def test_handover_requires_verified_payment(app, product, renter):
    b = make_approved_booking(product, renter)
    with pytest.raises(booking_service.BookingError, match="Payment must be received"):
        booking_service.transition(b, "activate", product.seller)
    assert b.status == RentalBooking.APPROVED

    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "activate", product.seller)
    assert b.status == RentalBooking.ACTIVE


# ===========================================================================
# 3. Refunds (cancel -> full, complete -> deposit)
# ===========================================================================
def test_cancelling_a_paid_booking_queues_full_refund(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter, reason="plans changed")

    refunds = [r for p in payment_service.payments_for(b) for r in p.refunds]
    assert len(refunds) == 2                      # rental + deposit
    assert all(r.status == Refund.REQUESTED for r in refunds)
    assert sum(r.amount for r in refunds) == b.total_amount
    # admin has not touched them yet
    assert all(r.processed_by is None for r in refunds)


def test_completing_queues_deposit_refund_only(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "activate", product.seller)
    booking_service.transition(b, "complete", product.seller)

    rows = {p.payment_type: p for p in payment_service.payments_for(b)}
    assert rows[Payment.RENTAL].refunds == []              # rental earned
    deposit_refunds = rows[Payment.DEPOSIT].refunds
    assert len(deposit_refunds) == 1
    assert deposit_refunds[0].amount == Decimal("100.00")


def test_cancelling_unpaid_booking_creates_no_refunds(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    booking_service.transition(b, "cancel", renter)
    assert Refund.query.count() == 0


def test_admin_processes_refund_and_payment_becomes_refunded(app, product, renter, admin):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)

    refunds = Refund.query.all()
    assert len(refunds) == 2
    for r in refunds:
        payment_service.process_refund(r, admin)
        assert r.status == Refund.PROCESSED
        assert r.processed_by == admin.id
        assert r.processed_at is not None

    # fully refunded payments flip to REFUNDED
    for p in payment_service.payments_for(b):
        assert p.status == Payment.REFUNDED


def test_admin_rejects_refund_and_amount_stays_refundable(app, product, renter, admin):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)

    rental_refund = Refund.query.join(Payment).filter(
        Payment.payment_type == Payment.RENTAL
    ).first()
    payment_service.reject_refund(rental_refund, admin)
    assert rental_refund.status == Refund.REJECTED

    # rejected rows don't consume the refundable balance
    rental_payment = rental_refund.payment
    assert payment_service.refundable_remaining(rental_payment) == rental_payment.amount
    # and payment stays SUCCESS (money not returned)
    assert rental_payment.status == Payment.SUCCESS


def test_refund_cannot_exceed_refundable_amount(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    rental = payment_service.payment_for(b, Payment.RENTAL)
    with pytest.raises(PaymentError, match="exceeds"):
        payment_service.queue_refund(rental, rental.amount + 1, "too much")


def test_refund_cannot_be_processed_twice(app, product, renter, admin):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)
    refund = Refund.query.first()

    payment_service.process_refund(refund, admin)
    with pytest.raises(PaymentError, match="already been handled"):
        payment_service.process_refund(refund, admin)


# ===========================================================================
# 4. HTTP: payment routes
# ===========================================================================
def test_checkout_page_requires_login(client, product, renter):
    b = make_approved_booking(product, renter)
    resp = client.get(f"/payments/{b.reference}")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_checkout_page_shows_amount_and_form(client, product, renter):
    b = make_approved_booking(product, renter)
    login(client, "r1@example.com", "supersecret1")
    resp = client.get(f"/payments/{b.reference}")
    assert resp.status_code == 200
    assert b"Complete your payment" in resp.data
    assert b"card_number" in resp.data
    # total = 5 days x $40 = 200 + 100 deposit
    assert b"300.00" in resp.data


def test_owner_gets_read_only_view_not_the_card_form(client, product, renter, seller):
    b = make_approved_booking(product, renter)
    login(client, "s1@example.com", "supersecret1")
    resp = client.get(f"/payments/{b.reference}")
    assert resp.status_code == 200
    assert b"Waiting for the renter to pay" in resp.data
    assert b"card_number" not in resp.data


def test_stranger_cannot_open_checkout(client, product, renter):
    b = make_approved_booking(product, renter)
    auth_service.create_user(
        username="nosy", email="n@example.com", password="supersecret1",
        full_name="Nosy", role_name="CUSTOMER",
    )
    login(client, "n@example.com", "supersecret1")
    assert client.get(f"/payments/{b.reference}").status_code == 403


def test_pay_route_records_verified_payment(client, product, renter):
    b = make_approved_booking(product, renter)
    login(client, "r1@example.com", "supersecret1")
    resp = client.post(
        f"/payments/{b.reference}/pay",
        data={"card_number": "4242424242424242"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Payment confirmed" in resp.data
    db.session.refresh(b)
    assert payment_service.is_paid(b)


def test_pay_route_shows_decline_without_faking_success(client, product, renter):
    b = make_approved_booking(product, renter)
    login(client, "r1@example.com", "supersecret1")
    resp = client.post(
        f"/payments/{b.reference}/pay",
        data={"card_number": "4000000000000000"},
        follow_redirects=True,
    )
    assert b"declined" in resp.data
    db.session.refresh(b)
    assert not payment_service.is_paid(b)


def test_pay_route_rejects_bad_card_shape(client, product, renter):
    b = make_approved_booking(product, renter)
    login(client, "r1@example.com", "supersecret1")
    resp = client.post(
        f"/payments/{b.reference}/pay",
        data={"card_number": "abc"},
        follow_redirects=True,
    )
    assert b"Please check the card details" in resp.data
    assert Payment.query.filter_by(status=Payment.SUCCESS).count() == 0


def test_pending_booking_payment_redirects(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "r1@example.com", "supersecret1")
    resp = client.get(f"/payments/{b.reference}", follow_redirects=False)
    # bounced back to the booking page; the flash explains why
    assert resp.status_code == 302
    assert f"/bookings/{b.reference}" in resp.headers["Location"]


# ===========================================================================
# 5. Dashboards: content + RBAC
# ===========================================================================
def test_customer_dashboard_requires_login(client):
    assert client.get("/dashboard/").status_code == 302


def test_customer_dashboard_shows_own_stats(client, app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "r1@example.com", "supersecret1")
    resp = client.get("/dashboard/")
    assert resp.status_code == 200
    assert b"Hi Renter" in resp.data
    assert b.reference.encode() in resp.data
    assert b"Active rentals" in resp.data


def test_customer_dashboard_is_isolated_per_user(client, app, product, renter):
    other = auth_service.create_user(
        username="other", email="o@example.com", password="supersecret1",
        full_name="Other User", role_name="CUSTOMER",
    )
    booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "o@example.com", "supersecret1")
    resp = client.get("/dashboard/")
    # other user sees no bookings of the renter
    assert b"RNT-" not in resp.data
    assert b"No bookings yet" in resp.data


def test_seller_dashboard_shows_earnings_and_requests(client, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")

    login(client, "s1@example.com", "supersecret1")
    resp = client.get("/seller/")
    assert resp.status_code == 200
    assert b"Net earnings" in resp.data
    assert b"300.00" in resp.data          # gross received
    assert b"Test Camera" in resp.data


def test_seller_dashboard_denied_to_customers(client, renter):
    login(client, "r1@example.com", "supersecret1")
    assert client.get("/seller/").status_code == 403


def test_admin_dashboard_denied_to_seller_and_customer(client, seller, renter):
    login(client, "s1@example.com", "supersecret1")
    assert client.get("/admin/").status_code == 403
    login(client, "r1@example.com", "supersecret1")
    assert client.get("/admin/").status_code == 403


def test_admin_dashboard_shows_queues(client, admin, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)   # -> refund queue

    # a PENDING product waits in moderation
    pending = Product(
        seller_id=product.seller_id, category_id=product.category_id,
        title="Pending Drone", slug="pending-drone",
        description="Awaiting review.", location="Berlin",
        daily_price=50, security_deposit=0,
        is_active=True, approval_status=Product.PENDING,
    )
    db.session.add(pending)
    db.session.commit()

    login(client, "a@example.com", "supersecret1")
    resp = client.get("/admin/")
    assert resp.status_code == 200
    assert b"Pending Drone" in resp.data
    assert b"Refund queue" in resp.data
    assert b"Process" in resp.data


# ===========================================================================
# 6. Admin moderation + refund actions (HTTP)
# ===========================================================================
def _pending_product(seller, category, title="Gopro Hero", slug="gopro-hero"):
    p = Product(
        seller_id=seller.id, category_id=category.id,
        title=title, slug=slug, description="New listing.",
        location="Berlin", daily_price=30, security_deposit=50,
        is_active=True, approval_status=Product.PENDING,
    )
    db.session.add(p)
    db.session.commit()
    return p


def test_admin_approves_product(client, seller, category, admin):
    p = _pending_product(seller, category)
    login(client, "a@example.com", "supersecret1")
    resp = client.post(f"/admin/products/{p.id}/approve", follow_redirects=True)
    assert resp.status_code == 200
    assert b"now live" in resp.data
    db.session.refresh(p)
    assert p.approval_status == Product.APPROVED


def test_admin_rejects_product(client, seller, category, admin):
    p = _pending_product(seller, category, "Bad Listing", "bad-listing")
    login(client, "a@example.com", "supersecret1")
    client.post(f"/admin/products/{p.id}/reject", follow_redirects=True)
    db.session.refresh(p)
    assert p.approval_status == Product.REJECTED


def test_seller_cannot_approve_products(client, seller, category):
    p = _pending_product(seller, category)
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(f"/admin/products/{p.id}/approve")
    assert resp.status_code == 403
    db.session.refresh(p)
    assert p.approval_status == Product.PENDING


def test_admin_processes_refund_via_http(client, product, renter, admin):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)

    login(client, "a@example.com", "supersecret1")
    refund = Refund.query.first()
    resp = client.post(f"/admin/refunds/{refund.id}/process", follow_redirects=True)
    assert resp.status_code == 200
    assert b"processed" in resp.data.lower()
    db.session.refresh(refund)
    assert refund.status == Refund.PROCESSED


def test_non_admin_cannot_touch_refunds(client, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)

    login(client, "r1@example.com", "supersecret1")
    refund = Refund.query.first()
    assert client.post(f"/admin/refunds/{refund.id}/process").status_code == 403
    db.session.refresh(refund)
    assert refund.status == Refund.REQUESTED


# ===========================================================================
# 7. report_service unit checks
# ===========================================================================
def test_customer_report_counts_and_spends(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")

    stats = report_service.customer_dashboard(renter)
    assert stats["upcoming"] == 1
    assert stats["total_bookings"] == 1
    assert stats["spent"] == Decimal("300.00")
    assert stats["refunded"] == Decimal("0.00")


def test_seller_report_net_earnings(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "cancel", renter)

    stats = report_service.seller_dashboard(product.seller)
    # gross counted, refunds still REQUESTED (not processed) -> net unchanged
    assert stats["earned"] == Decimal("300.00")
    assert stats["pending_refunds"] == 2
    assert stats["net"] == Decimal("300.00")


def test_admin_report_gmv(app, product, renter):
    b = make_approved_booking(product, renter)
    payment_service.charge_booking(b, renter, "4242424242424242")

    stats = report_service.admin_dashboard()
    assert stats["gmv"] == Decimal("300.00")
    assert stats["booking_count"] == 1
    assert stats["product_count"] >= 1
