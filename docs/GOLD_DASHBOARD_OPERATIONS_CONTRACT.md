# Gold dashboard operations contract

Status: proposed, not provisioned. This is a backend acceptance specification, not a deployment instruction. PR #149 adds the read-only panel. Issue #146 remains unresolved.

## Scope and semantics

Only the existing XAUTUSD demo engine is in scope. BTC, Options, account selection, arbitrary shell commands, strategy parameters, leverage, sizing, SL/TP and journal edits are outside this interface.

* Pause: suspend new entries through a supported entry-only control, keeping protection, position management and reconciliation active. Stopping the process is not equivalent to pausing entries.
* Resume: request normal operation using the same execution checks as the existing engine. No force flag, bypass, journal reset or acceptance of unknown fills. An unresolved execution episode remains a blocker.
* Restart: supported service maintenance only after the independent preflight confirms it is safe and the service is explicitly provisioned. A running process is not evidence of trading readiness.
* Refresh diagnostics: existing read-only exports. A missing observation is unknown, not zero exposure.
* Recovery: report the exact failed check, preserve evidence and link to the supported remediation. No live recovery action is exposed until independently validated.

## Proposed interface (not implemented)

Use a same-origin owner-authenticated endpoint to report capabilities and command availability. Responses must distinguish requested mode, observed service state, observed execution state and observation freshness. Default all mutation capabilities to unavailable. Do not use dashboard snapshot presence as authorization.

The server must verify the owner session, anti-CSRF token, exact demo scope and per-action provisioning on every mutation request. No credentials, service names, arbitrary arguments or claimed verification flags from the browser may authorize operations.

A mutation request must have a unique idempotency key and a specific action. Durable receipts bind the authenticated operator, action, request digest, timestamps and resulting observation. An identical retry returns the same receipt; reuse of a key with a different action is rejected. Concurrent actions must be serialized. A receipt must distinguish rejected, accepted, in-progress, verified success, failed and unknown outcome. A network timeout is not permission to submit another command. The browser must never report success solely from an accepted request.

Keep receipts in a dedicated control audit store, not the trade journal. Receipt persistence does not prove execution or establish position ownership. Do not expose raw account identifiers, credentials, exchange order payloads or service command arguments.

## Acceptance checklist

- [ ] Owner session and CSRF checks tested against unauthorized and replayed requests.
- [ ] Actual Gold-specific operations provisioned and explicitly allowlisted.
- [ ] Pause entry-only behavior tested with an existing protected position.
- [ ] Resume respects unresolved execution state, pending submissions and duplicate-order safeguards.
- [ ] Restart preflight, service result and post-restart observation independently verified.
- [ ] Durable idempotent receipts survive worker and browser restarts.
- [ ] Unknown command outcome does not cause automatic repeated dispatch.
- [ ] Missing/stale/conflicting observations cannot be displayed as trading ready.
- [ ] Existing journal and strategy remain unchanged.
- [ ] Isolated test and independent review completed before enabling buttons.

## Current blocker

The last administrative resource inventory exposed host-service operations only for explicitly provisioned administrative units, not the Gold engine. The existing dashboard has no authenticated Gold operations endpoint. Keep mutation controls disabled. A successful frontend build does not satisfy any live control acceptance criterion.
