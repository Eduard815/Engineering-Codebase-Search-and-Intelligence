"""Signed access tokens."""

import hashlib
import hmac
import time

from shop import config


class TokenError(Exception):
    """The token is malformed or its signature does not match."""


class TokenExpiredError(TokenError):
    """The token was valid but is past its expiry time."""


def _sign(payload: str) -> str:
    key = config.SECRET_KEY.encode()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()


def create_access_token(user_id: int, now: float | None = None) -> str:
    """Issue a token for a user, valid for TOKEN_TTL_SECONDS."""
    issued_at = time.time() if now is None else now
    payload = f"{user_id}:{int(issued_at + config.TOKEN_TTL_SECONDS)}"
    return f"{payload}.{_sign(payload)}"


def validate_access_token(token: str, now: float | None = None) -> int:
    """Check signature and expiry; return the user id the token was issued to."""
    payload, _, signature = token.rpartition(".")
    if not payload or not hmac.compare_digest(signature, _sign(payload)):
        raise TokenError("bad signature")

    user_id, _, expires_at = payload.partition(":")
    current = time.time() if now is None else now
    if current > int(expires_at):
        raise TokenExpiredError("token expired")
    return int(user_id)
