# BTC V3 commissioning service

`recover-btc-v3-demo.service` runs a read-only authenticated Demo snapshot and
public-market decision scanner. It deliberately has no order transmission path
and no command-line or configuration flag that enables exchange writes.

It reuses `DemoTransport`, live candle validation, the weighted feature evaluator,
regime selection, product verification, the existing protection inspector and
the exclusive worker lock. Account and market failures are reported separately;
raw wallet responses, account identifiers and credentials are never logged.
Unavailable flow/depth/OI/macro inputs remain unavailable and are not replaced
with invented observations. Coverage thresholds continue to apply.

The unit uses a dedicated user, runtime, state directory and systemd credential
containing only the existing BTC API key/secret fields. Never point it at the
mixed BTC/Gold environment file. Credential provisioning must be done locally
on the VM without printing values. Preserve the original root-only credential
source and all Gold/Admin/dashboard dependencies.

The scanner can run continuously while execution commissioning is blocked. Its
health file distinguishes successful market evaluation from successful account
reads; a running PID does not imply execution readiness. Automatic restart only
restarts the read-only scanner. It never adopts or changes existing protection.

## Execution release gates still required

The existing offline request builders and simulated execution tests do not
constitute a commissioned autonomous execution engine. Do not change
`DemoHTTPExecutor(enabled=False)` or enable a writer as part of installing this
scanner. A separate reviewed execution release must complete and test:

- independent Demo UI or exchange export evidence binding BTC, parent and Gold
  identities; compare the BTC wallet identity with that evidence using only the
  existing BTC key, never main-account API credentials;
- settlement currency, available equity and any required FX normalization for
  the fixed 20x / 20% sizing contract;
- durable reconciliation and explicitly authorized adoption of legacy positions
  and protective orders without cancelling their exchange-side protection;
- venue acceptance of atomic initial protection and adaptive stop/TP changes,
  crash boundaries, ambiguous acknowledgements and duplicate prevention;
- fresh validated market feature coverage and integrated live execution tests.

Account evidence alone does not satisfy the remaining execution gates. An empty
subaccounts response from a subaccount key does not prove parent membership.
The documented parent-only API must not be queried using main-account
credentials for this installation.

## Tests

Run on Linux (the service uses `fcntl`/systemd):

```
python3 -m unittest discover -s btc_v2_research -p 'test_*.py' -v
```

No broker credentials are used by the regression suite. Retain the exact tested
commit, test summary and VM installation/cleanup receipts. Never describe this
read-only service as an autonomous trading deployment.
