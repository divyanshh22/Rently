"""Authentication routes: register, login, logout, profile, password reset."""
from flask import (
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user

from app.auth import bp
from app.auth.forms import (
    ChangePasswordForm,
    ForgotPasswordForm,
    LoginForm,
    ProfileForm,
    RegisterForm,
    ResetPasswordForm,
)
from app.models import Role, User
from app.services import auth_service
from app.utils.mailer import send_mail


def _dashboard_url(user: User) -> str:
    """Where to send a user after login.

    Dashboards arrive in Phase 6; until then everyone lands on the
    homepage. The mapping lives here so Phase 6 only edits this function.
    """
    return url_for("main.index")


# --------------------------------------------------------------------------
# Register / login / logout
# --------------------------------------------------------------------------
@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(_dashboard_url(current_user))

    form = RegisterForm()
    if form.validate_on_submit():
        try:
            user = auth_service.create_user(
                username=form.username.data.strip(),
                email=form.email.data.strip(),
                password=form.password.data,
                full_name=form.full_name.data.strip(),
                role_name=form.role.data,
                phone=(form.phone.data or "").strip() or None,
                location=(form.location.data or "").strip() or None,
            )
        except ValueError as exc:
            flash(str(exc), "error")
        else:
            login_user(user)
            flash("Welcome! Your account has been created.", "success")
            return redirect(_dashboard_url(user))

    return render_template("auth/register.html", form=form)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(_dashboard_url(current_user))

    form = LoginForm()
    if form.validate_on_submit():
        user, error = auth_service.authenticate(
            form.identifier.data, form.password.data
        )
        if user is None:
            flash(error, "error")
        else:
            login_user(user, remember=form.remember.data)
            user.last_login = auth_service.utcnow()
            from app.extensions import db

            db.session.commit()
            flash(f"Welcome back, {user.full_name}!", "success")
            # Only allow local redirects (never an attacker-controlled site)
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(_dashboard_url(user))

    return render_template("auth/login.html", form=form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "success")
    return redirect(url_for("main.index"))


# --------------------------------------------------------------------------
# Profile & password
# --------------------------------------------------------------------------
@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    form = ProfileForm(obj=current_user)
    if form.validate_on_submit():
        auth_service.update_profile(
            current_user,
            full_name=form.full_name.data.strip(),
            phone=(form.phone.data or "").strip(),
            location=(form.location.data or "").strip(),
        )
        flash("Profile updated.", "success")
        return redirect(url_for("auth.profile"))

    return render_template("auth/profile.html", form=form, user=current_user)


@bp.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        ok, message = auth_service.change_password(
            current_user, form.current_password.data, form.new_password.data
        )
        flash(message, "success" if ok else "error")
        if ok:
            return redirect(url_for("auth.profile"))
    return render_template("auth/password.html", form=form)


# --------------------------------------------------------------------------
# Forgot / reset password
# --------------------------------------------------------------------------
@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = ForgotPasswordForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user is not None and user.is_active:
            raw_token = auth_service.create_reset_token(user)
            reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
            send_mail(
                user.email,
                "Reset your Rently password",
                f"Hello {user.full_name},\n\n"
                f"Choose a new password within {auth_service.RESET_TOKEN_TTL_MINUTES} "
                f"minutes:\n\n{reset_url}\n\n"
                "If you did not request this, ignore this message.",
            )
        # Same message either way → attackers can't probe which e-mails exist
        flash("If that e-mail exists, a reset link has been sent.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html", form=form)


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        ok, message = auth_service.reset_password(token, form.new_password.data)
        flash(message, "success" if ok else "error")
        if ok:
            return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form, token=token)
