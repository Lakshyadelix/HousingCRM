"""Email delivery backends.

The rest of the app never calls these directly: it queues rows in `outbox_emails`
(see services/notifications.py) and the delivery step hands each row to a mailer.

* OutboxMailer (default): delivery is a no-op. The message stays in the database and
  is readable on the Outbox page, which is how you test reminders without
  emailing anyone. Demo mode always uses it.
* SmtpMailer: really sends, via any SMTP server (your email provider, or a free
  transactional email service). Uses STARTTLS so passwords aren't sent in clear text.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage

from app.config import Settings


class OutboxMailer:
    name = "outbox"

    def send(self, to: str, subject: str, body: str) -> None:
        return None  # kept in the outbox table; nothing leaves the server


class SmtpMailer:
    name = "smtp"

    def __init__(self, settings: Settings):
        if not settings.smtp_host:
            raise ValueError("HOUSINGCRM_SMTP_HOST must be set for the smtp email backend.")
        self.settings = settings

    def send(self, to: str, subject: str, body: str) -> None:
        s = self.settings
        msg = EmailMessage()  # refuses newlines in headers, which blocks header injection
        msg["From"] = s.email_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password or "")
            smtp.send_message(msg)


def get_mailer(settings: Settings):
    if settings.demo_mode or settings.email_backend != "smtp":
        return OutboxMailer()
    return SmtpMailer(settings)
