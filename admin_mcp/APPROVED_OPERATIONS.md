# Approved administrative execution

## Scoped root host controller

`host_operations.py` adds a separate root socket, not sudo permission for the
source worker. Only the existing `recover-approval` controller UID may connect.
Before a mutation, root independently loads the exact immutable intent and
recorded production passkey approval, verifies the current resource plan, and
persists a one-shot claim in its private ledger. Controller and root receipts
preserve the returned effect and independently checked postcondition. An
interruption remains uncertain and the same approval cannot be retried.
When a controller loses the root reply, `operation_status` may reconcile a
completed result from the independent root ledger without sending execution
again. Root claim/completion times remain distinct from the controller's receipt
recording time. Missing or incomplete root receipts stay unknown.

For host operations, the gateway obtains a root-issued challenge and verifies
the same assertion independently in both controllers. Root binds its challenge
to the full intent/fingerprint and requires user verification against separately
root-provisioned public operator credentials. A fabricated gateway approval row
cannot satisfy the independent root ledger. Root keeps its own sign counters,
expiry, revocation checks and one-shot claims. No private passkey is provisioned.

Install the reviewed root-owned modules, `recover-admin-host.socket` and its
template unit. Provision `/var/lib/recover-admin-host` and `artifacts` as root
0700. Install `host-operations.example.json` as root0600 at
`/etc/recover-admin-v2/host-operations.json`; its allowlists intentionally start
empty. Add only explicitly reviewed resources. Do not add the source/test worker
to the socket's `recover-approval` group. No new HTTP route, plugin, shell or
persistent SSH credential is introduced.

Provision root0600 `/etc/recover-admin-v2/host-operators.json` from the production
operator's existing enrolled **public** records after policy/RP/origin checks,
using read-only access to the enrollment registry. Never import CI credentials.
Missing, disabled, changed or malformed trusted verifier records fail closed.
Update the gateway, browser assets and bootstrap from the same reviewed revision
before exposing these tools.

Use the committed `approval_gateway.py` production launcher, rather than an
untracked VM wrapper. It opens only the existing private production approval
registry under the dedicated approval UID, validates the existing Access key
cache, and binds rollback review/options/completion to the distinct protected
rollback signer socket. Missing signer authorization fails closed; the gateway
does not issue rollback authority itself. Deploying this launcher requires
reviewing the existing gateway configuration and restarting only the separately
authorized Admin approval service, never the trading engines or tunnel.

Build production bootstrap archives with `build_release_package.py OUTPUT
--repo CHECKOUT --revision EXACT_SHA`. This mode reads committed Git objects,
rejects symlink inputs, uses portable archive paths, excludes untracked/dirty
working files, and records `BUILD-REVISION.json`. A clean-looking checkout or
platform line-ending conversion must not substitute for exact committed bytes.
The older argument-free source mode is for development fixtures. Verify installed
root-owned files against the approved commit and manifest after installation;
neither packaging nor a green CI result proves the VM contents.

Service actions bind an exact unit, action and current service state. Restart
verification requires an active process with a changed PID. Configuration
changes bind a root-owned JSON file and an explicit finite list of permitted
non-sensitive keys and values. They preserve unrelated fields, retain a private
backup, verify read-back, and never implicitly restart a service. API credentials,
account IDs and authentication keys cannot be supplied through this interface.
Database handlers accept named, root-owned snapshot resources only; arbitrary
paths or SQL are rejected. Host cache cleanup is limited to named root-owned
flat directories and exact age-bounded inventories; it never vacuums journals.

`host_resources`, `engine_configuration`, `host_database_inspect` and root journal
aggregates are read-only. A named resource absent from the root policy remains
unavailable. Installing the module or registering these tools is not evidence
that production resources have been provisioned or that a host effect occurred.
Trading service actions/settings still require separate explicit user
authorization and their own exact passkey request; none are exercised during
installation.

The installed acceptance job runs isolated real SQLite claims and simulated
systemd/configuration/backup/retention effects, including expiry, replay,
interruption and failed postcondition checks. These tests are not evidence of a
production trading-service restart. Deployment/rollback of engine code and broker
account diagnostic exporters remain separate provisioning work.

## What changes

When the signed connector injects `OperationClient`, patching, commits, tests,
snapshot backups, source snapshots, dependency installation, cache cleanup and
configured restarts issue a transaction-bound passkey request. They no longer
claim execution by placing a V1 queue entry. `sync_source` requests an exact
commit in the separate operations checkout. `execute_operation` claims the
matching approval once, invokes the worker, and stores a durable result.
`operation_status` never repeats execution. Worker loss leaves `unknown`, which
requires diagnosis and a new approval; retrying the old request is denied.

`deploy_version` and `rollback_version` use the existing signed Admin release
controller with the serving session's exact source revision. They operate on
the Admin connector, not trading-engine releases. Independent rollback approval
continues to apply. Trading orders/settings and arbitrary shell commands are
not added by this change.

Approval review displays the operation, complete arguments and plan digest.
The digest binds the root-owned resource configuration and current relevant
resource state. The worker rechecks this binding under its execution lock.
Changed source, cache, snapshot data or configured targets require a new request.

## VM provisioning after review and deployment approval

Install all reviewed bootstrap modules and browser assets from the exact merged
commit. The signed connector package now includes `admin_operation_spec.py`.
Do not change only the MCP schema or copy unreviewed controller code in place.

Create a dedicated system account `recover-operations` with no login or sudo.
Provision `/var/lib/recover-admin-operations` and a standalone Git clone at its
`source` child. It must not be a symlink, Git worktree linked to live code, or a
copy of broker credentials. Provision `cache`, `artifacts`, `wheelhouse`, and a
dedicated test/dependency `venv`. Give the worker write access only to this tree.

The connector reads source as `tb2-admin`; if source inspection is needed,
provision parent/source traversal and read access using that group (for example
parent mode 0750 and source directories setgid 2750). Keep runtime, cache and
artifacts private to the worker. Set the signed session unit's root-provisioned
`TB2_ADMIN_SOURCE` to the new source path. The read-only Git helper explicitly
trusts only that administrator-configured source directory.

Install root-owned, non-group/world-writable `operations.json` from the example
into `/etc/recover-admin-v2/`. Its lists are deliberately empty. Add only exact
restart units, snapshot relative names, and offline wheel pins needed for the
intended operations. A wheel pin includes version, filename and SHA-256; install
uses offline `pip --no-index --no-deps --require-hashes` into the worker venv.
Provision dependency closure as separately pinned wheels. This does not install
packages into trading or connector runtimes.

Add `admin_operation` to the root-owned control policy's allowed actions. The
approval gateway and controller must share the existing production approval
database and production operator credentials. Do not copy CI credentials.

Install and enable `recover-admin-operations.socket` and its template service.
The socket belongs to `recover-approval`; its peer UID is checked by the worker.
The controller checks the worker's UID on replies. The worker's systemd sandbox
hides the approval ledger, rollback state, home directories and trading trees.
It has no capabilities and cannot gain privileges. Provision service-management
authorization separately for explicitly configured units; merely adding a unit
to JSON does not grant systemd permission. Never grant blanket sudo. Existing
trading-service restart authorization is not implied by this installation.

Deploy the signed connector upgrade using the established release approval
path, then rediscover tools. Check `admin_capabilities`:
`administrative_execution_connected` describes a registered route, not proof
that every resource is provisioned. Request/approve a harmless dedicated test
run, execute it, and verify its receipt from chat. Do not test on trades.

## Supported operation targets

| Operation | Target |
| --- | --- |
| apply_patch / git_commit | Separate worker checkout only |
| sync_source | Exact commit fetched from mkraja826/Tradebot2.0 into a clean worker checkout |
| run_tests | Worker venv and checkout; no broker or approval credentials |
| restart_service | Exact root-configured unit, subject to OS authorization |
| database_backup | Configured snapshot under /var/lib/recover-mcp-snapshots; consistent SQLite backup |
| create_snapshot | Filtered source archive; artifacts remain private |
| disk_cleanup | Explicit `operations_cache` profile; dedicated flat cache files only |
| install_dependency | Root-pinned offline wheel into worker venv only |

Host journal/package-cache cleanup is not implemented by `operations_cache` and
must not be described as completed. Artifact receipts contain a name and hash;
download/export remains a separate operator step. Test and command output is not
returned through the tool, avoiding raw log/credential disclosure.

## Remaining diagnostics provisioning

The Gold entry snapshot must be readable by its designated reader; the tool now
reports filesystem access limitations instead of raising an uncaught exception.
The sanitized Gold scan export and journal aggregate producer still require VM
provisioning. Do not infer 15-second scans from entry-boundary records or grant
the executor broad access to raw broker journals to make a diagnostic tool pass.
Keep those gaps explicit until fresh data is verified from chat.

## Validation

Portable tests cover binding, policy denial, expiry, replay, unknown outcomes,
registration isolation and configured resource checks. Linux acceptance uses
the actual systemd worker identity, socket, real ES256 passkey assertion and
separate approval ledger. A sentinel test asserts that the worker cannot read
that ledger. This never contacts a trading VM.
