"""Forms for the rental booking flow (server-side validation)."""
from datetime import date

from flask_wtf import FlaskForm
from wtforms import DateField, HiddenField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, Optional


class BookingRequestForm(FlaskForm):
    """Step 1: pick dates on the product page -> GET the quote page."""

    product_slug = HiddenField("Product", validators=[DataRequired()])
    start_date = DateField(
        "Start date", format="%Y-%m-%d", validators=[DataRequired()]
    )
    end_date = DateField("End date", format="%Y-%m-%d", validators=[DataRequired()])
    submit = SubmitField("Review booking")


class BookingConfirmForm(FlaskForm):
    """Step 2: confirm the server-computed quote -> creates PENDING."""

    product_id = HiddenField(validators=[DataRequired()])
    start_date = DateField(
        "Start date", format="%Y-%m-%d", validators=[DataRequired()]
    )
    end_date = DateField("End date", format="%Y-%m-%d", validators=[DataRequired()])
    submit = SubmitField("Request to book")


class CancelBookingForm(FlaskForm):
    reason = StringField(
        "Reason (optional)",
        validators=[Optional(), Length(max=255)],
        description="Shown to the owner in the audit trail.",
    )
    submit = SubmitField("Cancel booking")


class RejectBookingForm(FlaskForm):
    reason = StringField(
        "Reason (required)",
        validators=[DataRequired(message="Please give the renter a reason."),
                    Length(max=255)],
    )
    submit = SubmitField("Reject booking")
