"""Forms for seller product management (server-side validation)."""
from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DecimalField,
    IntegerField,
    MultipleFileField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import (
    DataRequired,
    Length,
    NumberRange,
    Optional,
    ValidationError,
)

from app.models import Category


class ProductForm(FlaskForm):
    title = StringField(
        "Product title",
        validators=[DataRequired(), Length(min=3, max=150)],
    )
    category_id = SelectField("Category", coerce=int, validators=[DataRequired()])
    description = TextAreaField(
        "Description",
        validators=[DataRequired(), Length(min=20, max=5000)],
    )
    location = StringField(
        "City", validators=[DataRequired(), Length(min=2, max=100)]
    )

    daily_price = DecimalField(
        "Daily price (₹)", places=2, validators=[DataRequired(), NumberRange(min=0.01)]
    )
    weekly_price = DecimalField(
        "Weekly price (₹, optional)", places=2, validators=[Optional(), NumberRange(min=0)]
    )
    monthly_price = DecimalField(
        "Monthly price (₹, optional)", places=2, validators=[Optional(), NumberRange(min=0)]
    )
    security_deposit = DecimalField(
        "Security deposit (₹, refundable)", places=2,
        validators=[Optional(), NumberRange(min=0)],
    )
    min_rental_days = IntegerField(
        "Minimum rental (days)", validators=[Optional(), NumberRange(min=1, max=365)]
    )
    max_rental_days = IntegerField(
        "Maximum rental (days)", validators=[Optional(), NumberRange(min=1, max=730)]
    )
    is_active = BooleanField("Listing is active (visible to renters)", default=True)
    submit = SubmitField("Save product")

    def validate_category_id(self, field):
        category = Category.query.filter_by(id=field.data, is_active=True).first()
        if category is None:
            raise ValidationError("Please choose a valid category.")

    def validate_weekly_price(self, field):
        """A weekly rate must beat 7 daily rates and cost at least 1 day."""
        daily = self.daily_price.data
        if field.data and daily:
            if field.data < daily:
                raise ValidationError("A weekly rate can't be lower than the daily price.")
            if field.data >= daily * 7:
                raise ValidationError(
                    "A weekly rate must be cheaper than 7 days at the daily price."
                )

    def validate_monthly_price(self, field):
        """Same idea for the monthly rate (30 days)."""
        daily = self.daily_price.data
        if field.data and daily:
            if field.data < daily:
                raise ValidationError("A monthly rate can't be lower than the daily price.")
            if field.data >= daily * 30:
                raise ValidationError(
                    "A monthly rate must be cheaper than 30 days at the daily price."
                )

    def validate_max_rental_days(self, field):
        minimum = self.min_rental_days.data or 1
        if field.data and field.data < minimum:
            raise ValidationError("Maximum rental must be >= minimum rental.")


class ProductImageForm(FlaskForm):
    images = MultipleFileField(
        "Add images (max 8 total, up to 8 MB each)",
        validators=[DataRequired()],
    )
    submit = SubmitField("Upload")


class RejectBookingForm(FlaskForm):
    reason = StringField(
        "Reason",
        validators=[DataRequired(message="Please give the renter a reason."),
                    Length(max=255)],
    )
    submit = SubmitField("Reject")
