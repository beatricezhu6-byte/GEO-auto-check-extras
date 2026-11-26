# Remove Registration Free Credits Design

## Intent

From 2026-11-12 00:00 Asia/Shanghai, GEO no longer grants a free detection to any new user. Existing accounts must also lose only an unconsumed registration gift, without reducing paid or administrator-granted credits.

## Approaches

1. Set every account to zero. Rejected because it destroys paid and manually granted credits.
2. Subtract one from every existing positive balance. Rejected because users who already consumed the registration gift could lose a paid credit.
3. **Selected:** stop all future registration grants, then subtract one only from pre-cutoff accounts with a positive balance and no completed report. The first completed report is treated as consuming the registration gift first. This is conservative, explainable and auditable.

## Constraints

- Cutoff: `2026-11-12 00:00:00` Asia/Shanghai.
- New registration credit default is always zero, independent of the payment switch.
- Never reduce an account below zero.
- Never remove more than one credit per eligible account.
- Run a dry preview before applying.
- Back up the production database before applying.
- Record each applied adjustment in `admin_actions` without exposing credentials or report content.
- Preserve users, paid orders, reports and payment callbacks.

## Verification

- Automated tests cover new registrations, invalid configuration, eligible legacy users, users with reports, post-cutoff users and multi-credit balances.
- Production checks compare preview count, applied count, remaining eligible count, database integrity and public rollout configuration.
