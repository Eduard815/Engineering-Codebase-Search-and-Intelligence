"""Request authentication."""

from collections.abc import Callable

from .tokens import TokenError, validate_access_token

Handler = Callable[[dict], dict]


class AuthMiddleware:
    """Rejects requests that do not carry a valid access token."""

    header = "Authorization"

    def __init__(self, handler: Handler) -> None:
        self.handler = handler

    def process(self, request: dict) -> dict:
        token = self._extract_token(request)
        try:
            request["user_id"] = validate_access_token(token)
        except TokenError:
            return {"status": 401}
        return self.handler(request)

    def _extract_token(self, request: dict) -> str:
        value = request.get("headers", {}).get(self.header, "")
        return value.removeprefix("Bearer ")
