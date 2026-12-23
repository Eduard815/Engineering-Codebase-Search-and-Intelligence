"""Plain data objects."""

from dataclasses import dataclass, field


@dataclass
class User:
    id: int
    email: str
    is_admin: bool = False


@dataclass
class OrderLine:
    sku: str
    unit_price: float
    quantity: int = 1


@dataclass
class Order:
    """A customer's order."""

    id: int
    user: User
    lines: list[OrderLine] = field(default_factory=list)
    coupon: str | None = None

    @property
    def is_empty(self) -> bool:
        return not self.lines
