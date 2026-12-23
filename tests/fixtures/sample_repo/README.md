# Shop

A tiny order service used as a fixture.

## Authentication

Requests carry a signed access token. Tokens are created at login and checked
by the auth middleware on every request.

## Pricing

Prices are computed from the order lines, then discounts and tax are applied.
