import sys

from shop.api import ORDERS
from shop.models import Order, OrderLine, User


def main(argv: list[str]) -> int:
    user = User(id=1, email="a@example.com")
    ORDERS[1] = Order(id=1, user=user, lines=[OrderLine("sku-1", 9.5, 2)])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
