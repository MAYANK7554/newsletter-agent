"""Sender tool: a simulated send that writes the exact email to disk.

Nothing leaves the machine. To go live, replace the body of ``simulate_send`` with a call to
an email provider; the message built here is a standard, ready-to-send MIME email.
"""

import csv
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from pathlib import Path

from ..config import Settings
from ..schemas import Delivery
from .subscribers import require_subscribers


def build_email(subject: str, html: str, text: str, settings: Settings) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = " ".join(subject.split())
    message["From"] = formataddr((settings.sender_name, settings.sender_email))
    message["To"] = "undisclosed-recipients:;"
    message["Date"] = format_datetime(datetime.now(UTC))
    message["List-Unsubscribe"] = f"<{settings.unsubscribe_url}>"
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    return message


def simulate_send(
    subject: str, html: str, text: str, folder: Path, settings: Settings
) -> tuple[Delivery, dict[str, str]]:
    """Write the email and a per-recipient delivery log. Return the receipt and file paths."""
    subscribers = require_subscribers(settings.subscribers_file)
    sent_at = datetime.now(UTC)

    email_path = folder / "email.eml"
    email_path.write_bytes(build_email(subject, html, text, settings).as_bytes())

    log_path = folder / "delivery_log.csv"
    with log_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["email", "status", "time"])
        for person in subscribers:
            writer.writerow([person["email"], "simulated", sent_at.isoformat(timespec="seconds")])

    receipt = Delivery(subject=subject, recipients=len(subscribers), sent_at=sent_at)
    return receipt, {"email": str(email_path), "delivery_log": str(log_path)}
