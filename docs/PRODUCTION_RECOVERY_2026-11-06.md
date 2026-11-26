# Production recovery snapshot — 2026-11-06

This branch archives production-only application changes recovered from
`/opt/geo-check` on `YOUR_SERVER_IP`. It is a recovery snapshot, not a
deployment, and no production application files were overwritten or restarted.

## Verified backups

- Code: `/opt/geo-check/backups/geo-code-20261106-102109.tar.gz`
  - SHA-256: `147be26ed3ac25251bcdede71d4f5863a28e12e9f2a5906170cdc4eaa05f2c59`
- Database: `/opt/geo-check/backups/geo-db-20261106-102109.db`
  - SHA-256: `070190b8a8d9f2a6a64654cf3771b9063d522f6ca45e60b2ab81f4c4d63a2974`
  - SQLite integrity check: `ok`
  - Schema version: `1`
  - Missing required tables: none
  - Foreign-key violations: none

The downloaded copies were hashed locally and matched the server hashes.

## Restored active files

- `admin.html`
- `alipay_pay.py`
- `app.py`
- `geo_core.py`
- `index.html`
- `portal.html`
- `report.html`

The recovered changes include merchant identity resolution, more detailed GEO
sampling and scoring, entity and local-reputation evidence fields, portal
checkout improvements, Alipay QR payment support, and related report/admin UI
changes.

## Deliberately excluded

Secrets and runtime state were not committed. The archive excludes `.env*`,
`secrets`, the live `geo.db`, virtual environments, Python caches, and the
backup directory itself. Old `.bak` files, temporary scripts, historical
database copies, older deployment templates, and older README/assets found in
the archive were retained only in the backup and were not restored to Git.

## Known recovered-code issues

These issues are preserved exactly as found in production and should be fixed
in a separate reviewed commit:

1. The snapshot originally placed the network-backed part of
   `/api/merchant/resolve` after the return from `/api/admin/orders`, making it
   unreachable. This is repaired in the follow-up commit, with tested fallback,
   success, and provider-failure behavior.
2. The recovered six-product service catalog was verified against the admin
   interface. An earlier review incorrectly described `SERVICE_PRODUCTS` as
   empty; no product or price change was required.
3. A full local FastAPI import/integration run requires installing the project
   dependencies. Recovery verification used syntax parsing, the existing
   database test suite, pure GEO-core smoke tests, diff checks, and secret
   scanning.
