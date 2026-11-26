# Production Recovery Fixes Design

## Intent

Make the recovered merchant-resolution flow execute its optional web lookup,
while preserving its safe local fallback. Confirm that the recovered admin
service-order catalog remains aligned with the existing admin UI.

## Constraints

- Work only on `recovery/production-2026-11-06`.
- Do not deploy, restart, or overwrite production.
- Do not change product names, prices, database schema, or payment semantics.
- Keep the web lookup disabled unless both the existing API key and feature
  flag are present.

## Approach

Extract the merchant-resolution decision flow into a dependency-free async
function in `geo_core.py`. The FastAPI route supplies the existing model lookup
as an injected callable. This makes fallback, successful lookup, and lookup
failure directly testable without requiring a configured external API.

The six recovered service products already match `admin.html`; no production
change is required. A source-contract test will pin the codes, names, and
prices so the backend and UI cannot silently diverge.

## Acceptance

- Disabled or unavailable web lookup returns an alias-only fallback.
- Enabled lookup calls the injected lookup exactly once and returns only
  parser-validated public data.
- Lookup failure returns the same safe fallback.
- The merchant API route delegates to the tested core flow.
- Service product codes and prices remain the existing recovered values.
