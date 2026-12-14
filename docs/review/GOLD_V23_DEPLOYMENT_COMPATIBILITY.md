# Gold V2.3 deployment compatibility review

This source-only review extends public source 302c2a62d5802fd3e148699b9f22d8d1a392ca21 and the existing six-file provisioning review b54d1085dc46c84367ea85866c1204614a0aacb1. Account-bound release policy, operating configuration, credentials and signing material are excluded. The public GOLD-REVIEW-BINDING.json remains identical to the public baseline; it is not an authorization to install this candidate.

## Confirmed deployment defects and corrections

1. The operational CLI compared the JSON float allocation with the existing Decimal allocation. The same approved fraction compared unequal and startup stopped before preflight. Compare the model fraction as Decimal(str(value)); a changed fraction still fails. No allocation value or strategy calculation changes.
2. The Gold runtime emits protected_entry_paused, but the backend resume verifier did not accept that status. Accept it only for the existing version-4 Gold policy. Signed release, independent review, fresh authenticated flatness, pending-order checks, reporting epoch, entry calendar, process identity and gate CAS remain mandatory. Retry and unknown controller states remain unverified.
3. The current Gold and policy-bridge units use ProtectSystem=strict and permit writes only to the predecessor namespace. The V2.3 execution journal and strategy settings require the existing service UID to write its new isolated namespace. Add only /var/lib/recover-trading/gold-v23-execution: in the existing Gold selector for V2.3, and in the hash-pinned existing policy-bridge unit through the existing backed-up provisioning plan. Preserve all existing arguments and protections. The predecessor rollback selector omits the new namespace grant.

## Actual focused validation

- Allocation regression reproduced against the prior source: one failure.
- Paused-status regression reproduced against the prior source: one failure.
- CLI/preflight and scoped resume tests after correction: 11 passed.
- Dashboard provisioning and selector sandbox tests: 5 passed.
- Public source-only bundle imported with matching SHA256 and exact b54d1085 identity; its account-binding blob is unchanged from public 302c2a62.
- No live installation, engine restart, gate resume, exchange submission or database restoration was performed.

## Required acceptance

CI must pass on the final public review head. Independent review must cover that head and the exact private Admin-to-Gold binding prepared from it. Existing signatures over the previous executable bytes cannot authorize these corrections. Reuse the existing release signer and installer approvals; do not generate keys or publish the private binding.

Before cutover, verify current authenticated demo identity, XAUTUSD product, current exposure, complete active orders and protective management. Preserve the running predecessor until the authorized stopped/paused switch, use the existing checkpoint and rollback mechanism, preserve all historical journals and the original reporting epoch, and separately authorize autonomous resume. Verify actual loaded code, fresh six-family scans, saved policy, PIN-protected dashboard and exclusive account ownership. A running service alone does not prove readiness. Do not force a trade.
