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


## Verified resource and release audit (2026-12-09)

The operations checkout reports f2d494a700b183b9633d22414109e36423c6c053; the connected MCP reports 51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b. The active Admin release 354be2cbbd36ffc2e8ce1c8e61c0a89f2df9308b has a signed connector manifest (sequence 1796200712). The diagnostic publisher timer is active. These observations do not establish diagnostic freshness.

The Gold entry QA snapshot exists at /var/lib/recover-mcp-snapshots/gold-v2/entry_qa.sqlite, owned by recovertrading:tb2-admin, mode 0640. It is not a root-protected host-operation resource. Use a separately maintained protected snapshot for any future host backup registration, rather than changing existing exporter permissions or exposing a trading database. Existing operations cache and artifacts directories are owned by recover-operations, mode 0700; do not register these as root cleanup targets without a supported ownership/retention design. No approved configuration keys or dedicated root cleanup directory were established. Do not invent resource registrations or expose live trading settings just to make capability counts green.

Resource provisioning remains pending. Preserve the existing four host service registrations; no generic trading-service mutation permission was added. Distinguish the selected authenticated-connector authorization mode from optional passkey readiness. The current connector signature covers connector.pyz only; bootstrap, worker, exporter, and resource policy coverage must be independently established for the complete package. A connector signature alone must not be reported as approval of all those components.

The corrected isolated baseline comparison at 76365bb264670b81e069fc75b0a8307d62d786bc produced 435 baseline tests (430 passed, 5 skipped) and 483 candidate tests (478 passed, 5 skipped), zero failures or errors. SQLite resource warnings remained. Subsequent diagnostic semantics changes require a new candidate validation; previous test results do not certify a changed commit.


## Consolidated package and protected review adapter

The offline V3 envelope binds the connector, its legacy-format unsigned manifest, and the committed bootstrap archive under one domain-separated manifest. At 82c3dad847872cfa8f5d2688ed767900b9657cf7 a disposable VM build verified three artifacts, ten connector modules and 127 bootstrap files; all 17 targeted tests passed. The earlier template-unit path rejection was corrected without permitting arbitrary archive paths.

The bootstrap builder now emits deterministic gzip/tar bytes. The read-only vm_release.review_consolidated_candidate adapter checks the protected fixed staging directory, existing trusted release public key, exact active signed source revision, advancing sequence, V3 signature and artifact hashes; it detects changed source or manifest during review. It is not called by the existing activation or rollback controller and cannot authorize deployment. The staging path is a proposed fixed location, not an observed provisioned resource. Synthetic regression fixtures do not establish installation, runtime provenance or signing authorization.

The existing V2 controller verifies and switches a connector revision only. It does not atomically install bootstrap workers, dependencies, publisher units or configuration resources. Do not replace that controller, change its trust key or publish a V3 envelope as a V2 signature. A separately reviewed installation transaction and rollback procedure covering the entire package remain necessary. Gold-specific executor and trusted publisher gaps are unchanged. No active host or Gold engine changes were made.


## Host activation compatibility audit

At candidate 2a284dc230aedd3f921f0e8ef529a87e78323a14, the 35 package, review, rehearsal, staging and compatibility tests passed in a disposable unprivileged VM namespace. The protected staging code is not installed or provisioned on the active host.

A subsequent read-only host inventory found that the existing bootstrap BUILD-REVISION.json records 51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b. Of 125 paths in its PACKAGE-SHA256.json, 123 match and two differ. No listed paths are missing or unsafe. Both candidate files match the older recorded manifest, not the actual installed file:

| File | Installed SHA-256 | Candidate SHA-256 |
|---|---|---|
| host_operations.py | a41f114a874f1a1a64440e6613c196f7a0710d2b864ecb744a60bb4d238aab1f | 7da529e6bd0cd30e4d35b425c8aeb6b38c6559426d86a0417b1d90f90b78cc6d |
| shell_runtime.py | 54e74472867bf94781ee43d6496e61d81a951044c2132e773dd2ae6a37dde464 | bcc25c76c972fa922cfa61b8a8a1fe8333a45372c3fded9ee82707fe3c599094 |

AST comparison localizes differences in host_operations.py to service_state, Host.diagnostics, Host.effect and the added Host._diagnostic_counts method, and in shell_runtime.py to binding. This is a drift observation, not approval of the local modifications. Recover and review their provenance and behavior before integrating any needed corrections; do not simply copy host code, rewrite the old manifest, or replace the installed files with older versions.

The four installed template units recover-admin-v2@.service, recover-admin-v2-control@.service, recover-admin-operations@.service and recover-admin-host@.service match the bootstrap's systemd files. recover-admin-v2-approval.service, tb2-admin-tunnel.service and tb2-root-admin.service are not present in that installed bootstrap systemd inventory. The approval and tunnel units reference the fixed bootstrap path; the root Admin unit is separate. Before any coordinated host installation, independently identify the exact reviewed versions and service/rollback dependencies for these externally managed units and include them in the compatibility and health checks. No service unit content, configuration, permissions, or active release was changed.

This compatibility finding blocks replacing the current bootstrap as a single package. Resolve the two file provenance discrepancies and external unit coverage before designing a host switch; do not treat a successful fixture staging transaction as host activation readiness.


## Subsequent compatibility and validation checkpoints

- At afb52e0a61f3fd5529158a0106072a8f97fc432e the host diagnostic counting and one-shot receipt checks passed 13 of 14 tests, one root-only retention fixture skipped. The installed diagnostic-only allowlist expansion was deliberately not imported. Provenance of the local changes remains unresolved.
- At b63d7f81427da645fb04bd7e8c9c63f3ef880151 shell worker path binding was updated to recognize existing fixed read-only temporary-directory mounts and preserve the independent runner's original-path identity check. 49 of 51 tests passed, two opt-in root systemd cases skipped. The actual installed host unit drop-in is 60-host-cwd.conf; its configuration remains unchanged and the candidate has not been commissioned in that live namespace.
- At fc2214b5f6e1fc2480d2e95ec82c208de6a2d396 the fixed 12-unit dependency inventory passed five tests. Approval, tunnel and root Admin services were observed running with zero restarts. The first test run failed due to shared mock dictionary state; the fixture correction passed. The inventory does not prove all effective systemd dependencies or approve the baseline.
- At 9dbdffd7b8dace6247a62ca1724f7f1a03397e3d the package staging fix retained PACKAGE-SHA256.json. 42 tests passed, actual candidate had ten connector files and 131 materialized bootstrap files including inventory. Existing bootstrap verifier passed with disposable fixture path trust and test signing key only.
- At 586e46062972a87c1d0db51ef3a139a5325b9dc2 the worker rejects dirty checkouts and incomplete required Admin test sources; 17 tests passed. Actual operations interpreter exists, but actual checkout was f2d494a700b183b9633d22414109e36423c6c053, not this candidate. Production worker was not updated.
- At 352317ba32f118a5f89f2ce59a1df57f5a50a8d1 the existing release preview was upgraded to include the complete backend archive; 42 tests passed. Actual preview from packaged connector returned 12 connector members, 130 bootstrap payload files excluding inventory, three artifacts, integrity and syntax checked, unsigned and deleted after preview. This is not a retained candidate or authorization.
- At e0dc4f2be58802eb66e780da822d29f79a36dadc the disposable transaction model preserves the highest committed sequence across rollback. This is a rehearsal fix, not a change to the active controller. Full Admin regression is required for the updated candidate.

### Activation boundary

Private staging uses root-only directories and files intentionally. Existing connector, approval, and operation worker identities cannot run from these paths; they need separately verified runtime publication preserving appropriate protected readability. Do not make private staging world-readable or select a staged archive directly. The V2 controller currently authorizes a connector-only pointer change, and V3 signature verification does not replace its signature format or independent rollback authorization. The root-protected trusted installation path, backend/connector atomic coordination, service verification, externally managed unit baseline and rollback remain unsatisfied. Do not label offline regression as full deployment readiness. Finish the genuine installation and Gold backend/resource integration rather than add additional preview tools.


## Resource provisioning: actual supported targets

Full isolated Admin regression at e0dc4f2be58802eb66e780da822d29f79a36dadc completed with 537 tests, 532 passed, five skipped, zero failures/errors in 24.600 seconds (VM job 8ae8c9be2b874ee8a58f2a205394981d, exit 0). No production service effects.

On the actual VM, a read-only check of /var/lib/recover-mcp-snapshots/gold-v2/entry_qa.sqlite (815104 bytes at observation, uid 999, gid 986, mode 0640) as tb2-admin returned SQLite quick_check=ok and one table, scans. No rows were returned. tb2-gold-qa-export.service is a loaded oneshot with Result=success and ExecMainStatus=0, inactive after completion. This is not proof of snapshot freshness or broker reconciliation.

The existing operations worker policy has zero snapshot registrations, zero restart units and ten pinned dependencies. tb2-admin can read the QA snapshot; recover-operations cannot. The existing root host backup contract requires root-protected ancestors, which the exporter path does not satisfy. Registering that path directly under either current backup policy would therefore be incorrect. Do not change the exporter ownership, grant broad supplementary groups, or modify trading database permissions.

The existing operations cache is mode 0700, owned by its unprivileged worker, and empty. The root host artifact directory is root-owned mode 0700 and empty; it is durable evidence storage, not an expendable cache. The existing operations cache can be managed through its own scoped disk_cleanup operation, subject to its existing authorization and plan binding; no root cache registration is justified. No actual non-secret configuration resource with finite independently reviewed values has been identified. Do not create placeholder configuration or cleanup targets merely to increase the registered capability count.

For the coordinated release, the concrete database requirement is a dedicated, bounded, read-only QA snapshot export for an existing backup executor, preserving source ownership and access policy, with verified schema/integrity, age and provenance; register that exact published artifact only after the publisher and executor read access are tested. No new broker access, live database access or trading-engine mutation is required for this diagnostic backup. The policy registrations and publisher installation must remain part of the consolidated review; they were not applied on the host. The root backup operation, Gold recovery evidence, and Gold operational backend remain separate concerns.


## QA coverage and current Gold backend evidence

At 607dc69e5d7f7d7167b313a2e2089a6ab1eb6b70, 42 targeted tests passed in a disposable VM namespace. The one-shot QA coverage service passed systemd-analyze verify; a disposable copy of the actual QA snapshot produced 240 timing-only rows with scan detail excluded. The existing host backup handler passed a fixture test. Actual package verification found 12 connector files and 132 backend payload files. No production publisher, schedule, or resource registration was installed.

Read-only live Gold diagnostic check (epoch 1796833468, VM job a430f347b3ab4fe79f54b5d91b2cbb5d, exit 0): service_running=true, service_restarts=0, runtime_fresh=true, runtime_age_seconds=10.23, qa_fresh=true, qa_age_seconds=1.23, qa_scan_count=240, controller_status=unattributed_fill, execution_readiness=blocked. The existing publisher and consumer are readable by tb2-admin and its service completed successfully. The raw status schema includes controller status, management/execution status, attempted, scoring, post-entry observation and management data quality, but the observation did not provide a verified ownership or recovery record. No change to runtime or diagnostic publisher was necessary to make this observation.

The analytics performance_summary for XAUTUSD at epoch 1796833479 reports history_complete=false, recorded_fills=0, observed_history_only telemetry with position_count and open_order_count null, wallet unavailable_or_stale. These are evidence coverage limitations, not proof that no fills or open positions exist. The position_management_report reports a 29-episode reconciled subset explicitly scoped to the legacy research archive, not current December execution. Neither supplies authoritative evidence for the disputed December episode. Issue #146 remains open with a disagreement between earlier receipt interpretation and the owner's manual-close statement.

Actual operational integration remains blocked by unavailable authoritative historical attribution, not a missing diagnostic command. Keep the current status intact; obtain and independently review the complete exchange fill/receipt evidence, correct account scope and terminal state under issue #146 before assessing any supported recovery. Do not treat the historical subset, QA timing coverage, or fresh service health as verification of closure or permission to resume. No new controls, journal changes, trading settings or execution requests were made in this audit. Gold runtime/controller source files referenced by the installed release were not found at the consolidated branch paths; their exact committed provenance must be established before any operational code is integrated. No production activation has been performed.


## Reconciliation candidate scope and provenance check

Read-only VM inventory job a888e513a0ac4b16af548b18c8c696a2 completed exit 0. The active management-window-05 and retained reconciliation-08 contain 144 and 147 Python source/test files respectively. Relative to active, reconciliation-08 changes gold_v2_entry_qa.py, gold_v2_episode.py, gold_v2_mark_context.py and gold_v2_mark_runtime.py, and adds tests/test_gold_v21_entry_precision.py, tests/test_gold_v21_macro_observer.py and tests/test_gold_v21_published_context.py. No Python source/test files were removed. All 165 entries in the reconciliation manifest matched on disk. Its declared immediate base is macro-observer-07, not the running management-window-05, and its declared state is offline_precision_candidate_not_deployed. Thus the complete retained candidate is not a precision-only change against the running release.

Both revision.json documents explicitly report full_tree_is_git_revision=false. Their base_revision is 834240ef5bf076e96eee05a11b1e0ec1b3814040 and they identify multiple subsequent patch revisions. Do not label either tree as an exact Git commit. PR #147 is a narrow draft: the active gold_v2_episode.py Git blob f1d3ecff8e0c48baa3d3b724e654f671215c9477 matches the PR base, and the retained candidate episode blob 9ad1695e47564311eb4caffed7b07c4cccece3b2 matches the PR head. This establishes file identity, not complete release provenance or repair of the disputed historical episode.

Issue #146 remains open; PRs #147 and #148 remain open drafts. Prior independent review explicitly says the narrow precision patch cannot retroactively establish historical ownership and the evidence-packet helper does not authenticate or attribute fills. No additional authoritative exchange record has been obtained. Required input remains an independently reviewable, authenticated Gold demo account's complete order/fill history for the disputed episode, including linkage and terminal observations, and supported recovery review. Do not merge or deploy the retained full candidate as a narrow fix, mutate the journal, or force a trade. No production code, service, configuration or position was modified by this audit.
