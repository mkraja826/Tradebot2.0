# Production acceptance ledger — incomplete

Scope: 53 registered administration tools plus `connector_revision`. This
inventory was derived from the candidate registration code, not a successful
production MCP session. Registration, mock handler calls and CI do not count as
production acceptance. Record exact request/job/receipt IDs and observed output
here after actual ChatGPT execution. Do not replay the two consumed historical
requests in the objective.

At the last production diagnostic, connector/bootstrap were both
`51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b`. The current Codex session's connector
invocation returned `Unknown tool`; it cannot establish live acceptance. The
previous ChatGPT session reported successful preparation/capabilities and failed
execution. No production execution row below is marked passed.

| Tool | Required safe exercise and evidence | Production status |
|---|---|---|
| connector_revision | Actual chat response matches signed active release and installed bootstrap manifest | Pending fresh session |
| source_branches | Read dedicated checkout branches; compare authenticated worker view | Pending |
| switch_source_branch | Isolated checkout; exact remote head, readable result and durable receipt | Pending isolated fixture |
| run_test_profile | Isolated credential-free profile; actual exit and durable effect | Pending |
| start_service | Disposable Admin acceptance unit only; PID/state and receipt | Pending isolated fixture |
| stop_service | Same disposable unit only; stopped state and receipt | Pending isolated fixture |
| configure_engine | Disposable non-trading JSON resource; backup, exact patch and unchanged unrelated fields | Pending isolated fixture |
| backup_host_database | Dedicated fixture snapshot; consistent backup, integrity and receipt | Pending isolated fixture |
| cleanup_host_cache | Dedicated disposable flat cache; only approved aged files removed | Pending isolated fixture |
| btc_v3_health | Read only; compare actual service PID/state without restart | Pending |
| btc_v3_logs | Read-only diagnostic policy; sanitized aggregates, no raw secrets or mutation grant | Pending provisioning |
| btc_v3_qa_report | Fresh sanitized existing export; independently verify age/schema | Pending |
| service_inventory | Compare discovered exact units against systemd read only | Pending |
| source_revision | Compare actual dedicated checkout HEAD; no trading source changes | Pending |
| gold_v2_entry_journal | Read dedicated safe snapshot; distinguish permission/unavailable from empty | Pending snapshot access review |
| gold_v2_qa_report | Fresh dedicated sanitized export; do not infer export contents | Pending exporter provisioning |
| admin_capabilities | Actual chat lists paths/mode; compare independent provisioning | Historical preparation only; fresh check pending |
| service_diagnostics | Exact read-only units; empty/readable/unavailable/unprovisioned distinct | Pending corrected deployment |
| server_health | Read uptime/load/memory/disk; compare independent measurement | Pending |
| disk_usage | Read actual filesystems/top-level sizes; preserve journals/backups | Pending |
| disk_cleanup | Disposable operations cache only; exact approved inventory and receipt | Pending isolated fixture |
| list_files | Read tracked safe paths as connector UID from actual source checkout | Pending |
| read_file | Read approved committed non-sensitive fixture; deny secret/path escape | Pending |
| apply_patch | Dedicated fixture checkout only; exact bounded patch and receipt | Pending isolated fixture |
| service_status | Read PID/state; no service action | Pending |
| service_logs | Sanitized aggregate; permission-limited distinguished from empty | Pending |
| restart_service | Disposable Admin acceptance unit only; changed PID, active state, receipt | Pending isolated fixture |
| git_status | Actual connector/worker checkout agreement and reader permissions | Pending |
| git_diff | Dedicated fixture changes; names/counts only; no credential-bearing diff | Pending isolated fixture |
| git_commit | Dedicated fixture checkout only; exact resulting commit and receipt | Pending isolated fixture |
| run_tests | Credential-free environment; exit/effect agree with durable receipt | Pending fresh test; historical effect gap retained |
| deploy_version | Reviewed signed Admin package only; request scope and independent health | Pending review/signing |
| install_dependency | Disposable worker venv; reviewed offline wheel/hash; no trading runtime | Pending isolated fixture |
| database_inspect | Safe configured snapshot only; read-only schema, no live SQL | Pending |
| database_backup | Dedicated fixture snapshot; consistent backup and receipt | Pending isolated fixture |
| create_snapshot | Dedicated source fixture; exact inventory and recoverable artifact | Pending isolated fixture |
| rollback_version | Separate authorized signer; valid/replayed/expired denials and health | Pending production authorization/provisioning |
| audit_history | Durable claims/effects; legacy gaps remain explicitly unknown | Pending fresh read |
| shell_prepare | New user and root requests; exact script/cwd/identity/limits | Historical preparation succeeded; fresh check pending |
| shell_execute | New requests only; whoami/id/hostname for user and root, job and receipt | Failed on installed /tmp; correction not deployed |
| shell_status | Actual queued/running/terminal states and exit codes; no execution retry | Pending |
| shell_output | Actual stdout/stderr, bounded offsets, truncation and redaction | Pending |
| shell_cancel | Harmless sleeping job; transaction-bound one-use cancellation, no orphan | Pending |
| shell_history | Actual owner-scoped durable jobs, including completed/cancelled/timeouts | Pending |
| shell_capabilities | Actual protected host view, provisioning, owner mode and root policy | Historical capability only; corrected check pending |
| host_resources | Read-only vs mutation policy reported separately; no implicit trading grant | Pending provisioning |
| engine_configuration | Disposable configured resource; non-sensitive allowlisted values only | Pending isolated fixture |
| host_database_inspect | Dedicated snapshot; integrity/schema only, no live trading access | Pending isolated fixture |
| sync_source | Dedicated isolated checkout; exact commit, reader permissions and truthful receipt | Pending fresh verification |
| execute_operation | Scope/expiry/replay denial; result agrees with durable independent receipt | Pending |
| operation_status | Reconcile completed root evidence without execution; retain absent evidence as unknown | Pending |
| request_release | Exact signed/staged Admin source/target; deny unstaged target honestly | Pending |
| execute_release | Exact reviewed transaction once; installed revision and independent health | Pending review/signing |
| release_status | Signed staged package; active/healthy correspond to actual serving revision | Pending fresh verification |

Additional shell lifecycle evidence must cover nonzero exit, stderr, bounded
output, timeout, cancellation, duplicate request denial, interrupted dispatch and
restart recovery. Test jobs must be harmless, explicitly bounded and isolated
from trading data. Systemd fixture tests cover these properties separately; no
fixture signature, credential, receipt or process output may be labeled a
production observation.

Final acceptance also requires verified release/bootstrap rollback, root-owned
file integrity and effective permissions, temporary SSH revocation, actual
disk/memory measurements, and unchanged BTC/Gold PIDs. All remain open until
their exact authoritative evidence is recorded.
