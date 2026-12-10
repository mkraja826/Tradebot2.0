# Gold operations single-release workstream

This candidate integrates review-package registration and verification with the existing authenticated Admin host ledger. It does **not** install, restart, resume, or submit orders. It does not change strategy or journal data.

## Provisioning contract

Root-provisioned inputs: `/etc/recover-admin-v2/gold-release-policy.json`, the pinned baseline under `/opt/recover-gold/releases`, the exact candidate at `/opt/recover-gold/review-candidates/<commit>/package`, optional detached Ed25519 signature beside the package, and a pinned Gold review public key at `/etc/recover-admin-v2/gold-release-review.pub`. The root-owned registry directory is `/var/lib/recover-admin-host/gold-release-registry`. All package and policy files require protected root ownership. Caller arguments are only exact commit and manifest digests.

Registration records a review candidate, never approval or deployment authority. Signature validation alone is not independent review.

## Remaining operational controls

Gold entry pause, coordinated checkpoint, deploy, rollback, reconcile, resume and post-deploy verification require a supported runtime control protocol. The existing engine has an account owner lock and management-first loop but no authenticated external entry control. Do not add dummy mutating endpoints or use generic shell to bypass that gap. Preserve existing Gold recovery candidate PR #152 and verify its exact composite source separately.

One eventual signed Admin deployment is the intended infrastructure delivery. Do not activate a partial candidate or confuse Admin connector signing with Gold engine release signing.

## Tool interface integration

All nine named interfaces are registered in the same Admin source candidate. Seven additional interfaces use a fixed, root-authenticated Unix socket at `/run/recover-gold-ops/control.sock`. Gold-only state, exact manifest and commit, fresh observations, operation-specific prerequisite checks, durable approval claims and bound postcondition receipts are required. No arbitrary command, unit, path or caller-asserted approval is accepted. Missing backend fails closed. The actual runtime backend must still be implemented, independently reviewed and commissioned; these interfaces alone do not establish operational control. The existing Gold runtime does not provide this socket. Do not sign or deploy the incomplete branch.

## Runtime entry admission primitive

The same candidate includes a protected root-owned Gold demo entry gate with exact release identity, a monotonic generation, compare-and-swap pause and a shared lock held for the entire entry dispatch. The root pause takes a nonblocking exclusive lock and refuses an in-flight entry. Missing, invalid or mismatched policy denies entry. Management must remain outside this gate. This primitive is not installed or connected to the running engine. Runtime integration, an authenticated backend that derives actual account and protection evidence, checkpoint/deployment operations and reviewed resume remain outstanding. No resume mutation is provided by the primitive.

## Exact offline runtime payload and checkpoint rehearsal

The tested isolated Gold runtime overlay is retained in this branch as review payload files, not an executable Admin tool. The baseline runtime Git blob is `08a9c9919803a115ad760e37cdccc64fdb761a2b`; the gated runtime payload is `e76feb6b5601143afaa9990b8aa794004f000858`, gate module `2d8f6a5567202d841be59d4d2a80e1a2b9e2bd26`, runtime integration test `ac47cf86d1b20753a6e0faac0858625fd55d915a`. The original unsigned Gold review manifest digest is `c34d0b4b4713e5c3bb2a739ca731b46176239648f906e7618de27c9947368c82`. This overlay requires a newly reviewed composite Gold manifest before registration; the existing three-file recovery registry policy cannot authorize the additional runtime changes.

The disposable checkpoint rehearsal has five passing tests. It does not prove quiescence of actual writers, multi-database atomicity or operational restoration. The latest observed active Gold process held write-capable order and episode journal descriptors; separate readers were also observed. Descriptor inventory is point-in-time evidence only. A real checkpoint requires a verified coordinated writer exclusion boundary, authoritative flat/no-order state and documented protection continuity. No live database backup or service switch occurred in this step.

The desired release delivery is one consolidated signing/deployment transaction after review; an Admin package signature alone is not a Gold release authorization. Do not activate this incomplete branch.

## Composite registry schema v2

The registry now supports exact composite review policies binding the original baseline manifest, original recovery review bytes, recovery commit and blobs, runtime overlay commit and blobs, and the complete composite inventory. The original recovery manifest is retained separately at the staged candidate directory as `recovery-review-manifest.json`; the package contains only source files and `composite-review-manifest.json`. Signature verification uses the distinct Gold composite review domain, with a separately provisioned public key pin. This does not imply an operational signature or independent approval; an eventual consolidated signing transaction must explicitly bind both Admin and Gold artifacts under reviewed trust policy. No signer or activation is installed by this change.

## Backend transport and claim boundary

The candidate contains a bounded root-peer backend dispatcher with strict Gold-only request schemas, an existing authenticated host-claim lookup, final state recheck under an adapter-owned exclusive boundary and a separate durable one-shot claim ledger. Ambiguous effects are never replayed. The test adapter is disposable and cannot establish real account state, checkpoint consistency or protective management. No operational adapter or daemon is installed. Before activation, independent review must establish exact claim-to-arguments binding, actual broker evidence, writer exclusion and verified operational handlers. Keep the branch unsigned until those requirements are met.

## Exact root claim binding

The root host receipt now persists a canonical digest of the operation and exact authorized arguments before any effect. Gold backend authorization compares that digest to the requested release, manifest and state, checks the operator and pending receipt, and rejects legacy unbound claims without inventing historical evidence. Registry registration receipts now use the existing host success schema while retaining review status. This is a source-level security change; no live ledger migration has run.

## Authenticated read-only demo reconciliation probe

The retained probe is tested against the actual Gold demo account using verified composite candidate code, GET-only broker requests, read-only SQLite connections, and the Gold service identity. Verified fresh result: account identity true; flat; no active orders; complete fill history; two historical protective legs; one authenticated reduction; recovery replay closed; zero unresolved orders and pending management; one outstanding local episode before and after the probe. The two broker snapshots agreed. Journal consistency and exclusive writer control remain unverified. This module is not yet connected to the operational backend socket and cannot authorize or execute operations. No trading journal changes or exchange mutations occurred. Actual source blob: 0b65cbfbe89dd116591c92f9995f8b7e21279f60.

## Read-only backend adapter

Connects the Gold evidence probe to the backend observation contract with a provisioner-pinned release identity. It maps only fresh, scoped, consistent exchange evidence to demo identity, complete fill history and historical attribution. A closed replay is not a repaired journal; the adapter always denies claims of exclusive writer control, in-flight exclusion, deployment and resume capability. No effects are implemented. Tests verify that every mutation plan remains blocked, even if the probe includes unsupported positive flags. No operational socket or daemon has been installed.

## Maintenance checkpoint copy primitive

The checkpoint primitive checks fixed journal inventory, account ownership, DELETE mode, absence of SQLite sidecars, disk space and a trusted maintenance boundary. It pins read transactions on all three journals, copies to private incomplete staging, checks each copy with SQLite quick_check and verifies source identity and digests. Only then does it publish a checkpoint manifest. It does not authorize restoration or assert logical cross-database consistency. The maintenance guard is not implemented for the active Gold runtime; a real checkpoint remains blocked until actual writer exclusion, fresh flat broker state, and maintenance authority are verified. No service changes or live database backup were attempted.

## Single Admin envelope / Gold package binding

The exact 165-file Gold composite review is pinned by GOLD-REVIEW-BINDING.json inside the committed Admin bootstrap. Its complete manifest digest, baseline, recovery and runtime overlay digests are included in the existing Admin envelope hash chain. The new verifier checks the Admin envelope with the existing trusted Admin key, then verifies the external Gold package against the bound policy. A second independent Gold signing key is not required for this review binding. The legacy registry's standalone signature path and the operational installer are not yet converted to this trust model. No real signing or activation occurs. Review-only Python payloads and the disposable checkpoint fixture are excluded from both bootstrap build modes.

## Registry verification through the Admin envelope

For a v2 composite Gold policy without a standalone key, the registry now verifies a locally provisioned exact Admin commit, sequence and manifest digest under the existing Admin release public key. The embedded Gold policy must exactly equal the independently provisioned Gold policy. Both the external Gold inventory and envelope are checked. Missing Admin policy leaves the review unsigned; configured mismatches fail closed. Legacy detached signature verification is preserved. Registration still cannot authorize deployment. No real policy, key or signature was created or installed.

## V3 source compatibility

The currently installed signed V3 source ba262737712032991e04ecac6e0eb9abd34a5d63 requires a pinned earlier bootstrap inventory for rollback verification. All other revisions retain the current required inventory. The existing migration installer can accept an exact V3 source only when the retained recovery snapshot includes the complete signed envelope and a byte-identical installed bootstrap; V2 compatibility is preserved. The approval and independent rollback requirements are unchanged. Actual V3-to-V3 installation remains uncommissioned, including the independent console and Gold backend requirements.

## Fixed Gold release selector

The observed active unit uses the final zzzzzz-recover-gold-project.conf override. The new selector primitive reuses only that file, validates a fixed stopped source, exact old digest, reviewed target and held maintenance guard, writes the new selector atomically, reloads systemd and verifies the resulting effective directory and argv. Forward selection explicitly supplies the release-bound entry gate arguments. Reverse selection restores the prior baseline bytes but never starts it. A selector receipt does not prove runtime health or deployment. The live maintenance guard, signed target materialization, gate provisioning and start/resume orchestration remain required. No live selector changes were attempted.

## Cooperative maintenance integration

The existing account owner lock is held across a stopped-service check, journal handle scan, and fresh GET-only demo evidence. Checkpoint and selector primitives share this guard. This integrates the currently observed one outstanding terminal replay case without claiming logical journal consistency or immunity to uncooperative writers. Tests use real flock and disposable journals, simulated systemd and broker evidence. The active old runtime has no entry gate; a safe initial stop/freeze and independent writer-exclusion proof remain commissioning requirements. No live stop, switch or broker mutation occurred.

## Paused runtime startup and gate transition

The existing release selector module now provisions only a missing or matching paused gate using its stable lock inode. Startup holds the gate's exclusive lock, verifies the stopped selected release under the cooperative maintenance boundary, releases the owner lock for runtime acquisition, starts the fixed service and checks effective runtime identity. Startup never unpauses entries. Resume is a separate exact gate-state CAS requiring a trusted independently verified readiness provider. This provider and actual daemon commissioning remain outstanding; simulated callbacks do not prove live readiness. No live startup or resume was performed.
