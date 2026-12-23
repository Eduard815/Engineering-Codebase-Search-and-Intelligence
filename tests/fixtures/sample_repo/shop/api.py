"""HTTP handlers."""

from shop.auth.middleware import AuthMiddleware
from shop.models import Order, User
from shop.services.payment import Gateway, PaymentService

ORDERS: dict[int, Order] = {}


def checkout(request: dict) -> dict:
    """Charge the order named in the request."""
    order = ORDERS[request["order_id"]]
    service = PaymentService(Gateway())
    return {"status": 200, "transaction": service.charge(order)}


def make_app():
    def health(request: dict) -> dict:
        return {"status": 200}

    return {"/checkout": AuthMiddleware(checkout), "/health": health}


async def refresh(user: User) -> dict:
    from shop.auth.tokens import create_access_token as issue

    return {"token": issue(user.id)}
