# BTC V3 activation and legacy recovery

The commissioning service defaults to read-only. This deployment does not place,
amend, cancel or close orders. Gold, Admin, dashboard and feed services are outside
its installation and runtime scope. No main-account credentials are used.

## Persistent broker reconciliation

The runtime now independently journals authenticated BTC84 order history and fills
in the account-bound production SQLite database. Complete overlapping windows
advance a durable watermark atomically with fill insertion. Fill IDs are unique;
changed economics for an existing ID fail closed. Long-lived protective orders
are re-read by the exact order ID linked from a new fill, because broker order
history filters order creation time rather than closing time. Thus a stop filled
after its original adoption remains auditable after the active position clears.
The initial collection window is24hours; its actual start is recorded. Extended
outages catch up in bounded day windows, with transmission blocked while behind.
Readiness requires a watermark no older than90seconds. Restart and overlapping
reads do not duplicate fills. Reports hash raw IDs and explicitly disclose that
funding is not collected; they do not claim complete netPnL or profitability.

## Durable recovery

Before a BTC-only restart, back up the production SQLite journal with SQLite's
backup API while the BTC worker is stopped. Record absence if no journal existed;
never call an empty file a historical backup. Retain the old unit and revision.
Adoption requires two authenticated, account-bound snapshots at least ten seconds
apart with unchanged position/order fingerprint and verified exchange protection.
Reopen the same production journal and reconcile before starting the worker.

Original risk requires the exact retained legacy client ID, a closed broker entry
with its original attached stop, and linked fills whose total size and weighted
entry equal the current position. Current stop distance alone is insufficient.
`demo_legacy_risk.establish` verifies these facts. `Engine.attest_legacy_risk`
records the proof hashes and original risk only after stable production adoption.
History/fill pages must be complete, BTC84-only and read using the BTC Demo key.
Keep raw broker evidence in a root-only backup, never in GitHub or chat.

If proof is unavailable, the durable `preserve_until_flat` policy blocks **all**
mutations of the legacy position, including exits and additions of TP, even with
an otherwise valid activation grant. Existing broker protection remains intact.
Missing or ambiguous protection is a blocker requiring separate operator review.
No historical risk is inferred or reset. After two authenticated flat snapshots
at least ten seconds apart and zero remaining orders, recovery clears this legacy
state. Only then may a separately activated engine consider new entries.

## Autonomous authorization

`demo_activation.AuthorizationProvider` is wired into the production runtime and
the final HTTP boundary. It verifies a transaction-bound, UV-required WebAuthn
assertion over an exact autonomous policy, revision, account hash, evidence hashes,
nonce and expiry. Root-controlled `/etc/recover-btc-v3/activation.json` and
`operator-passkeys.json` are required. No environment variable or enable flag can
substitute for approval. Missing verifier dependencies also fail closed.

Only public operator credential material is provisioned. No passkey private key
is copied or created. Existing Admin enrollment must be inspected and any public
credential export reviewed; do not modify its service, registry, routes or tunnel.
The BTC ledger tracks its own monotonically increasing counters and atomically
consumes each nonce, including authenticators with zero signature counters.
An assertion rejected for signature, origin, RP, UV, scope or expiry leaves the
request unconsumed. If publication fails after approval, `export` republishes the
same durable grant without reapproval or extending its original expiry.

Root provisions the existing public COSE credential ID/key, enabled status and
counter under `credentials` in `operator-passkeys.json`. Use mode0640, owner root,
group recoverbtcv3 and root-controlled parents. Keep the issuance ledger0600.
Never supply test credentials in production. The installed passkey dependencies
are separately hash-locked in `requirements-auth.txt`.

Four root-controlled artifacts (`execution_acceptance.json`,
`account_isolation.json`, `position_recovery.json`, `sizing.json`) must each contain
`passed: true`, the exact `revision`, and actual verification evidence. Their
hashes bind the review; a hash is not evidence that a check passed.

The isolated browser service is now implemented in `demo_approval_web.py` and its
actual browser asset has a separate Node regression suite. The service binds only
127.0.0.1:18769 as recoverbtcapproval and holds no exchange credentials. It verifies
Cloudflare Access signatures and enrolled operator subject before serving even
static assets. It validates the exact root review and UV-required assertion, then
spools one bounded assertion in its private directory. HTTP cannot publish grants.
The root verifier independently consumes the nonce and publishes the scoped grant
only after the final operator ceremony. A single grant supports multiple distinct
transactions until expiry/revocation; the journal still prevents duplicate sends.

`python -m btc_v2_research.deploy.install_approval --expected-revision EXACT_SHA`
provisions the public verifier from the existing Admin registry using read-only
SQLite, matching the configured operator, RP, origin and Access subject. It does
not copy API keys or mutate the Admin registry. Existing disabled BTC credentials
remain disabled. Only the isolated BTC approval service is installed/restarted.
No Admin gateway or tunnel is modified by this installer.
The BTC configuration directory is root:recoverbtcv3 mode0750 so the two BTC UIDs
can traverse to their separately group-readable public files. It is never group
writable. API credentials and the issuance ledger remain root0600; the approval
unit additionally makes those paths and the trading journal inaccessible. A real
separate-UID Linux CI test verifies public reads and denial of private reads.

Publication through the existing Admin tunnel is separately reviewed in
`deploy/BTC_APPROVAL_ROUTE_REVIEW.md` and must be separately authorized. Until its
identity policy, ingress and external behavior are verified, the public approval
URL is proposed, not ready.

Prepare, without activating:

```sh
sudo /opt/recover-btc-v3/venv/bin/python -B -m btc_v2_research.demo_activation prepare \
  --revision EXACT_TESTED_SHA --artifacts /etc/recover-btc-v3/acceptance --duration 3600
```

The root review file must be owned root, group recoverbtcapproval, mode0640. The
installer adjusts the existing review's read permissions; root must preserve these
permissions when replacing it with a newly issued request. The exact URL includes
the canonical request SHA256 in `?request=`. The browser independently verifies
the displayed request hash and domain-separated challenge before enabling its
passkey button. It must display the full request and obtain `navigator.credentials.get`
at `https://tradingbot.micirql.com`, RP `tradingbot.micirql.com`, with the returned
challenge, expected credential and `userVerification: required`. **Preparing a
request does not provide a browser endpoint.** An approved protected approval UI
supporting this BTC action must exist before asking the operator to approve.
Do not reuse the unrelated Admin upgrade action or bypass passkey verification.

Only after separate activation approval, root imports the operator's assertion:

```sh
sudo /opt/recover-btc-v3/venv/bin/python -B -m btc_v2_research.demo_activation approve \
  --revision EXACT_TESTED_SHA --nonce EXACT_REVIEWED_NONCE --assertion /root/btc-assertion.json
```

The assertion file must also be root-controlled. The grant lasts at most24hours
(default1hour) in timed mode; approval itself expires after5minutes. Provider verification runs
again before each operation and at the HTTP boundary. Expiry or revocation blocks
transmission; a claimed ambiguous operation is reconciled, never blindly retried.
Deleting/revoking a grant is an operator action; grants cannot authorize cancellation.

For the explicitly requested continuous autonomous Demo operation, root may use
`prepare --continuous` instead of a timed execution lease. Version2 review then
states `lifetime: until_revoked` and `execution_expires_at: null`. This is an
explicitly displayed scope requiring its own valid operator passkey signature;
changing a timed grant into continuous mode invalidates its existing assertion.
Continuous mode requires the digest of the independently commissioned account
binding. The original UI observation timestamp is never refreshed or invented.
Only an active signed grant matching that exact root-controlled binding can
continue using it beyond the initial24-hour commissioning window. Every wallet
read still verifies the current credential's BTC account against that binding.
Changing the parent/Gold/BTC IDs, revoking the binding, disabling the operator
credential, removing the grant or changing the deployed revision disables access.
An unsigned JSON flag cannot extend evidence validity. Without a valid signed
binding grant, the original24-hour identity-evidence limit remains unchanged.

The review explicitly covers BTCUSD product84, verified BTC Demo account only,
20× leverage,20% equity margin allocation (with available margin/fees checked),
adaptive SL/TP and the legacy policy above. Every new entry still requires fresh
identity/evidence, sizing, quote, strategy, coverage and recovery gates. Public
feed observation does not prove exchange-wide completeness. Macro/positioning
features unavailable from the current feed must be reported as unavailable.
