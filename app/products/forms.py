"""Product forms (Phase 7): reviews written from the product page."""
from flask_wtf import FlaskForm
from wtforms import HiddenField, RadioField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, Optional


class ReviewForm(FlaskForm):
    """Rating (1..5 radio) + optional comment.

    booking_id is a hidden field, but the server never trusts it: the
    route re-resolves the booking and checks it belongs to the current
    user and is COMPLETED (see review_service.create_review).
    """

    booking_id = HiddenField(validators=[DataRequired()])
    rating = RadioField(
        "Rating",
        choices=[(str(i), str(i)) for i in range(1, 6)],
        validators=[DataRequired(message="Please choose a rating.")],
        default="5",
    )
    comment = StringField(
        "Comment (optional)",
        validators=[Optional(), Length(max=2000)],
        description="What went well? Future renters will thank you.",
    )
    submit = SubmitField("Post review")
