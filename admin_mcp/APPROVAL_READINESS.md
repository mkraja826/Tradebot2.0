# Approval readiness — isolated dry run only

No production deployment is authorized by this document.

## Required before isolated VM installation
- Review all CI logs for the exact candidate commit, including existing offline tests.
- Pin and audit dependency versions and hashes; review trusted checkout and runner configuration.
- Use a separate unprivileged service, isolated database copy and loopback listener.
- Verify root-owned immutable code and policy, filesystem permissions, systemd sandbox and no sudo or deployment privileges.
- Configure a dedicated Access path and audience; verify signed subject, host, origin, key rotation and fail-closed cache expiry.
- Verify browser ceremony with enrolled operator, cancellation, expiry and replay.
- Confirm both trading engines remain unchanged and running; separately authorize any VM changes.

## Required before real administrative execution
- Bind repository, target environment, service and execution mode into the immutable signed intent and browser review.
- Separate dry-run and real execution ledgers; never promote simulated approval to real authorization.
- Implement independently protected executor and audit storage; SQLite write access is a trusted boundary, not cryptographic proof.
- Restrict executor to verified artifacts and explicitly authorized operations; no arbitrary shell or user-controlled commands.
- Verify revocation, concurrent processes, crash recovery and no automatic retry after claim.
- Independently review authorization issuance, IPC peer authentication, rollback, operational recovery and real passkey compatibility.
- Obtain separate explicit approval before any live execution.

Current code has no real deployment implementation. Hosted tests cannot establish operating-system privilege isolation or live ingress security.
