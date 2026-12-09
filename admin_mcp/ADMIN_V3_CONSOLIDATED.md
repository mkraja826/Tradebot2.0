# Recover Trading Admin V3 — consolidated release plan

Scope: Gold XAUTUSD demo only. Do not alter trading strategy, leverage, allocation, order logic, SL/TP or existing position protection as part of administrative infrastructure work. BTC and options remain retired.

Baseline: 354be2cbbd36ffc2e8ce1c8e61c0a89f2df9308b (PR #150). Existing MCP session may still expose 51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b. Independently verify both deployment and connector discovery.

## Endpoint inventory (target: 70 Admin endpoints including transport revision)

| Endpoint | Candidate state |
|---|---|
| gold_execution_health | inherited from PR #150; verify packaging and data freshness |
| gold_reconciliation_evidence | inherited from PR #150; limited diagnostic summary |
| active_release_inventory | initial implementation; configured directory and manifest digest only, not proof of loaded revision |
| project_blocker_report | initial implementation; partial observation and explicit unknown states |
| release_preflight | initial committed-input check; signature, tests and runtime compatibility remain separate |
| release_candidate_build | initial disposable unsigned connector preview; complete retained bundle and backend integration pending |
| gold_control_status | initial diagnostic-backed read-only status; manual control and protection state still unverified |
| gold_control_request | offline exact-state intent validation committed; authenticated executor and registration still pending |
| gold_resume_preflight | initial fail-closed prerequisite report; authoritative checks and backend pending |
| gold_restart_preflight | initial fail-closed prerequisite report; continuity and rollback verification pending |
| gold_broker_evidence | preliminary protected offline artifact inventory; authoritative collection and verification pending |
| gold_journal_consistency | preliminary comparison-input inventory; actual independent comparison pending |
| gold_recovery_preview | preliminary missing-evidence and review checklist; supported recovery contract pending |
| gold_recovery_request | offline evidence-bound intent validation committed; authoritative evidence, supported executor and registration still pending |
| gold_recovery_status | preliminary read-only status; authoritative postconditions and receipt verification pending |
| gold_macro_status | initial exact-commit on-disk macro/scoring blob comparison; provider freshness and loaded policy verification pending |

## Existing capability upgrades

1. Project inventory: service_inventory, list_files.
2. Project health: server_health, service_diagnostics.
3. Detailed release test reporting: run_tests, run_test_profile — initial worker receipt upgrade committed; runtime validation pending.
4. Gold release validation: release_status, run_test_profile.
5. Deployment verification: release_status, source_revision.
6. Strategy diff: git_diff, engine_configuration.
7. Strategy validation: run_tests, historical replay/backtest evidence.
8. Operation receipts: audit_history, operation_status.
9. Resource readiness: host_resources, admin_capabilities.

## Infrastructure closure requirements

- Correct isolated test worker revision and preserve credential-free isolation.
- Provision explicit database, configuration and cache resources with bounded access.
- Configure independent release verifier and check rollback readiness.
- Synchronize deployed connector revision and MCP discovery.
- Build authenticated Gold operational backend; use exact scope and idempotent receipts. Entry pause must preserve protective management.
- For Issue #146, preserve the unresolved historical episode and attribution discrepancy. Require authoritative exchange evidence and independently reviewed supported recovery; flat state alone is insufficient. No automatic clearing or forced trade.
- Include VM-local diagnostic utility/publisher provenance, schema and freshness checks in the consolidated package; do not treat PR #150 alone as a complete deployment artifact.

## Single release acceptance

No individual tool activation or signing. Accumulate changes on this branch.
Before signing: review exact candidate, run complete isolated regression suite and applicable disposable-host integration tests; record failures and skipped cases. Check compatibility against exact active release inventory, and verify package source and resource provisioning. Include connector, supported backend artifacts, dependency locks, migrations if needed, manifest hashes, and rollback metadata in one immutable release.
Sign the immutable manifest once with the existing authorized signing process; any content change invalidates that signature.
Deploy through the supported authenticated signed-release workflow, with Gold execution and position protection unaffected. Verify actual active revision and health independently, refresh connector registration, enumerate expected endpoints, and run bounded non-mutating end-to-end checks. Test mutation endpoints using isolated demo fixtures first. Do not equate discovery with readiness or dispatch with successful effect.
Do not sign or deploy until the complete batch is ready. Keep prior known-good release and documented rollback path.

This document is a development checklist, not a declaration that the endpoints or infrastructure are complete.

## Gold runtime control discovery

The observed `gold-v21-management-window-05` source contains `gold_v2_mark_runtime.py` and `gold_v2_mark_controller.py`. Runtime management/reconciliation of existing episodes precedes the entry-hours pause branch. The controller-wide `enabled` flag also gates management; it is not an entry-only pause mechanism. No supported authenticated manual pause/resume interface was established by the source inspection. A future control backend must preserve that separation, verify current state independently, bind requests to exact target and state, maintain durable receipts, and be validated against the exact runtime revision before enabling any operation. The preliminary preflight tools report these unverified prerequisites and never authorize execution.

## Recovery evidence integration

The read-only inventory uses the PR #148 digest packet schema. It accepts only the fixed root-owned protected file `/var/lib/tb2-admin/gold-recovery-review.json`; it validates known roles, duplicate artifacts, schema and false attribution state, and emits role availability without artifact digests or raw identifiers. A trusted publisher and independent broker evidence adapter still need provisioning. A complete packet is not authentication, attribution, journal consistency, recovery success or execution permission. Issue #146 remains open; no recovery mutation was added.

## Macro and operation backend findings

The active release contains `gold_v21_scoring.py`, `gold_v2_score.py` and `macro_feed.py`; the observed runtime status had no macro policy or provider-freshness fields. The macro diagnostic compares bounded protected on-disk source files against the exact reviewed PR #143 candidate. It does not import the runtime, enable macro scoring, or infer loaded policy. A sanitized provider/loaded-policy export is still required.

Existing `host_operation_spec.py` supports generic service, configuration, database backup, cleanup and shell operations, but no typed Gold entry control or evidence-bound recovery operation. Do not simulate successful requests, clear reconciliation history, or substitute generic service stop/restart for entry pause. The two request endpoints remain pending until supported backend and state-bound preconditions exist.

## Offline request binding foundation

`gold_ops_contract.py` validates exact release/state/evidence digests, fixed XAUTUSD demo scope, freshness and distinct prerequisites for entry pause, resume, restart and reconciliation. It is deliberately not exposed as an MCP mutation endpoint. Even successful synthetic preconditions return `operation_authorized: false` and `execution_effect: none`. Trusted state production, atomic recheck against real state, authenticated request routing, durable execution receipts, and runtime-specific executors remain mandatory. Do not pass caller assertions as trusted observations or route these intents through a generic service operation. Twelve synthetic regression definitions cover stale or changed observations, missing protection, unresolved reconciliation, wrong environment and unknown operations; execution of the consolidated test suite remains pending.

## Existing test worker receipt upgrade

The existing authenticated OperationManager already persists bounded result payloads, returns them from operation_status, and records unknown effects after interruption; reuse that mechanism instead of introducing another receipt ledger. The isolated worker now returns the test profile, observed checkout commit, exit code, aggregate unittest counts and explicit reason, without returning raw stdout or stderr. Missing required Admin test modules, empty/all-skipped suites, timeout, invalid reports and changed source cannot be marked successful. The child summary is structurally validated, not an independent signed test attestation. Seven additional regression definitions cover this change; consolidated testing and actual source checkout synchronization remain pending. Trusted Gold runtime observation production and operational executor integration remain unimplemented; administrative test receipts cannot establish Gold recovery or control success.
