"""Payment forms (server-side validation)."""
from flask_wtf import FlaskForm
from wtforms import StringField, SubmitField
from wtforms.validators import DataRequired, Length, Regexp


class PayForm(FlaskForm):
    """Card details for the simulated gateway.

    The card number is validated for SHAPE only (12-19 digits); whether the
    charge succeeds is decided by the gateway + server-side verification,
    never by the client. Nothing card-related is stored — only the
    method name ('CARD') and the gateway's transaction ref.
    """

    card_number = StringField(
        "Card number",
        validators=[
            DataRequired(message="Enter a card number."),
            Length(min=12, max=19),
            Regexp(
                r"^\d{12,19}$",
                message="Card number must be 12-19 digits (no spaces).",
            ),
        ],
        description="Test cards: 4242424242424242 succeeds, 4000000000000000 declines.",
    )
    submit = SubmitField("Pay now")
