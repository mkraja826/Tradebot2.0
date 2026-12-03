# Recovery when a filled entry closes before the worker observes its position

The bracket-ownership correction alone cannot clear a saved `position_seen=false`
entry after exchange-side protection closes it. Keeping that guard is essential:
an empty position endpoint immediately after submission can also be a lagged read.

The new path runs only for an already confirmed durable entry acknowledgement,
an authenticated isolated BTC account snapshot with no positions/open orders,
and no pending operation intents. It never turns an unknown order into a writer.
The normal open-position, legacy adoption and unknown-order guards remain.

Read-only commissioning established a complete filled parent plus terminal native
SL and TP, full entry and exit fills, and a now-flat account. Raw evidence stays
private on the VM; test accounts, quantities and prices are synthetic. No closure
was requested by deployment, and no historical position-observation flag is forged.

The recovery path re-reads the acknowledged numeric parent and bounded, fully
paginated BTC-only order/fill history (at most 24 hours from entry). It requires:

- Exact parent account, client ID, product, side, full size/fill and original
  stop/target parameters; history must agree with the numeric parent read.
- Exactly one parent and two distinct native reduce-only opposite-side bracket
  children, exact original triggers, mark-price trigger method, full quantities,
  terminal states and creation timestamps within the entry window.
- Unique USD-settled fills linked only to those three orders, correct sides and
  complete per-order filled quantities. Full entry quantity must equal exit
  quantity, with exits after the entry fills. Extra orders/fills block recovery.
- Two fresh flat observations at least ten seconds apart with identical proof.
  A changed proof restarts confirmation. Failed/incomplete reads leave the state
  blocked and never retry a broker write.

After both observations, terminal child ownership, complete closure evidence and
the cleared position state commit in one SQLite transaction. Failure rolls all
three back. The durable closure proof is separate from `position_seen`; this
path establishes a completed round trip, not a fabricated live position or risk.
Normal runtime authorization still governs every subsequent entry/management
operation. No approval, identity or journal protections are disabled.

Tests cover restart during confirmation, idempotence, duplicate/missing/extra
fills, incomplete exits, foreign account/settlement, wrong bracket side/trigger,
non-reduce-only or non-native children, nonterminal orders, entry-window and
future-fill violations, missing acknowledgement, redacted network failure,
changed proof and transactional rollback. All broker interaction is simulated.

Deployment remains revision-bound. The approval for `751a243...` does not
authorize this new code. CI, exact installed-byte verification, a fresh private
production-journal-copy recovery drill and a new owner passkey grant are required
before autonomous activation. Never clear the production journal by hand or
restore a stale pre-trade journal to make commissioning pass.
