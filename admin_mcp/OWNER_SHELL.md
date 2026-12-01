# Owner-authorized shell administration

This candidate extends the existing connector. Deployment and live acceptance
are not yet verified. Do not treat tool registration or dispatch success as
proof of completed execution.

`shell_prepare` accepts exact UTF-8 Bash script bytes, an absolute working
directory, `user` or `root`, a timeout and an output bound. It prepares an
`admin_operation` transaction. The existing gateway and independent root
WebAuthn verifier both check the transaction. `shell_execute` accepts only its
request ID and fingerprint, consumes approval once, and dispatches asynchronously.
Changed scripts, identity, policy, VM or working-directory inode require a new
approval. Bash substitutions written in the approved script remain legitimate
script syntax; the protection prevents replacement of the approved payload.

`shell_status` reports the durable job receipt. `shell_output` reads separate
stdout/stderr pages (base64, byte offsets, at most 2048 bytes). `shell_history`
returns at most five owner-scoped receipts per page. `shell_cancel` prepares a
separate exact cancellation transaction; approve it and call `shell_execute`.
`shell_capabilities` reports actual provisioning, identities and resource bounds.

The user identity is `recover-shell`, with its own group, no broker groups and
`no_new_privs` in the child process. Root commands run as UID 0 in the host
namespace through a transient systemd service. This intentionally supports
packages, firewall changes, systemd, databases and arbitrary maintenance without
a command allowlist. Each privileged script requires explicit passkey approval.
No SSH key, public shell HTTP route or unauthenticated root listener is created.

Root administration is powerful: an approved root script can change services,
read credentials, alter audit files or create independent services. The journal
is durable across ordinary failures, not tamperproof against authorized root.
Timeout/cancellation kills the job control group; separately created services
must be explicitly stopped. Script hashes do not pin files downloaded or read
by that script. Do not approve commands affecting BTC, Gold, positions or broker
settings without their separate explicit trading authorization.

Output is filtered before persistence. Configured private credential files
provide known-value redaction; credential lines and private-key blocks are
suppressed. Raw output is never deliberately journaled. This cannot guarantee
redaction of arbitrary obfuscated or unknown secrets emitted by an approved root
program. Never embed credentials in scripts or tool arguments. Scripts remain
private in the approval database and root-owned sealed job records.

## Deployment gates

1. Review and commit the entire candidate, run regression/security tests and Linux
   systemd lifecycle acceptance. Record exact commit and CI evidence.
2. Build the bootstrap using `build_release_package.py --repo REPO --revision SHA`.
   Build/sign the exact connector through the existing external signing process.
   Retain private release keys outside the VM.
3. Present the exact commit, package manifest SHA-256 and changes for deployment
   approval. Verify installed root-owned files against that manifest.
4. After approval, install reviewed bootstrap assets through the existing release
   procedure. Preserve ingress protections and existing passkey registry. Do not
   restart trading, dashboard or feed services.
5. Provision the root-owned policy `/etc/recover-admin-v2/shell.json`. Its exact
   fields are version=1, enabled=true, root_enabled (explicit approval), target
   (project, zone, instance, instance_id), user=`recover-shell`,
   maximum_timeout_seconds (1..604800), maximum_output_bytes (1..1048576).
6. Run `install_shell_operations.py --approved-revision SHA --manifest-sha256 HEX
   --reviewed-policy ROOT_PRIVATE_FILE`, supplying privately reviewed
   `--redaction-file` paths where needed. The installer verifies GCE metadata,
   machine identity, public verifier enrollment and package hashes. It does not
   restart services. Provision the existing host socket using its reviewed
   installer if it is absent; do not infer it exists from connector tools.
7. Activate the signed connector through the existing passkey release controller.
   Verify `connector_revision`, health and `shell_capabilities` from chat.

## Harmless live acceptance after deployment approval

Prepare and passkey-approve each exact script separately:

- User: `id -u` in `/`, verify the dedicated nonzero UID.
- Root: `id -u` in `/`, verify UID 0.
- Multiline: `printf 'out\n'` then `printf 'err\n' >&2` then `exit 7`.
  Read both streams and the durable exit-code receipt.
- Async: `sleep 120`; observe running status, prepare cancellation, approve it,
  execute cancellation and verify terminal receipt plus absent processes.
- Prepare another harmless transaction, attempt execution before approval,
  approve once and execute, then verify replay rejection. Try an altered
  fingerprint and verify rejection. No modified command can be supplied to
  `shell_execute`.
- Verify history and receipts after connector reconnection. Exercise timeout,
  interrupted runner and restart recovery without repeating consumed requests.

Record request IDs, job IDs, timestamps and redacted outcomes. Do not claim live
acceptance from unit tests or claim completion from dispatch receipts.
