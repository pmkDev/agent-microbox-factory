"""The invoices of customers, as PDF files on disk."""

from pathlib import Path


class NoSuchInvoiceError(Exception):
    pass


def store_invoice(invoices: Path, customer_id: int, name: str, pdf: bytes) -> None:
    """The name is made by the shop, such as `january.pdf`."""
    folder = invoices / str(customer_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(pdf)


def read_invoice(invoices: Path, customer_id: int, name: str) -> bytes:
    """The invoice of this customer. The name comes from the address that the browser asks for."""
    folder = (invoices / str(customer_id)).resolve()
    path = (folder / name).resolve()
    if not str(path).startswith(str(folder)) or not path.is_file():
        raise NoSuchInvoiceError(name)
    return path.read_bytes()
