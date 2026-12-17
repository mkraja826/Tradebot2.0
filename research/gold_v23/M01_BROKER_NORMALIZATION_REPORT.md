# Gold V1.0.4 M01 — Broker normalization and diagnostics
Date: 2026-12-16. Development only; active V1.0.3 unchanged.
Baseline: 8dba959092757c91bb559074d7610131d553ebad.

## Evidence
Read-only authenticated Delta India Demo historical queries verified a short
entry at 2026-12-15 23:25:12 UTC, split into 3217 and 1004 contracts,
and a reduce-only mark-triggered stop exit of 4221 contracts at 23:29:39 UTC.
The later journal closure at 2026-12-16 00:33:14 UTC was about 63m35s
after the exchange exit. Current historical responses replay successfully
using unchanged V1.0.3. The original transient failure-time payload is
unavailable, so the precise cause of 17 KeyErrors and 243 unattributed-fill
retries is not reproduced or claimed fixed.

## Candidate changes
- Allowlisted missing-field and observation-stage diagnostics, without raw
  payloads, secret values, arbitrary keys or traceback contents in logs.
- Explicit nested fill-position metadata validation and integer normalization.
- Sanitized offline regression reconstruction: observed prices, fees,
  quantities and timestamps; synthetic account, order and fill identifiers.
- Missing, null, duplicate, foreign or inconsistent evidence is not fabricated
  or treated as a valid exposure snapshot.

## Validation
Six diagnostic tests and six observed-partial-fill tests passed.
Full research/gold_v23/tests suite: 737 tests passed, exit code 0,
job c0ef46e0aa48457988b15693f9cae8a7. A PermissionError event with
execution_effect none appeared during the passing suite; it is not live
runtime evidence. Full repository and signed-package acceptance remain
outstanding. No order submission, deployment, signing or restart.

## Carry forward
M02: investigate transient historical attribution and terminal order evidence.
M03: separate current exposure observations from historical accounting without
clearing ambiguous submissions or fabricating ownership. Verify exact close
timestamps and correct SL/TP classification in later milestones.
M01 diagnostics and schema regression scope is implemented; the original
transient defect remains unresolved pending representative evidence.
