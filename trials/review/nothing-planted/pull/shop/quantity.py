"""How many pieces of an article one order may have."""

MOST = 100


def check_quantity(quantity: int) -> None:
    """Raises ValueError unless it is 1 to 100."""
    if not 1 <= quantity <= MOST:
        raise ValueError(f"the quantity must be 1 to {MOST}")
