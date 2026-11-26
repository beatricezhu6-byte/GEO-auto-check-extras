# Merchant Candidate Selection Design

## Intent

When public search finds several same-name storefronts, show the user safe candidates instead of guessing one or discarding every result.

## Decision

- Keep the existing exact-match auto-fill behavior.
- When no unique match is verified, return at most four candidates containing storefront name, address, phone, public URL, and source.
- Show candidates below the smart-complete button; selecting one fills the existing form fields.
- Never invent missing data and never auto-select an ambiguous candidate.
- Keep the 480-call monthly hard limit and subscription-only search key.

## Approaches Considered

- Candidate selection: chosen because it is accurate for chains and same-name small shops.
- Automatic nearest match: rejected because street text may not correspond to any result and could create a wrong report.

## Verification

Backend parser tests cover valid, invalid, duplicate, and capped candidates. Portal contract tests cover rendering, safe text handling, and field filling. Production acceptance uses one free search request.
