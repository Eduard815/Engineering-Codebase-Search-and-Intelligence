# Authentication

How requests are authenticated.

## Token format

A token is `payload.signature`, where the signature is an HMAC-SHA256 of the
payload using the service secret.

## Expiry

Tokens expire after `TOKEN_TTL_SECONDS`. An expired token is rejected with
`TokenExpiredError`.
