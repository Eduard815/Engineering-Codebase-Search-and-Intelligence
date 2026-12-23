"""An optional key in front of the API.

Off by default: on one's own machine nobody else can reach the server. With
`CODESEARCH_API_KEY` set, every route that searches, answers or queues work
wants `Authorization: Bearer <key>`. The health checks stay open, for whatever
restarts the service, and so does the webhook, which GitHub signs instead.

This is one shared key, enough to keep strangers out of a demo. It is not user
accounts, and it does not replace HTTPS: over plain HTTP the key can be read in
transit.
"""

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from codesearch.config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False, description="Asked for only when the server has a key set.")


def require_api_key(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    expected = settings.api_key
    if not expected:
        return
    sent = credentials.credentials if credentials is not None else ""
    # compare_digest: the time it takes does not tell how much of a guess was right.
    if not hmac.compare_digest(sent.encode(), expected.encode()):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "this server asks for an API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
