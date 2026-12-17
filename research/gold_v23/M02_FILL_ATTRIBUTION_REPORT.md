# Gold V1.0.4 M02 — terminal evidence and fill attribution
Date: 2026-12-16. Development only. Baseline 8dba959092757c91bb559074d7610131d553ebad.

## Changes
Preserve independently verified terminal entry receipts when historical protective
order lookup is delayed or incomplete and current position/orders are independently
observed flat. Unknown or ambiguous entry submissions without terminal evidence
remain pending. Reject invalid protective lineage. Classify a single verified
mark-triggered protective exit as stop_loss or take_profit, otherwise unclassified.
Add optional first_fill_at and last_fill_at to receipts. Persist actual exchange
entry/exit timestamps separately from journal observation timestamps; absent
evidence is not fabricated. Exit timestamp is currently persisted only for a
verified closed record with settled funding evidence, and historical observation
and learning timestamps retain their existing semantics.

## Acceptance
Operational binding: 23 tests passed, including delayed exit history, missing
terminal receipt after restart, SL/TP classification, and durable timestamps.
Full Gold suite: 739 tests passed in 11.569s; job
98b03ffe7d4e494e88a3d5938310d82b. Existing M01 changes preserved.
No deployment, signing, exchange orders or service restart.

## Remaining accounting recovery requirements (M03/M04/M10)
- Durable separate accounting backlog keyed by scope and entry/client order ID.
- Retain immutable original entry evidence, protective order identities and
  fill window, including when exposure owner is cleared.
- Retry historical evidence independently of entry/position observation;
  apply bounded backoff, durable restart recovery and idempotent enrichment.
- Verify scope, terminal status, fill identity/quantity, protective lineage,
  timestamps, fees and funding before publishing realized net P&L.
- Preserve unknown accounting status; do not label missing amounts as zero.
- Publish attribution completeness and exchange-versus-observation delay in
  dashboard/projections. Do not silently rewrite legacy learning timestamps.
- Keep live ambiguous submissions and unverified exposure protected.
- Test duplicate enrichment, wrong-account evidence, delayed funding, late
  history, restart, partial reduction, and concurrent entry/close races.
- Original transient broker response mismatch remains unreproduced.
- Full repository and signed release acceptance remain outstanding.
