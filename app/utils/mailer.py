"""Console-based mailer.

Development: the message is printed to the server console so you can
open the link. Swap this function for SMTP/API later — the rest of the
app only calls send_mail(), so nothing else changes.

Security: messages marked `sensitive=True` (password-reset links carry
a raw credential) are NOT written to the logs or stdout unless DEBUG is
on — production log drains must never see the token.
"""
import logging

logger = logging.getLogger(__name__)


def send_mail(to: str, subject: str, body: str, *, sensitive: bool = False) -> None:
    """Deliver a message. In dev we log it; replace with a real backend
    (SMTP, SendGrid, ...) for production."""
    if sensitive and not _debug_mail_allowed():
        logger.info(
            "MAIL to=%s | %s (body withheld: contains a credential)",
            to, subject,
        )
        print(f"\n[MAIL to {to}] {subject} (body withheld: contains a credential)\n")
        return

    line = "=" * 70
    logger.info("MAIL to=%s | %s\n%s\n%s\n%s", to, subject, line, body, line)
    # Also print so it is visible in the terminal during development
    print(f"\n[MAIL to {to}] {subject}\n{body}\n")


def _debug_mail_allowed() -> bool:
    """DEBUG decides whether credential-bearing bodies may be printed."""
    try:
        from flask import current_app

        return bool(current_app.config.get("DEBUG"))
    except RuntimeError:
        # no application context (management shell) — stay redacted
        return False
