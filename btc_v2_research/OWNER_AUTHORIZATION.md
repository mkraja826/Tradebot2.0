# BTC owner authorization without passkey prompts

This candidate implements the owner's request to remove per-action passkey
prompts. It does not remove connector authentication, verify a trading account
by assumption, enable production transmission or create a public execution route.

After verifying the actual authenticated administration transport and all four
commissioning gates for the exact revision, root provisions
`/etc/recover-btc-v3/owner-authorization.json` with these exact fields:

- `version`: 1; `mode`: `authenticated_owner`; `enabled`: true.
- `operator`: the authenticated owner identifier.
- `revision`: the tested exact deployed commit.
- `account_sha256`: SHA-256 of the independently verified BTC Demo account ID.
- `identity_binding_sha256`: the trusted account-evidence binding digest.
- `policy`: the exact existing BTCUSD-only Demo policy, including fixed 20x
  leverage, 0.20 allocation, adaptive protection and preservation of legacy
  positions until flat. No main-account or Gold authority is granted.
- `not_before`: the actual root provisioning epoch.
- `machine_id`: the actual intended VM's machine ID.
- `transport_evidence_sha256`: digest of the actual authentication inspection.

These are evidence requirements, not values to invent or copy from tests. Protect
the policy as root-owned, non-symlink and not group/world writable; permit only
the dedicated BTC worker's read access. Never store broker credentials in it.

Run the existing `demo_activation prepare` against real passed artifacts. In
owner mode it returns `ready_to_authorize` and no passkey challenge. Root invokes
`demo_activation owner-authorize` with that exact nonce. A real SQLite transaction
consumes the issued request once and durably stores an owner grant; no WebAuthn
assertion, credential or counter is fabricated. Publication uses the existing
atomic root-controlled grant path.

The provider reloads the protected owner policy at runtime and at the HTTP send
boundary. Disabling/removing the policy, changing the revision, account binding,
scope or policy digest, or expiry of a time-limited grant disables transmission.
Existing exchange protection remains in place. Continuous operation until
revocation still requires the durable independent account-evidence binding.

Installation must preserve the production journal and independently reconcile
current BTC positions and protective orders before execution is enabled. Run
regression and simulated lifecycle acceptance first. The owner authorization
path does not override these commissioning requirements.
