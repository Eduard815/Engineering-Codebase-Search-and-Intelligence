"""Static configuration."""

import os

SECRET_KEY = os.environ.get("SHOP_SECRET", "dev-secret")
TOKEN_TTL_SECONDS: int = 3600
TAX_RATE = 0.19
