"""Pure pricing math and calendar-availability rules (no HTTP)."""
from datetime import date, timedelta

from app.services import availability_service, pricing_service
from app.services.product_service import _slugify, _validate_prices


def _d(days: int) -> date:
    return date.today() + timedelta(days=days)


# --------------------------------------------------------------------------
# Pricing
# --------------------------------------------------------------------------
def test_single_day_quote():
    q = pricing_service.quote(daily=45, weekly=None, monthly=None,
                              start=_d(0), end=_d(0), deposit=100)
    assert q.days == 1
    assert q.rental_price == 45
    assert q.security_deposit == 100
    assert q.total_amount == 145


def test_seven_days_uses_weekly_rate():
    q = pricing_service.quote(daily=45, weekly=280, monthly=950,
                              start=_d(0), end=_d(6), deposit=0)
    assert q.days == 7
    assert q.rental_price == 280  # 1 week, not 7 * 45


def test_thirty_days_uses_monthly_rate():
    q = pricing_service.quote(daily=45, weekly=280, monthly=950,
                              start=_d(0), end=_d(29), deposit=0)
    assert q.days == 30
    assert q.rental_price == 950


def test_mixed_month_week_day_quote():
    # 45 days = 1 month (30) + 2 weeks (14) + 1 remaining day
    q = pricing_service.quote(daily=45, weekly=280, monthly=950,
                              start=_d(0), end=_d(44), deposit=0)
    assert q.days == 45
    assert q.rental_price == 950 + 2 * 280 + 45


def test_missing_weekly_rate_falls_back_to_daily():
    """No weekly rate => 7 daily charges (no accidental discount)."""
    q = pricing_service.quote(daily=45, weekly=None, monthly=None,
                              start=_d(0), end=_d(6), deposit=0)
    assert q.rental_price == 7 * 45


def test_end_before_start_raises():
    try:
        pricing_service.quote(daily=45, weekly=None, monthly=None,
                              start=_d(5), end=_d(1))
    except ValueError as exc:
        assert "on or after" in str(exc)
    else:
        raise AssertionError("invalid range accepted")


def test_none_dates_raise():
    try:
        pricing_service.quote(daily=45, weekly=None, monthly=None,
                              start=None, end=None)
    except ValueError:
        pass
    else:
        raise AssertionError("None dates accepted")


def test_decimal_money_is_rounded_half_up():
    q = pricing_service.quote(daily="10.005", weekly=None, monthly=None,
                              start=_d(0), end=_d(0))
    assert str(q.rental_price) == "10.01"


def test_zero_daily_price_yields_zero_rental():
    q = pricing_service.quote(daily=0, weekly=None, monthly=None,
                              start=_d(0), end=_d(0))
    assert q.rental_price == 0
    assert q.total_amount == 0


def test_quote_line_items_add_up():
    q = pricing_service.quote(daily=45, weekly=280, monthly=950,
                              start=_d(0), end=_d(44), deposit=200,
                              additional_charges=50)
    assert sum(amount for _, amount in q.lines) == q.rental_price
    assert q.total_amount == q.rental_price + q.security_deposit + q.additional_charges


# --------------------------------------------------------------------------
# Price validation rules
# --------------------------------------------------------------------------
def test_validate_rejects_non_numeric_daily():
    try:
        _validate_prices("abc", None, None)
    except ValueError as exc:
        assert "number" in str(exc)
    else:
        raise AssertionError("non-numeric daily price accepted")


def test_validate_rejects_zero_daily():
    try:
        _validate_prices(0, None, None)
    except ValueError:
        pass
    else:
        raise AssertionError("zero daily price accepted")


def test_validate_rejects_weekly_not_cheaper_than_7_daily():
    try:
        _validate_prices(10, 70, None)
    except ValueError as exc:
        assert "Weekly" in str(exc)
    else:
        raise AssertionError("weekly == 7 daily accepted")


def test_validate_rejects_monthly_not_cheaper_than_4_weekly():
    try:
        _validate_prices(10, 60, 240)  # 4 * 60 = 240
    except ValueError as exc:
        assert "Monthly" in str(exc)
    else:
        raise AssertionError("monthly == 4 weekly accepted")


def test_validate_accepts_reasonable_discounts():
    _validate_prices(10, 60, 200)  # must not raise


def test_slugify_basic():
    assert _slugify("MacBook Pro 14-inch (M3)") == "macbook-pro-14-inch-m3"
    assert _slugify("!!!") == "listing"


# --------------------------------------------------------------------------
# Availability / overlap
# --------------------------------------------------------------------------
def test_product_service_is_bookable_signature(app, users, products):
    """Regression: product_service.is_bookable passed start/end to
    availability_service.is_bookable (which takes only the product) —
    any caller hit a TypeError."""
    from app.extensions import db
    from app.models import ProductBlockedDate
    from app.services import product_service

    p = products["macbook-pro-14"]
    assert product_service.is_bookable(p, _d(30), _d(32)) is True

    db.session.add(ProductBlockedDate(
        product_id=p.id, blocked_date=_d(31), reason="service",
    ))
    db.session.commit()
    assert product_service.is_bookable(p, _d(30), _d(32)) is False

    ProductBlockedDate.query.delete()
    p.approval_status = "PENDING"
    db.session.commit()
    assert product_service.is_bookable(p, _d(30), _d(32)) is False


def test_blocking_statuses_block():
    assert availability_service.is_bookable.__doc__  # sanity
    from app.models import RentalBooking

    assert set(RentalBooking.BLOCKING_STATUSES) == {
        "PENDING", "APPROVED", "ACTIVE"
    }


def test_completed_booking_does_not_block(app, users, products):
    booking = make = None
    from tests.conftest import approve, make_booking, pay
    from app.services import booking_service

    b = make_booking(users["renter1"], products["macbook-pro-14"],
                     _d(30), _d(32))
    approve(b, users["seller1"])
    pay(b, users["renter1"])
    booking_service.transition(b, "activate", users["seller1"])
    booking_service.transition(b, "complete", users["seller1"])

    assert availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(30), _d(32)
    ) is None


def test_pending_booking_blocks(app, users, products):
    from tests.conftest import make_booking

    make_booking(users["renter1"], products["macbook-pro-14"], _d(30), _d(32))
    conflict = availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(31), _d(33)
    )
    assert conflict is not None


def test_adjacent_ranges_do_not_conflict(app, users, products):
    from tests.conftest import make_booking

    make_booking(users["renter1"], products["macbook-pro-14"], _d(30), _d(32))
    assert availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(33), _d(35)
    ) is None


def test_single_day_overlap_conflicts(app, users, products):
    from tests.conftest import make_booking

    make_booking(users["renter1"], products["macbook-pro-14"], _d(30), _d(32))
    assert availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(32), _d(32)
    ) is not None


def test_blocked_dates_block(app, users, products):
    from app.extensions import db
    from app.models import ProductBlockedDate

    db.session.add(ProductBlockedDate(
        product_id=products["macbook-pro-14"].id, blocked_date=_d(40),
        reason="service",
    ))
    db.session.commit()
    conflict = availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(39), _d(41)
    )
    assert conflict is not None
    assert "blocked" in conflict


def test_exclude_booking_allows_self_recheck(app, users, products):
    from tests.conftest import make_booking

    b = make_booking(users["renter1"], products["macbook-pro-14"],
                     _d(30), _d(32))
    assert availability_service.conflict_error(
        products["macbook-pro-14"].id, _d(30), _d(32),
        exclude_booking_id=b.id,
    ) is None
