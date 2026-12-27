import smtplib
from email.message import EmailMessage

import pytest

from shop.confirmation import Order, send_confirmation


class RefusingServer(smtplib.SMTP):
    def __init__(self) -> None:
        pass

    def send_message(self, message: EmailMessage) -> None:  # type: ignore[override]
        raise smtplib.SMTPServerDisconnected("closed")


def test_a_refused_confirmation_is_in_the_log(caplog: pytest.LogCaptureFixture) -> None:
    order = Order(id=17, customer_id=4, email="ada@example.invalid", total_cents=100)
    assert not send_confirmation(RefusingServer(), order)
    assert "order 17" in caplog.text
    assert "SMTPServerDisconnected" in caplog.text
