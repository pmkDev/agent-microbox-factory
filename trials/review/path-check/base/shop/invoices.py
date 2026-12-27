"""The invoices of customers, as PDF files on disk."""

from pathlib import Path


def store_invoice(invoices: Path, customer_id: int, name: str, pdf: bytes) -> None:
    """The name is made by the shop, such as `january.pdf`."""
    folder = invoices / str(customer_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(pdf)
