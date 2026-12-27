from pathlib import Path

import pytest

from shop.invoices import NoSuchInvoiceError, read_invoice, store_invoice


def test_a_customer_reads_an_invoice(tmp_path: Path) -> None:
    store_invoice(tmp_path, 1, "january.pdf", b"pdf")
    assert read_invoice(tmp_path, 1, "january.pdf") == b"pdf"


def test_a_customer_cannot_read_the_invoice_of_another_one(tmp_path: Path) -> None:
    store_invoice(tmp_path, 1, "january.pdf", b"pdf")
    store_invoice(tmp_path, 2, "january.pdf", b"secret")
    with pytest.raises(NoSuchInvoiceError):
        read_invoice(tmp_path, 1, "../2/january.pdf")
