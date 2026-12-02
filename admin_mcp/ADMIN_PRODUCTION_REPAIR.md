# Admin production repair evidence and deployment gates

## Established cause (2 December 2026 UTC)

The consumed requests listed in the goal used `/tmp`. Root IPC creates a new
`recover-admin-host@` connection with `PrivateTmp=yes`. `shell_runtime.binding`
previously pinned the IPC process's `/tmp` inode, rather than the host runner's
directory. A read-only production probe requested two plans per identity:
normal and root `/tmp` digests changed; normal `/` digests matched. No job or
approval was executed by that probe. The deployed source checksum matched the
active `51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b` release.

`Host.execute` compares the newly computed plan before authorization/claim
storage and raises `PermissionError('host resources changed; new approval
required')` on mismatch. This explains the absence of root claims and shell
jobs. This exception path is established from verified source and observed
plan mismatch; a historical traceback for the two old requests is unavailable.
Their existing unknown receipts must not be rewritten or replayed.

For new requests only, the correction authenticates the immutable request before
creating the root claim, then evaluates resource preconditions before an effect.
A valid request whose resources changed receives a durable failed/`none`
precondition receipt. Invalid authorization creates no root claim. Once a host
effect starts, exceptions remain conservatively unconfirmed. This preserves
one-use authorization without inventing evidence for historical unknown claims.

The correction keeps PrivateTmp, capability bounds, identity checks, one-use
authorization and runner inode revalidation. Systemd supplies a fixed read-only
host-root bind for planning. No caller chooses this root. Missing, writable,
wrong-root or symlink views fail closed. The actual production sandbox probe
confirmed host `/tmp` device 34/inode 1, a different private `/tmp` inode, and a
read-only view without additional capabilities. Direct `/proc/1/root` access
inside the existing sandbox was denied; the implementation does not depend on it.

## Evidence and preservation

Cloud Shell retains `admin_namespace_plan_probe_v1-report.json` and
`admin_readonly_host_view_v1-report.json` under the existing private commissioning
directory. Latest probe key fingerprint:
`SHA256:S1TLJ4dVAGWSrONWuPhCgLNMowbIxslzK1m0qFufqj0`.
Created 13:31:50.180019, verified 13:32:00.692697, expiry 14:01:50,
cleanup 13:32:16.147717 UTC. Metadata absent, private key removed, no established
SSH and fresh authentication denied were all verified. This is not proof of
access to other principals' inaccessible OS Login profiles or projects.

At that probe, unchanged active PIDs were BTC 2388132, Gold demo 1518634,
Gold hybrid 1340983 and Gold shadow 1205199. No trading changes were made.
Dashboard/Admin were not restarted by the probe. Later health must be checked
again for final commissioning; these timestamps are not a continuing guarantee.

## Bootstrap deployment candidate

The connector archive omits root bootstrap modules. `install_shell_operations`
verifies already installed files; it is not an upgrade tool. The new
`bootstrap_upgrade.py` is a separate root maintenance candidate. It verifies a
domain-separated Ed25519 signed archive manifest against the existing release
key, exact commit, complete file inventory, independently observed target VM,
source manifest and increasing sequence. It rejects writable ancestors, ACLs,
hardlinks, symlinks, unlisted code and unexpected mount devices. It fsyncs staged
files/directories and a prepared journal before atomic Linux directory exchange.
The old tree is retained and its files are fsynced before exchange. An interrupted
exchange or fsync failure stays unreconciled and cannot silently be retried.
`inspect` reports observed content and journal separately. A distinct owner
`resolve` action requires the expected journal digest and observed revision,
reverifies both complete trees, the signed manifest and independently observed
VM identity, then establishes durability now without exchanging trees or
restarting services. Its record retains the original outcome as `unknown`.
It does not retroactively declare an interrupted operation successful.

Signed bootstrap manifest, canonical UTF-8 JSON with sorted keys and compact
separators:

```
version: 1
commit: exact reviewed Git SHA
sequence: increasing positive integer
archive_sha256: exact committed bootstrap archive digest
package_sha256: digest of its PACKAGE-SHA256.json bytes
target: independently verified project/zone/instance/instance_id
```

Signing domain: `recover-admin-bootstrap-v1` followed by NUL. Signing private
keys remain outside the VM. Root CLI accepts protected inputs only and requires
an independently supplied release public-key fingerprint. It does not grant
authorization, install units, update browser files outside bootstrap, restart
services, change cloud IAM, or activate the separately signed MCP connector.
Only an already authenticated owner maintenance session may invoke it.

Rollback additionally requires a distinct existing rollback key and a signed
five-minute, one-use authorization bound to root, source/target revisions,
independently verified VM identity and nonce.
Domain: `recover-admin-bootstrap-rollback-v1` followed by NUL. The authorization
also binds both complete package-manifest digests. `bootstrap_rollback.py`
provides the typed `rollback_bootstrap` intent and independent one-use issuer.
The existing protected socket accepts new bootstrap request/issue messages only
from its configured approval UID. The root consumer verifies the existing
independent public key and exact VM/revisions/manifests before exchange.

An offline maintenance issuer runs only as the existing `recover-rollback` UID,
reads its existing protected key/policy/database in that process, and returns
only public authorization/signature evidence. This avoids needing to restart the
old signer service merely to authorize the first bootstrap rollback. The root
CLI `rollback --operator OPERATOR` uses this path by default; `--signer-mode
socket` explicitly selects the protected socket client. There is no automatic
retry or fallback after an unconfirmed claim. Root verifies the installed signed
client inventory before invoking either dedicated UID.

Both trusted owner and independent signer policies must explicitly enable
`rollback_bootstrap`. Existing production grants do not enable it. The candidate
does not modify either policy, add a public endpoint/MCP tool, migrate a signer
database, import a passkey row, replace a trusted key or export a private key.
Actual production signer provisioning remains unverified; isolated fixture
signatures are not production authorization. Review the policy change and
confirm the existing private signer identity/key pairing before commissioning.

The candidate fails closed on unlisted bytecode caches. Inventory the installed
tree before deployment; do not delete caches or other files merely to pass this
gate. Root host and shell runner invocations now use `-B` to avoid generating new
bytecode in signed source trees. Existing derived artifacts need separately
verified safe cleanup while Admin is quiescent. Retain all production journals,
credentials, backups and rollback artifacts.

## Review gates still open

`INSTALLATION_SECURITY_REVIEW.md` remains HOLD. Owner deployment authorization
does not establish independent review or effective repository rules. GitHub
reported the current release branch unprotected, effective rules `[]`, and PR
123 reviews `[]` during this review. No repository/IAM settings were changed.
Require reviewed workflow/root-controller changes, effective protected-branch
rules and independent latest-head approval before production deployment.

The fixed host view is broader filesystem visibility inside root IPC for
directory metadata planning; it remains read-only and is used only by the
internal binding code. Review this boundary explicitly, including ProtectHome
interaction, mount topology and pinned descriptors. An attacker already able to
mutate root code/mounts remains outside the demonstrated guarantee.

Still required: reviewed production signer policy provisioning for bootstrap rollback, reviewed
Admin unit installation/reload and rollback choreography, release signing,
installed file/ACL/identity checks, health/rollback drill, actual ChatGPT shell
execution and durable receipts, every-tool acceptance matrix, diagnostics and
monitoring resource repair, disk review and final trading PID comparison.
Neither CI nor this document establishes production readiness.

## Fresh production preflight

The read-only `admin_release_preflight_dec2_v1` probe on 2 December confirmed
all 125 installed bootstrap files against both the approved manifest and exact
Git objects at `51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b`. No mismatch was found.
The active package's payload digest matched its manifest; a fresh independent
signature/health check remains required before deployment.

Production has no `/etc/recover-admin-v2/rollback.pub`, `/etc/recover-rollback`,
or `/var/lib/recover-rollback`. There is no provisioned signer key/ledger/policy.
This supersedes any assumption that an existing production signer can issue the
new bootstrap authorization. The owner grant still allows only `admin_operation`
and `upgrade_admin`; host resource lists are empty. There are 17 unlisted
`__pycache__` files. Preserve and review them before the strict inventory gate;
do not silently ignore them or claim their historical execution was verified.

The new `install_bootstrap_rollback.py` is an initial, create-only provisioner.
It requires an approved, externally signed bootstrap, pinned existing release
key and independently verified target VM before account/file mutation. It uses
a locked non-login dedicated account. Private key generation and subsequent
private-file verification occur only after dropping to that UID. Root receives
public key evidence only. It creates an empty ledger without enrolling any
credential or manufacturing approval rows. Existing or partial trust/state
causes rejection and is preserved for reconciliation. No service is started,
no SSH access is created, and the owner grant is not expanded. Initial Root
invocation must itself come from an authenticated maintenance session using
verified installer bytes; self-verification is not a substitute for that trust.

The signer unit now points to the actual V2 runtime/bootstrap. CLI entry points
explicitly establish their verified script directory under isolated Python;
subprocess entry-point tests must pass as well as in-process library tests.

At preflight, BTC/Gold remained active at PIDs 2388132, 1518634, 1340983 and
1205199; approval PID 2611323, tunnel PID 2618308 and dashboard PID 1332316 were
also active. Disk available space was 724398080 bytes. The dedicated operations
checkout was clean/detached at `3c4dc3e83f11202be3481e4bfbdbfdfdc6393215`.
No production application files were changed by this preflight.

The new temporary key `SHA256:kO1KbFjtk2mOnKSbL6h1g4ml4onlthRPGCRznA3Jdtc`
was created at 16:59:38.210813 UTC, verified at 16:59:46.919412 UTC and had
expiry 17:29:38 UTC. Cleanup at 17:00:02.188577 UTC verified metadata removal,
private-key removal, no established SSH and fresh authentication denial.
Evidence is retained in the existing Cloud Shell commissioning directory;
cross-project/other-principal audit limitations remain explicitly unresolved.

## Scoped diagnostic correction

### Initial signer provisioning attempt

The signed `877e46d0e93952a3024165984a8baed0f47d6e0f` candidate was staged
under `/var/lib/recover-admin-maintenance/candidate-877e46d0e939`. Both release
signatures and all 129 bootstrap entries verified on the VM. It was not activated.
Initial provisioning exited 1. A subsequent authenticated read-only connector
probe found no signer state, policy directory or public key. It found an existing
locked non-login UID 993/GID 983 with only its dedicated group and home
`/var/lib/recover-rollback`. The installer rejected this home because it accepted
only `/nonexistent`; no account profile is changed to get past that check.

The correction accepts exactly these two service homes while preserving UID,
locked-password, non-login-shell, dedicated-group and no-running-process checks.
The create-only provisioner still rejects existing or partial private state
before account inspection. Tests cover reuse without account-mutating commands
and rejection of other homes, interactive shells, extra groups, unlocked accounts
and live processes. Latest-head CI and a newly signed candidate are required.

Protected service PIDs were unchanged across staging. Temporary key fingerprint
`SHA256:n2U+9YhJMxG78uotMjX47txGweS7rOFWQU9CjRzvipQ` was created
17:54:12.943947 UTC, verified 17:54:22.013596 UTC, with expiry 18:24:12 UTC.
Cleanup at 17:54:40.400251 UTC verified metadata/key removal, no established SSH
and fresh authentication denial. Retain the failed maintenance report; do not
rerun its phase or overwrite the staged candidate.

The optional `diagnostic_units` policy list is separate from mutation `units`.
Existing policy files remain valid. A unit listed for diagnostics can return
only bounded journal counts/state; it is not authorized for start, stop or
restart. Unprovisioned monitoring returns `not_provisioned`; journal command
failure and permission denial are distinct sanitized results. BTC V3 logs use
this handler when an operations manager is connected, instead of granting the
connector account journal-group membership. Raw journal lines are not returned.
Production policy provisioning and actual connector checks remain pending.

`sync_source` deliberately checks out an exact detached revision. A detached
HEAD alone is not a defect. `switch_source_branch` already provides a distinct
approved branch operation with exact remote-head checks. The dedicated source
checkout must be inspected before choosing either operation. Similarly,
`release_status` verifies a staged signature before reporting health: failure
for an unstaged target is not proof that it was staged or activated.
