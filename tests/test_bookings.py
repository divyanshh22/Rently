"""Phase 5 tests: pricing math, availability/overlap, booking lifecycle,
double-booking prevention, permissions and the audit trail."""
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import (
    BookingStatusHistory,
    Category,
    Product,
    ProductBlockedDate,
    RentalBooking,
    User,
)
from app.services import (
    availability_service,
    auth_service,
    booking_service,
    payment_service,
    pricing_service,
)
from app.services.booking_service import BookingError
from tests.conftest import login

TODAY = date.today()
FUTURE = TODAY + timedelta(days=30)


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
def stranger(app):
    return auth_service.create_user(
        username="stranger", email="x@example.com", password="supersecret1",
        full_name="Stranger", role_name="CUSTOMER",
    )


@pytest.fixture()
def product(app, seller, category):
    p = Product(
        seller_id=seller.id, category_id=category.id,
        title="Test Camera", slug="test-camera",
        description="A camera used by the booking test suite.",
        location="Berlin",
        daily_price=40, weekly_price=240, monthly_price=900,
        security_deposit=100, min_rental_days=1, max_rental_days=60,
        is_active=True, approval_status=Product.APPROVED,
    )
    db.session.add(p)
    db.session.commit()
    return p


def make_booking(product, renter, start, end, status=RentalBooking.PENDING, **kw):
    days = (end - start).days + 1
    b = RentalBooking(
        reference=f"RNT-TEST{RentalBooking.query.count():04d}",
        product_id=product.id, renter_id=renter.id,
        start_date=start, end_date=end, rental_days=days,
        daily_rate=product.daily_price,
        weekly_rate=product.weekly_price,
        monthly_rate=product.monthly_price,
        rental_price=days * 40, security_deposit=product.security_deposit,
        additional_charges=0, total_amount=days * 40 + 100,
        status=status, **kw,
    )
    db.session.add(b)
    db.session.commit()
    return b


# ===========================================================================
# 1. pricing_service (pure function)
# ===========================================================================
def test_quote_splits_into_months_weeks_days():
    # 45 days = 1 month (30) + 15 left -> 2 weeks (14) + 1 day
    q = pricing_service.quote(
        daily=40, weekly=240, monthly=900,
        start=date(2027, 1, 1), end=date(2027, 2, 14),
        deposit=100,
    )
    assert (q.months, q.weeks, q.remaining_days) == (1, 2, 1)
    assert q.days == 45
    assert q.rental_price == 900 + 2 * 240 + 1 * 40      # 1420
    assert q.total_amount == q.rental_price + 100         # + deposit


def test_quote_uses_daily_when_no_weekly_monthly():
    q = pricing_service.quote(
        daily=40, weekly=None, monthly=None,
        start=date(2027, 1, 1), end=date(2027, 1, 10),
    )
    assert (q.months, q.weeks, q.remaining_days) == (0, 0, 10)
    assert q.rental_price == 400


def test_quote_skips_monthly_tier_without_monthly_rate():
    # 10 days with weekly but no monthly: 1 week + 3 days
    q = pricing_service.quote(
        daily=40, weekly=240, monthly=None,
        start=date(2027, 1, 1), end=date(2027, 1, 10),
    )
    assert (q.months, q.weeks, q.remaining_days) == (0, 1, 3)
    assert q.rental_price == 240 + 120


def test_quote_single_day_is_one_day():
    q = pricing_service.quote(
        daily=40, weekly=240, monthly=900,
        start=date(2027, 1, 1), end=date(2027, 1, 1),
    )
    assert q.days == 1
    assert q.rental_price == 40


def test_quote_rejects_backwards_range():
    with pytest.raises(ValueError):
        pricing_service.quote(
            daily=40, weekly=None, monthly=None,
            start=date(2027, 1, 10), end=date(2027, 1, 1),
        )


# ===========================================================================
# 2. availability_service (overlap logic)
# ===========================================================================
def test_overlapping_ranges_detected(app, product, renter):
    make_booking(product, renter, TODAY + timedelta(days=10),
                 TODAY + timedelta(days=14))
    # starts during the existing booking
    assert availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=13), TODAY + timedelta(days=20))
    # fully contains the existing booking
    assert availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=5), TODAY + timedelta(days=20))
    # touches only the day before -> free
    assert not availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=5), TODAY + timedelta(days=9))
    # touches only the day after -> free
    assert not availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=15), TODAY + timedelta(days=20))


def test_rejected_and_cancelled_do_not_block(app, product, renter):
    make_booking(product, renter, TODAY + timedelta(days=10),
                 TODAY + timedelta(days=14), status=RentalBooking.REJECTED)
    make_booking(product, renter, TODAY + timedelta(days=20),
                 TODAY + timedelta(days=24), status=RentalBooking.CANCELLED)
    assert not availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    assert not availability_service.overlapping_bookings(
        product.id, TODAY + timedelta(days=20), TODAY + timedelta(days=24))


def test_blocked_dates_block(app, product):
    db.session.add(ProductBlockedDate(
        product_id=product.id, blocked_date=TODAY + timedelta(days=5),
        reason="maintenance"))
    db.session.commit()
    err = availability_service.conflict_error(
        product.id, TODAY + timedelta(days=1), TODAY + timedelta(days=9))
    assert err and "blocked" in err
    # range that avoids the blocked day is fine
    assert availability_service.conflict_error(
        product.id, TODAY + timedelta(days=6), TODAY + timedelta(days=9)) is None


def test_is_bookable_requires_approved_and_active(app, product):
    assert availability_service.is_bookable(product)
    product.is_active = False
    db.session.commit()
    assert not availability_service.is_bookable(product)
    product.is_active = True
    product.approval_status = Product.PENDING
    db.session.commit()
    assert not availability_service.is_bookable(product)


# ===========================================================================
# 3. create_booking (validation + double-booking prevention)
# ===========================================================================
def test_create_booking_happy_path(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=19))
    assert b.status == RentalBooking.PENDING
    assert b.rental_days == 10
    assert b.reference.startswith("RNT-")
    # prices snapshotted from the product at creation time
    assert float(b.daily_rate) == 40.0
    assert float(b.total_amount) == float(b.rental_price) + 100
    # audit trail written
    assert len(b.status_history) == 1
    assert b.status_history[0].new_status == RentalBooking.PENDING
    assert b.status_history[0].changed_by == renter.id


def test_cannot_rent_own_product(app, product, seller):
    with pytest.raises(BookingError, match="own product"):
        booking_service.create_booking(
            seller, product, TODAY + timedelta(days=5), TODAY + timedelta(days=6))


def test_cannot_book_unapproved_product(app, product, renter):
    product.approval_status = Product.PENDING
    db.session.commit()
    with pytest.raises(BookingError, match="not available"):
        booking_service.create_booking(
            renter, product, TODAY + timedelta(days=5), TODAY + timedelta(days=6))


def test_cannot_book_past_dates(app, product, renter):
    with pytest.raises(BookingError, match="past"):
        booking_service.create_booking(
            renter, product, TODAY - timedelta(days=3), TODAY + timedelta(days=2))


def test_min_and_max_rental_enforced(app, product, renter):
    with pytest.raises(BookingError, match="Maximum"):
        booking_service.create_booking(
            renter, product, TODAY + timedelta(days=1), TODAY + timedelta(days=61))
    # product.min_rental_days == 1, so a same-day booking is fine
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=70), TODAY + timedelta(days=70))
    assert b.rental_days == 1


def test_double_booking_same_range_rejected(app, product, renter, stranger):
    start, end = TODAY + timedelta(days=10), TODAY + timedelta(days=14)
    booking_service.create_booking(renter, product, start, end)
    with pytest.raises(BookingError, match="just booked"):
        booking_service.create_booking(stranger, product, start, end)


def test_double_booking_partial_overlap_rejected(app, product, renter, stranger):
    booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    # renter2 starts 2 days before the first booking ends -> overlap
    with pytest.raises(BookingError, match="just booked"):
        booking_service.create_booking(
            stranger, product, TODAY + timedelta(days=12), TODAY + timedelta(days=20))


def test_double_booking_after_rejection_is_allowed(app, product, renter, stranger):
    start, end = TODAY + timedelta(days=10), TODAY + timedelta(days=14)
    first = booking_service.create_booking(renter, product, start, end)
    booking_service.transition(first, "reject", product.seller, reason="dates changed")
    second = booking_service.create_booking(stranger, product, start, end)
    assert second.status == RentalBooking.PENDING


# ===========================================================================
# 4. Status lifecycle + permissions + audit trail
# ===========================================================================
def test_full_happy_path_lifecycle(app, product, renter):
    owner = product.seller
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))

    booking_service.transition(b, "approve", owner)
    assert b.status == RentalBooking.APPROVED
    # hand-over requires a verified payment (Phase 6 rule)
    with pytest.raises(BookingError, match="Payment must be received"):
        booking_service.transition(b, "activate", owner)
    payment_service.charge_booking(b, renter, "4242424242424242")
    booking_service.transition(b, "activate", owner)
    assert b.status == RentalBooking.ACTIVE
    booking_service.transition(b, "complete", owner)
    assert b.status == RentalBooking.COMPLETED

    # one history row per transition (incl. creation)
    statuses = [h.new_status for h in b.status_history]
    assert statuses == ["PENDING", "APPROVED", "ACTIVE", "COMPLETED"]
    # every row records who did it
    assert all(h.changed_by is not None for h in b.status_history)
    # completion queued the deposit refund (rental was earned)
    refunds = [r for p in payment_service.payments_for(b) for r in p.refunds]
    assert len(refunds) == 1
    assert refunds[0].status == "REQUESTED"
    assert float(refunds[0].amount) == float(b.security_deposit)


def test_renter_can_cancel_pending(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    booking_service.transition(b, "cancel", renter, reason="plans changed")
    assert b.status == RentalBooking.CANCELLED
    assert b.cancel_reason == "plans changed"
    assert b.status_history[-1].old_status == RentalBooking.PENDING


def test_renter_cannot_approve(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    with pytest.raises(BookingError, match="owner"):
        booking_service.transition(b, "approve", renter)


def test_stranger_cannot_touch_someone_elses_booking(app, product, renter, stranger):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    with pytest.raises(BookingError):
        booking_service.transition(b, "approve", stranger)
    with pytest.raises(BookingError):
        booking_service.transition(b, "cancel", stranger)


def test_cancel_shared_by_renter_and_owner(app, product, renter):
    """Either side may back out of a booking that hasn't started."""
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    booking_service.transition(b, "cancel", product.seller, reason="not available")
    assert b.status == RentalBooking.CANCELLED
    assert b.cancel_reason == "not available"

    # and the renter can cancel their own PENDING booking too
    b2 = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=20), TODAY + timedelta(days=24))
    booking_service.transition(b2, "cancel", renter, reason="plans changed")
    assert b2.status == RentalBooking.CANCELLED


def test_stranger_cannot_cancel(app, product, renter, stranger):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    with pytest.raises(BookingError, match="renter or the owner"):
        booking_service.transition(b, "cancel", stranger)


def test_illegal_transition_rejected(app, product, renter):
    owner = product.seller
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    # PENDING -> ACTIVE skips approval
    with pytest.raises(BookingError, match="cannot go from PENDING to ACTIVATE"):
        booking_service.transition(b, "activate", owner)
    # PENDING -> COMPLETED is impossible too
    with pytest.raises(BookingError):
        booking_service.transition(b, "complete", owner)
    # terminal states are frozen
    booking_service.transition(b, "reject", owner, reason="no")
    with pytest.raises(BookingError):
        booking_service.transition(b, "approve", owner)
    with pytest.raises(BookingError):
        booking_service.transition(b, "cancel", renter)


def test_reject_requires_reason_from_form_but_service_accepts_none(app, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    booking_service.transition(b, "reject", product.seller, reason=None)
    assert b.status == RentalBooking.REJECTED
    assert b.reject_reason is None


def test_approve_rechecks_calendar(app, product, renter, stranger):
    """If blocked dates appear while PENDING, approval must fail."""
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    db.session.add(ProductBlockedDate(
        product_id=product.id, blocked_date=TODAY + timedelta(days=12),
        reason="owner trip"))
    db.session.commit()
    with pytest.raises(BookingError, match="blocked"):
        booking_service.transition(b, "approve", product.seller)


def test_admin_can_act_on_any_booking(app, product, renter):
    # ADMIN accounts bypass create_user's self-registration guard on purpose
    from app.models import Role

    admin = User(
        username="admin1", email="a@example.com",
        password_hash="x", full_name="Admin",
        role_id=Role.query.filter_by(name=Role.ADMIN).first().id,
        is_active=True,
    )
    db.session.add(admin)
    db.session.commit()
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    booking_service.transition(b, "approve", admin)
    assert b.status == RentalBooking.APPROVED


# ===========================================================================
# 5. get_booking (visibility)
# ===========================================================================
def test_booking_visibility(app, client, product, renter, stranger):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))

    # renter sees it
    assert booking_service.get_booking(b.reference, renter) is b
    # product owner sees it
    assert booking_service.get_booking(b.reference, product.seller) is b
    # a stranger gets 403 (404 checked below for unknown refs)
    from werkzeug.exceptions import HTTPException
    with pytest.raises(HTTPException) as exc:
        booking_service.get_booking(b.reference, stranger)
    assert exc.value.code == 403
    # unknown reference -> 404
    with pytest.raises(HTTPException) as exc:
        booking_service.get_booking("RNT-NOPE", renter)
    assert exc.value.code == 404


# ===========================================================================
# 6. HTTP routes
# ===========================================================================
def test_quote_page_requires_login(client):
    resp = client.get(
        "/bookings/quote?product_slug=test-camera"
        "&start_date=2027-01-01&end_date=2027-01-05")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]


def test_quote_page_recomputes_price_server_side(client, product, renter):
    login(client, "r1@example.com", "supersecret1")
    start = (TODAY + timedelta(days=10)).isoformat()
    end = (TODAY + timedelta(days=19)).isoformat()   # 10 days: 1 week + 3 days
    resp = client.get(
        f"/bookings/quote?product_slug=test-camera&start_date={start}&end_date={end}")
    assert resp.status_code == 200
    # per-tier lines: 1 week x 240 = 240.00, 3 days x 40 = 120.00
    assert b"240.00" in resp.data
    assert b"120.00" in resp.data
    # total: 360 rental + 100 deposit = 460.00
    assert b"460.00" in resp.data


def test_quote_page_missing_dates_redirects(client, product, renter):
    login(client, "r1@example.com", "supersecret1")
    resp = client.get("/bookings/quote?product_slug=test-camera")
    assert resp.status_code == 302


def test_create_booking_via_http(client, product, renter):
    login(client, "r1@example.com", "supersecret1")
    start = (TODAY + timedelta(days=10)).isoformat()
    end = (TODAY + timedelta(days=14)).isoformat()
    resp = client.post("/bookings/", data={
        "product_id": product.id, "start_date": start, "end_date": end,
    }, follow_redirects=False)
    assert resp.status_code == 302
    assert "/bookings/RNT-" in resp.headers["Location"]
    assert RentalBooking.query.count() == 1


def test_owner_cannot_book_via_http(client, product, seller):
    login(client, "s1@example.com", "supersecret1")
    start = (TODAY + timedelta(days=10)).isoformat()
    end = (TODAY + timedelta(days=14)).isoformat()
    resp = client.post("/bookings/", data={
        "product_id": product.id, "start_date": start, "end_date": end,
    }, follow_redirects=True)
    assert b"own product" in resp.data
    assert RentalBooking.query.count() == 0


def test_my_bookings_list_shows_only_own(client, product, renter, stranger):
    booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "r1@example.com", "supersecret1")
    resp = client.get("/bookings/")
    assert resp.status_code == 200
    assert b"RNT-" in resp.data

    # a different renter sees nothing
    login(client, "x@example.com", "supersecret1")
    resp = client.get("/bookings/")
    assert b"No bookings yet" in resp.data


def test_booking_detail_access_control(client, product, renter, stranger):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    url = f"/bookings/{b.reference}"

    login(client, "r1@example.com", "supersecret1")
    assert client.get(url).status_code == 200

    login(client, "x@example.com", "supersecret1")
    assert client.get(url).status_code == 403

    # anonymous -> redirect to login
    client.post("/auth/logout")
    assert client.get(url).status_code == 302


def test_renter_cancel_route(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "r1@example.com", "supersecret1")
    resp = client.post(f"/bookings/{b.reference}/cancel",
                       data={"reason": "found something else"})
    assert resp.status_code == 302
    db.session.refresh(b)
    assert b.status == RentalBooking.CANCELLED
    assert b.cancel_reason == "found something else"


def test_owner_cancel_via_renter_route_allowed(client, product, renter):
    """The owner may also cancel (shared action), but a stranger may not."""
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(f"/bookings/{b.reference}/cancel",
                       data={"reason": "product broke"}, follow_redirects=True)
    assert b"cancelled" in resp.data.lower()
    db.session.refresh(b)
    assert b.status == RentalBooking.CANCELLED


# ===========================================================================
# 7. Seller decision routes
# ===========================================================================
def test_seller_bookings_page_requires_seller(client, renter):
    login(client, "r1@example.com", "supersecret1")
    assert client.get("/seller/bookings").status_code == 403


def test_seller_approve_via_http(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s1@example.com", "supersecret1")

    resp = client.get("/seller/bookings")
    assert resp.status_code == 200
    assert b.reference.encode() in resp.data

    resp = client.post(f"/seller/bookings/{b.id}/approve", follow_redirects=True)
    assert resp.status_code == 200
    db.session.refresh(b)
    assert b.status == RentalBooking.APPROVED


def test_seller_reject_requires_reason(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s1@example.com", "supersecret1")

    # missing reason -> validation error, status unchanged
    client.post(f"/seller/bookings/{b.id}/reject", follow_redirects=True)
    db.session.refresh(b)
    assert b.status == RentalBooking.PENDING

    # with reason -> rejected
    client.post(f"/seller/bookings/{b.id}/reject",
                data={"reason": "already booked"}, follow_redirects=True)
    db.session.refresh(b)
    assert b.status == RentalBooking.REJECTED
    assert b.reject_reason == "already booked"


def test_other_seller_cannot_decide(client, product, renter):
    other = auth_service.create_user(
        username="seller2", email="s2@example.com", password="supersecret1",
        full_name="Seller Two", role_name="SELLER")
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s2@example.com", "supersecret1")
    resp = client.post(f"/seller/bookings/{b.id}/approve")
    assert resp.status_code == 403
    db.session.refresh(b)
    assert b.status == RentalBooking.PENDING


def test_activate_then_complete_flow(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s1@example.com", "supersecret1")
    client.post(f"/seller/bookings/{b.id}/approve", follow_redirects=True)

    # without payment the hand-over is refused
    client.post(f"/seller/bookings/{b.id}/activate", follow_redirects=True)
    db.session.refresh(b)
    assert b.status == RentalBooking.APPROVED

    payment_service.charge_booking(b, renter, "4242424242424242")
    client.post(f"/seller/bookings/{b.id}/activate", follow_redirects=True)
    db.session.refresh(b)
    assert b.status == RentalBooking.ACTIVE

    # jumping straight to complete from PENDING is impossible; from ACTIVE it works
    client.post(f"/seller/bookings/{b.id}/complete", follow_redirects=True)
    db.session.refresh(b)
    assert b.status == RentalBooking.COMPLETED


def test_unknown_action_rejected(client, product, renter):
    b = booking_service.create_booking(
        renter, product, TODAY + timedelta(days=10), TODAY + timedelta(days=14))
    login(client, "s1@example.com", "supersecret1")
    resp = client.post(f"/seller/bookings/{b.id}/explode", follow_redirects=True)
    assert resp.status_code == 200        # flashed error, no crash
    db.session.refresh(b)
    assert b.status == RentalBooking.PENDING
