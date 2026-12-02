# Authenticated connector mode

The owner has requested removal of per-action passkey and browser approval
prompts. Authentication remains at the existing owner connector ingress and the
kernel-verified local IPC boundaries. This mode does not create an anonymous
shell endpoint, manufacture WebAuthn records, skip release signatures or permit
execution replay.

Trusted startup code reads the root-owned, non-writable-by-other-users file
`/etc/recover-admin-v2/connector-authorization.json`. No tool argument or
environment variable can enable this mode. Its exact fields are:

```json
{
  "version": 1,
  "mode": "authenticated_connector",
  "operator": "THE_EXISTING_CONFIGURED_OPERATOR",
  "actions": ["admin_operation", "initialize_admin", "upgrade_admin", "rollback_version"],
  "not_before": 0,
  "machine_id": "THE_VERIFIED_VM_MACHINE_ID",
  "transport_evidence_sha256": "SHA256_OF_THE_ACTUAL_TRANSPORT_AUTHENTICATION_REVIEW"
}
```

The example contains placeholders, not deployable authorization evidence. The
installer must verify the actual intended project/VM, current authentication
mechanism and an unauthenticated denial before enabling this policy. Record the
actual review digest and current epoch for `not_before`. Do not use a dummy hash,
assume an obscure URL provides authentication, or copy test fixture identities.

Administrative and signed-release requests return `ready_to_execute`, their exact
request ID and fingerprint, without an approval URL. Execution still checks the
owner, action, immutable intent, current resource/VM plan, request age, single-use
claim and durable receipt. Requests issued before policy activation are denied.
Rollback retains the independent signed rollback authorization and one-use nonce;
it no longer requires a WebAuthn assertion when this mode is configured.

Root host authorization independently reloads the same protected policy and
binds its digest into resource plans. A policy change invalidates prepared root
commands. Disabling the mode prevents reuse of its prior authority. Current
capabilities report the actual configured authorization mode.

This Admin policy does not itself enable BTC or Gold execution. Their account,
exchange, sizing, adoption, protection and commissioning checks remain separate.
Bot execution authorization must be updated and tested in the deployed bot's
actual revision; no historical risk, account identity or test evidence may be
invented to remove a passkey prompt.

Shell provisioning accepts the same root-selected mode only when its actions
include `admin_operation`. It then has no legacy passkey-registry dependency.
A malformed, wrong-host or wrong-owner policy fails closed rather than falling
back to a public passkey record. Without this policy, provisioning continues to
require the existing enabled production public record for the configured owner.

The passkey implementation remains available only for legacy deployments that
have not selected the owner-requested connector mode. Existing passkey and
enrollment data need not be deleted to stop prompting, and is not used as a
credential for connector-authorized claims.
