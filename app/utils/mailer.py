"""Console-based mailer.

Development: the message is printed to the server console so you can
open the link. Swap this function for SMTP/API later — the rest of the
app only calls send_mail(), so nothing else changes.
"""
import logging

logger = logging.getLogger(__name__)


def send_mail(to: str, subject: str, body: str) -> None:
    """Deliver a message. In dev we log it; replace with a real backend
    (SMTP, SendGrid, ...) for production."""
    line = "=" * 70
    logger.info("MAIL to=%s | %s\n%s\n%s\n%s", to, subject, line, body, line)
    # Also print so it is visible in the terminal during development
    print(f"\n[MAIL to {to}] {subject}\n{body}\n")
