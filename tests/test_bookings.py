"""Booking workflow: quote -> create -> lifecycle -> permissions -> cancel."""
from datetime import date, timedelta

from tests.conftest import approve, login, make_booking, pay


def _d(days: int) -> date:
    return date.today() + timedelta(days=days)


def _iso(d: date) -> str:
    return d.isoformat()


# --------------------------------------------------------------------------
# Quote (step 1)
# --------------------------------------------------------------------------
def test_quote_requires_login(client):
    resp = client.get("/bookings/quote", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_quote_without_dates_redirects(renter_client):
    resp = renter_client.get("/bookings/quote", follow_redirects=False)
    assert resp.status_code == 302


def test_quote_renders_price(renter_client):
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(32))}"
    )
    assert resp.status_code == 200
    assert b"3" in resp.data  # 3 rental days shown


def test_quote_rejects_past_start(renter_client, products):
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(-5))}&end_date={_iso(_d(-2))}",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"cannot start in the past" in resp.data


def test_quote_rejects_end_before_start(renter_client):
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(20))}",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"on or after" in resp.data


def test_quote_rejects_below_minimum_rental(renter_client, products):
    """sony-a7-iii-kit has min_rental_days = 2."""
    resp = renter_client.get(
        "/bookings/quote?product_slug=sony-a7-iii-kit"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(30))}",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Minimum rental" in resp.data


def test_quote_rejects_above_maximum_rental(renter_client):
    """macbook-pro-14 has max_rental_days = 30."""
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(70))}",
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Maximum rental" in resp.data


def test_quote_rejects_own_product(renter_client, users, products):
    """seller1 must not rent their own listing."""
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(32))}",
        follow_redirects=True,
    )
    # renter1 is not the owner, so this specific check needs a seller
    client = renter_client.application.test_client()
    login(client, "seller1@rently.test")
    resp = client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(32))}",
        follow_redirects=True,
    )
    assert b"cannot rent your own product" in resp.data


def test_quote_404_for_unapproved_product(renter_client, app, products):
    from app.extensions import db

    products["macbook-pro-14"].approval_status = "PENDING"
    db.session.commit()
    resp = renter_client.get(
        "/bookings/quote?product_slug=macbook-pro-14"
        f"&start_date={_iso(_d(30))}&end_date={_iso(_d(32))}"
    )
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# Create (step 2)
# --------------------------------------------------------------------------
def test_create_booking_requires_login(client):
    resp = client.post(
        "/bookings/",
        data={"product_id": "1", "start_date": _iso(_d(30)),
              "end_date": _iso(_d(32))},
    )
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_create_booking_via_form(renter_client, app, products, users):
    from app.extensions import db
    from app.models import BookingStatusHistory, RentalBooking

    resp = renter_client.post(
        "/bookings/",
        data={"product_id": str(products["macbook-pro-14"].id),
              "start_date": _iso(_d(30)), "end_date": _iso(_d(32))},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    booking = RentalBooking.query.filter_by(renter_id=users["renter1"].id).first()
    assert booking is not None
    assert booking.status == RentalBooking.PENDING
    assert booking.total_amount > 0
    # audit trail row written
    assert BookingStatusHistory.query.filter_by(
        booking_id=booking.id, new_status=RentalBooking.PENDING
    ).count() == 1


def test_create_booking_rejects_duplicate_dates(renter_client, app, users, products):
    """The calendar must never hold two blocking bookings for one range."""
    make_booking(users["renter1"], products["macbook-pro-14"],
                 _d(40), _d(42))
    resp = renter_client.post(
        "/bookings/",
        data={"product_id": str(products["macbook-pro-14"].id),
              "start_date": _iso(_d(41)), "end_date": _iso(_d(43))},
        follow_redirects=True,
    )
    assert b"just booked by someone else" in resp.data


def test_create_booking_allows_adjacent_dates(renter_client, app, users, products):
    from app.models import RentalBooking

    make_booking(users["renter1"], products["macbook-pro-14"],
                 _d(40), _d(42))
    resp = renter_client.post(
        "/bookings/",
        data={"product_id": str(products["macbook-pro-14"].id),
              "start_date": _iso(_d(43)), "end_date": _iso(_d(44))},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert RentalBooking.query.count() == 2


def test_non_numeric_product_id_returns_404_not_500(renter_client):
    """Hidden form field must not explode with an unhandled ValueError."""
    resp = renter_client.post(
        "/bookings/",
        data={"product_id": "not-a-number", "start_date": _iso(_d(30)),
              "end_date": _iso(_d(32))},
        follow_redirects=False,
    )
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# Service-level rules
# --------------------------------------------------------------------------
def test_service_blocks_own_product(users, products):
    from app.services.booking_service import BookingError

    try:
        make_booking(users["seller1"], products["macbook-pro-14"],
                     _d(30), _d(32))
    except BookingError as exc:
        assert "own product" in str(exc)
    else:
        raise AssertionError("seller was allowed to rent their own product")


def test_service_blocks_unapproved_product(users, products, app):
    from app.extensions import db
    from app.services.booking_service import BookingError

    products["macbook-pro-14"].approval_status = "PENDING"
    db.session.commit()
    try:
        make_booking(users["renter1"], products["macbook-pro-14"],
                     _d(30), _d(32))
    except BookingError as exc:
        assert "not available" in str(exc)
    else:
        raise AssertionError("pending product was bookable")


def test_service_blocks_past_start(users, products):
    from app.services.booking_service import BookingError

    try:
        make_booking(users["renter1"], products["macbook-pro-14"],
                     _d(-3), _d(-1))
    except BookingError as exc:
        assert "past" in str(exc)
    else:
        raise AssertionError("past booking accepted")


def test_rejected_booking_frees_the_calendar(users, products):
    from app.models import RentalBooking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(50), _d(52))
    # reject straight from PENDING (APPROVED bookings can only be
    # cancelled or activated — never rejected)
    booking_service_reject = _transition(booking, "reject", users["seller1"],
                                         reason="not available")
    assert booking_service_reject.status == RentalBooking.REJECTED
    # the range can be booked again
    again = make_booking(users["renter2"], products["macbook-pro-14"],
                         _d(50), _d(52))
    assert again.id != booking.id


def _transition(booking, action, actor, reason=None):
    from app.services import booking_service

    return booking_service.transition(booking, action, actor, reason=reason)


# --------------------------------------------------------------------------
# Lifecycle & invalid transitions
# --------------------------------------------------------------------------
def test_complete_before_payment_is_rejected(app, users, products):
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    approve(booking, users["seller1"])
    try:
        _transition(booking, "activate", users["seller1"])
    except BookingError as exc:
        assert "Payment must be received" in str(exc)
    else:
        raise AssertionError("activated without payment")


def test_invalid_transition_complete_from_pending(app, users, products):
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    try:
        _transition(booking, "complete", users["seller1"])
    except BookingError as exc:
        assert "cannot go from" in str(exc)
    else:
        raise AssertionError("PENDING -> COMPLETED was allowed")


def test_cannot_approve_twice(app, users, products):
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    approve(booking, users["seller1"])
    try:
        approve(booking, users["seller1"])
    except BookingError:
        pass
    else:
        raise AssertionError("double approval allowed")


def test_renter_cannot_approve(app, users, products):
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    try:
        approve(booking, users["renter1"])
    except BookingError as exc:
        assert "owner" in str(exc)
    else:
        raise AssertionError("renter approved their own booking")


def test_unknown_action_is_rejected(app, users, products):
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    try:
        _transition(booking, "explode", users["seller1"])
    except BookingError:
        pass
    else:
        raise AssertionError("unknown action accepted")


def test_full_lifecycle_happy_path(app, users, products):
    from app.models import Payment, RentalBooking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(60), _d(62))
    approve(booking, users["seller1"])
    pay(booking, users["renter1"])
    _transition(booking, "activate", users["seller1"])
    _transition(booking, "complete", users["seller1"])
    assert booking.status == RentalBooking.COMPLETED
    # deposit refund queued when the rental completes
    from app.models import Refund

    assert Refund.query.filter_by(booking_id=booking.id).count() >= 1
    assert Payment.query.filter_by(
        booking_id=booking.id, status=Payment.SUCCESS
    ).count() >= 1


# --------------------------------------------------------------------------
# Visibility & permissions
# --------------------------------------------------------------------------
def test_booking_detail_requires_login(client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = client.get(f"/bookings/{booking.reference}", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_booking_detail_unknown_reference_404(renter_client, users, products):
    assert renter_client.get("/bookings/RNT-DOESNOTEXIST").status_code == 404


def test_booking_detail_other_user_is_403(renter_client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    client = renter_client.application.test_client()
    login(client, "renter2@rently.test")
    assert client.get(f"/bookings/{booking.reference}").status_code == 403


def test_booking_detail_owner_sees_it(seller_client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = seller_client.get(f"/bookings/{booking.reference}")
    assert resp.status_code == 200
    assert booking.reference.encode() in resp.data


def test_my_bookings_shows_only_own(renter_client, users, products):
    mine = make_booking(users["renter1"], products["macbook-pro-14"],
                        _d(30), _d(32))
    theirs = make_booking(users["renter2"], products["sony-a7-iii-kit"],
                          _d(30), _d(32))
    resp = renter_client.get("/bookings/")
    assert resp.status_code == 200
    assert mine.reference.encode() in resp.data
    assert theirs.reference.encode() not in resp.data


def test_my_bookings_status_filter(renter_client, users, products):
    make_booking(users["renter1"], products["macbook-pro-14"], _d(30), _d(32))
    resp = renter_client.get("/bookings/?status=PENDING")
    assert resp.status_code == 200
    resp2 = renter_client.get("/bookings/?status=NOT_A_STATUS")
    assert resp2.status_code == 200


# --------------------------------------------------------------------------
# Cancel
# --------------------------------------------------------------------------
def test_cancel_requires_login(client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = client.post(f"/bookings/{booking.reference}/cancel")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers.get("Location", "")


def test_renter_can_cancel_pending(renter_client, users, products):
    from app.models import RentalBooking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = renter_client.post(
        f"/bookings/{booking.reference}/cancel",
        data={"reason": "changed my mind"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert booking.status == RentalBooking.CANCELLED


def test_unrelated_user_cannot_cancel(renter_client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    client = renter_client.application.test_client()
    login(client, "renter2@rently.test")
    resp = client.post(f"/bookings/{booking.reference}/cancel")
    assert resp.status_code == 403


def test_completed_booking_cannot_be_cancelled(app, users, products):
    from app.models import RentalBooking
    from app.services.booking_service import BookingError

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(60), _d(62))
    approve(booking, users["seller1"])
    pay(booking, users["renter1"])
    _transition(booking, "activate", users["seller1"])
    _transition(booking, "complete", users["seller1"])

    try:
        _transition(booking, "cancel", users["renter1"])
    except BookingError:
        pass
    else:
        raise AssertionError("COMPLETED booking was cancelled")
    assert booking.status == RentalBooking.COMPLETED


def test_overlong_cancel_reason_is_rejected(renter_client, users, products):
    """CancelBookingForm limits reason to 255 chars — the route must
    honour it (regression for BUG-03: the form was never validated)."""
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = renter_client.post(
        f"/bookings/{booking.reference}/cancel",
        data={"reason": "x" * 500},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    from app.models import RentalBooking

    assert booking.status == RentalBooking.PENDING, (
        "a 500-char reason must not be accepted"
    )


# --------------------------------------------------------------------------
# Seller decisions (HTTP)
# --------------------------------------------------------------------------
def test_seller_can_approve(seller_client, users, products):
    from app.models import RentalBooking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = seller_client.post(
        f"/seller/bookings/{booking.id}/approve", follow_redirects=False
    )
    assert resp.status_code == 302
    assert booking.status == RentalBooking.APPROVED


def test_reject_without_reason_is_refused(seller_client, users, products):
    from app.models import RentalBooking

    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = seller_client.post(
        f"/seller/bookings/{booking.id}/reject",
        data={"reason": ""},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert booking.status == RentalBooking.PENDING


def test_customer_cannot_decide_booking(renter_client, users, products):
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    resp = renter_client.post(
        f"/seller/bookings/{booking.id}/approve", follow_redirects=False
    )
    assert resp.status_code == 403


def test_seller_cannot_decide_other_sellers_booking(seller_client, users, products):
    """seller2 must not approve a booking on seller1's product."""
    booking = make_booking(users["renter1"], products["macbook-pro-14"],
                           _d(30), _d(32))
    client = seller_client.application.test_client()
    login(client, "seller2@rently.test")
    resp = client.post(f"/seller/bookings/{booking.id}/approve")
    assert resp.status_code == 403
