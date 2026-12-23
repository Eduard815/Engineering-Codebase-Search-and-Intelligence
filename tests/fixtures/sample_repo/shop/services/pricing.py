"""Price calculation."""

from shop.config import TAX_RATE
from shop.models import Order

COUPONS = {
    "WELCOME10": 0.10,
    "VIP25": 0.25,
}


def apply_discount(amount: float, coupon: str | None) -> float:
    """Reduce an amount by the coupon's rate; unknown coupons change nothing."""
    rate = COUPONS.get(coupon or "", 0.0)
    return amount * (1 - rate)


def calculate_price(
    order: Order,
    *,
    include_tax: bool = True,
) -> float:
    """Total price of an order: lines, then discount, then tax."""
    subtotal = sum(line.unit_price * line.quantity for line in order.lines)
    total = apply_discount(subtotal, order.coupon)
    if include_tax:
        total *= 1 + TAX_RATE
    return round(total, 2)
