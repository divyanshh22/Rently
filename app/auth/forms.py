"""
Auth forms.

Server-side validation is the source of truth — JavaScript is only a
convenience layer (Flask-WTF validates on the server and CSRF-protects
every POST).
"""
from flask_wtf import FlaskForm
from wtforms import BooleanField, PasswordField, RadioField, StringField, SubmitField
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    Optional,
    Regexp,
    ValidationError,
)

from app.models import User

USERNAME_RE = r"^[A-Za-z0-9_]{3,30}$"


class RegisterForm(FlaskForm):
    full_name = StringField("Full name", validators=[DataRequired(), Length(min=2, max=100)])
    username = StringField(
        "Username",
        validators=[
            DataRequired(),
            Length(min=3, max=30),
            Regexp(USERNAME_RE, message="3-30 characters: letters, numbers, underscore."),
        ],
    )
    email = StringField("E-mail", validators=[DataRequired(), Email(test_environment=True), Length(max=120)])
    phone = StringField("Phone (optional)", validators=[Optional(), Length(max=20)])
    location = StringField("City (optional)", validators=[Optional(), Length(max=100)])
    password = PasswordField(
        "Password",
        validators=[DataRequired(), Length(min=8, max=128, message="At least 8 characters.")],
    )
    confirm_password = PasswordField(
        "Confirm password", validators=[DataRequired(), EqualTo("password", message="Passwords do not match.")]
    )
    role = RadioField(
        "I want to",
        choices=[("CUSTOMER", "Rent products"), ("SELLER", "List my products")],
        default="CUSTOMER",
        validators=[DataRequired()],
    )
    submit = SubmitField("Create account")

    def validate_username(self, field):
        if User.query.filter_by(username=field.data).first():
            raise ValidationError("That username is already taken.")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.lower()).first():
            raise ValidationError("An account with that e-mail already exists.")


class LoginForm(FlaskForm):
    identifier = StringField(
        "E-mail or username", validators=[DataRequired(), Length(max=120)]
    )
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Log in")


class ForgotPasswordForm(FlaskForm):
    email = StringField("E-mail", validators=[DataRequired(), Email(test_environment=True), Length(max=120)])
    submit = SubmitField("Send reset link")


class ResetPasswordForm(FlaskForm):
    password = PasswordField(
        "New password",
        validators=[DataRequired(), Length(min=8, max=128, message="At least 8 characters.")],
    )
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("password", message="Passwords do not match.")],
    )
    submit = SubmitField("Set new password")


class ProfileForm(FlaskForm):
    full_name = StringField("Full name", validators=[DataRequired(), Length(min=2, max=100)])
    phone = StringField("Phone", validators=[Optional(), Length(max=20)])
    location = StringField("City", validators=[Optional(), Length(max=100)])
    submit = SubmitField("Save changes")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current password", validators=[DataRequired()])
    new_password = PasswordField(
        "New password",
        validators=[DataRequired(), Length(min=8, max=128, message="At least 8 characters.")],
    )
    confirm_password = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new_password", message="Passwords do not match.")],
    )
    submit = SubmitField("Update password")
