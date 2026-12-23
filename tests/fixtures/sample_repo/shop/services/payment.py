"""Charging customers."""

from functools import lru_cache

from shop.models import Order

from .base import BaseService
from .pricing import calculate_price


class PaymentError(Exception):
    pass


class PaymentService(BaseService):
    """Charges orders through a payment gateway."""

    def __init__(self, gateway: "Gateway") -> None:
        super().__init__()
        self.gateway = gateway

    def charge(self, order: Order) -> str:
        """Charge the order total and return the gateway's transaction id."""
        if order.is_empty:
            raise PaymentError("empty order")
        amount = calculate_price(order)
        transaction_id = self.gateway.submit(order.user.id, amount)
        self.audit(f"charged order {order.id}")
        return transaction_id

    @staticmethod
    @lru_cache(maxsize=1)
    def supported_currencies() -> tuple[str, ...]:
        return ("EUR", "RON")


class Gateway:
    def submit(self, user_id: int, amount: float) -> str:
        raise NotImplementedError
