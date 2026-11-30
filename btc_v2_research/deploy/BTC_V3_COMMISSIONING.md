# BTC V3 consolidated execution and commissioning

The commissioning service remains **read-only**. `Engine` implements authenticated
Demo submission, atomic entry SL/TP brackets, reduce-only exits, protection
placement and in-place SL/TP amendments. Default authorization denies all actions;
the default HTTP executor disables transmission. No service CLI flag or environment
variable enables writes. Do not inject an enabled executor or authorization
provider until a separate transaction-approved execution activation is complete.
The provider receives `(action, snapshot, transaction)` and must verify the exact
fingerprint binding account, product, event, target order and order fields. It is
checked before durable preparation and again before the single journal claim;
validation must not consume an approval twice. No provider or permit is provisioned
by the commissioning service.
Simulated acceptance is not live venue order acceptance.

## Recovery and ownership

`RecoveryJournal` extends the original account-bound durable journal and commits
`uncertain` before transmission. Timeouts, mismatched acknowledgements and receipt
failures are never automatically re-sent. Recovery queries the exact order/client
ID, including closed and partially filled orders. Absence is not rejection.
Reserved, definitely unsent intents require review after restart rather than replay.

Legacy adoption performs no exchange writes. An operator reviews the fingerprint
of two authenticated snapshots at least ten seconds apart. Both must contain the
same BTC position and unique full-size, reduce-only, mark-triggered stop. Any TP
must match side, size and trigger constraints. Ownership and position state commit
atomically. The VM commissioning service never automatically adopts positions.
The fingerprint also binds any independently recovered original risk distance.
If that historical risk is unavailable, adoption can preserve ownership but
adaptive management remains blocked; a trailed stop is not invented as original risk.

New parents carry SL and TP atomically. A signed parent re-read and unique exact
child trigger/side/remaining-size matches establish bracket ownership; ambiguity
blocks management. Partial entries are never retried. Open parents block later
writes while recovery continues. Reversals or unaccounted size increases block.
Flat recovery requires two consistent snapshots; orphan orders remain a blocker
instead of being silently cancelled. Stops are amended in place and never widened.

## Sizing and identity

Only BTCUSD product 84 is supported: vanilla, non-quanto, 0.001 BTC per contract,
USD quoted/settled, 0.1 tick and whole lots. Actual metadata is rechecked on capture.
Wallet IDs must match independently configured BTC identity, distinct from parent
and Gold. Demo UI evidence expires after 24 hours and is not signed broker margin
mode proof. No parent/main API client or Gold credentials are used.

`capital()` verifies signed wallet net equity, unique available USD balance, exact
20x leverage, broker margin scaling, position limits and round-trip fee reserve.
New entries use at most 20% equity as margin. No FX conversion is guessed. Account
wide margined positions must agree with the product-specific real-time read.
Settlement, stale quote, incomplete snapshots and invalid sizing block execution.

## Live intelligence and QA

The keyless Bybit public session combines BTCUSDT trades, reconstructed book, OI,
eight-hour funding and liquidations using existing adapters. This is cross-venue
context, not Delta fill evidence. Reconnect resets windows. Future/stale samples
and insufficient book depth are rejected. OI needs a real five-minute comparison.
Missing liquidation events are not fabricated as zero activity. Bybit liquidation
`S` is position side: a liquidated long implies forced selling. Local observations
never prove exchange-wide message completeness. Missing macro/context inputs stay
missing, and coverage/score thresholds remain unchanged.

The journal records each entry-condition gate, feature weights, regime, failed
checks, recovery state, partial-fill acknowledgements and sanitized failure types.
Credentials, account IDs, wallet amounts, raw responses and headers are not
exported. Health and bounded QA are atomically written with file fsync.

Before installing the updated BTC-only unit, provision
`/var/lib/recover-btc-v3-monitor` as `recoverbtcv3:tb2-admin`, mode 2750. Keep the
trading journal private. The sanitized monitor export is 0640. Install the locked
stream dependency into the dedicated BTC V3 runtime only.

## Read-only Admin registration

`admin_monitor.register(server)` registers only `btc_v3_health`, `btc_v3_logs` and
`btc_v3_qa_report`. Service/path arguments are fixed. Logs are bounded aggregate
counts; QA reads only the sanitized export. There is no mutation capability and
BTC is not added to Admin's restart allowlist.

`deploy/prepare_admin_monitor.py` prepares the two reviewable source additions for
exact Admin base a4e6a5b641a088b97889c4832dac6438781d399d. Include them in a separate
signed Admin release using its normal builder and existing passkey-approved release
controller, only after separate authorization. Never patch the active signed
payload or restart Admin to expose tools. Existing MCP sessions may cache tools.

## Acceptance and activation

Run on Linux without broker credentials:

```
python3 -m pip install --require-hashes --no-binary=websockets -r btc_v2_research/requirements-stream.txt
python3 -m unittest discover -s btc_v2_research -p 'test_*.py' -v
```

Before future transmission: approve the exact release; verify live identity,
settlement and sizing; complete stable adoption and ownership; inspect feed and QA
gates; bind the approved authorization provider. An active read-only PID, GET
success, simulated fill or healthy export cannot authorize order transmission.
