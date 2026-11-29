# First activation of the signed Admin V2 connector

The first release uses the distinct `initialize_admin` action. It never invents
an active revision or copies CI credentials. Existing upgrade and independently
approved rollback actions continue to require an exact active source revision.

## Prerequisites for the browser/VM operator

Review and merge this change before building an exact signed release. Verify CI,
installed bootstrap contents, ownership and release key against the reviewed
source. Preserve the SSH containment evidence and its documented scope gaps.
Do not touch trading engines, settings, positions or broker credentials.

Independently provision the production operator's passkey and authenticated
approval gateway. The gateway must be available before the connector's first
activation and share the controller's production approval database. Do not run
`ci/vm_acceptance.py` or use any test credential, software authenticator, test
Access issuer or fixture policy on the VM.

The root-owned control policy must explicitly allow `initialize_admin`. Install
the reviewed bootstrap files, including `vm_bootstrap.py`, and provision the
existing control and connector sockets with their dedicated service identities.
The controller still accepts requests only from `tb2-admin` using Unix peer
credentials. Signed releases and trust keys retain their existing protected
root-owned-path requirements. Do not pre-create `control/current`.

## Request, approve and execute

Run the following local client as `tb2-admin`, using the exact reviewed commit
in place of `COMMIT_SHA`:

```sh
sudo -u tb2-admin /opt/recover-admin-v2/venv/bin/python \
  /opt/recover-admin-v2/bootstrap/vm_bootstrap.py request COMMIT_SHA
```

Open the returned approval URL in the authenticated browser. Review the
`initialize_admin` action, full commit, fixed root and fingerprint, then approve
with the independently enrolled production passkey. The existing five-minute
intent lifetime and user-verification requirements apply. Execute the returned
request ID and fingerprint using the same client:

```sh
sudo -u tb2-admin /opt/recover-admin-v2/venv/bin/python \
  /opt/recover-admin-v2/bootstrap/vm_bootstrap.py execute REQUEST_ID FINGERPRINT
sudo -u tb2-admin /opt/recover-admin-v2/venv/bin/python \
  /opt/recover-admin-v2/bootstrap/vm_bootstrap.py status COMMIT_SHA
```

The controller re-verifies the release and absence of an active revision under
the activation lock, claims the exact approval once, atomically writes and syncs
the active revision, and checks a fresh MCP session. Existing V1 transport is not
automatically redirected. The operator must connect the plugin transport to V2
and verify `connector_revision` and read-only tools from ChatGPT before claiming
chat activation succeeded. This change does not add trading execution handlers.

## Interrupted installation

A failure after the approval claim is recorded as `unknown`; it is never retried
with the same approval. If no `current` entry was installed, obtain a fresh
request and passkey approval after diagnosis. If `current` was installed but
health failed, preserve it and inspect status/isolated service diagnostics. A
new initialization is refused. Use the existing separately approved upgrade or
rollback path after diagnosis; do not delete `current` to force initialization.
A malformed or dangling `current` entry fails closed and requires operator
diagnosis. First installation has no earlier release to roll back to.

## Verification and access cleanup

CI starts with no active revision and exercises unapproved rejection, signed
passkey approval through the HTTP gateway, first activation over the real
control socket, fresh MCP health, replay rejection, upgrade and independently
approved rollback on a disposable Linux host. Unit tests cover interrupted
replacement, failed health, duplicate first requests, invalid signatures and
ledger bindings.

For VM work, use only authorized temporary SSH with the agreed checked
30-minute expiry. Remove temporary access and close connections afterward.
Verify all four trading services remain running with unchanged process IDs.
Report any unavailable verification rather than claiming completion.
