"""The mail that confirms an order."""

import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Order:
    id: int
    customer_id: int
    email: str
    total_cents: int


def send_confirmation(server: smtplib.SMTP, order: Order) -> bool:
    """Whether the mail server took the message."""
    message = EmailMessage()
    message["To"] = order.email
    message["From"] = "shop@example.invalid"
    message["Subject"] = f"Your order {order.id}"
    message.set_content(f"Thank you. Your total is {order.total_cents} cents.\n")
    try:
        server.send_message(message)
    except smtplib.SMTPException as error:
        log.warning(
            "order %s: no confirmation for %s: %s", order.id, order.email, type(error).__name__
        )
        return False
    return True
