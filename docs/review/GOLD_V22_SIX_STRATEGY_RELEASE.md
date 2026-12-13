# Gold V2.2 six-strategy promotion review

Demo XAUTUSD only. Engine source `9e200ea60122aea8000f8d0bc6677ffaaddda4ea`;
173-file runtime manifest SHA256
`6a5608ed2295026992ccf63b0618e17e8fb52b671e05884056392cf69554f6ba`.
The immediate retained rollback package is Gold `90b612e2d90b2b1dafd39d08e0032704ecaddc8d`,
manifest `053894fecc8477fea6ebea4b5565e10088b69ab69c95459146189664abcfcbb2`.
The installed Admin and running Gold have not been modified by this development.

## Exact requested policy

Enable opening_range_breakout, volatility_expansion and vwap_mean_reversion
(the stored IDs have the `mark_` prefix). Keep trend_pullback,
swing_continuation and structure_breakout enabled. Exclude breakout_retest,
range_rejection and RSI reversal from the six-entry policy; keep their history.
Defaults remain three enabled and three shadow until explicit owner updates.
See `releases/gold-v22/six-strategy-policy.review.json`.

The existing registry and authenticated API retain owner identity, signed Access,
origin, CSRF, compare-and-swap revisions, audit history and engine locking.
The three owner updates must use confirmed current revisions, not direct SQL.
A changed revision requires reviewing the latest policy before applying the
remaining changes. No reporting data participates in entry eligibility.

## Runtime and risk scope

The existing closed-bar prototypes feed the shared mark entry path only when
an existing local strategy-policy path opts the controller into V2.2. The
original corroborated model must first return observed. VWAP uses actual demo
XAUTUSD traded-volume candles, never synthetic mark volume; missing, zero,
incomplete or stale data produces no VWAP candidate. ORB keeps the existing
reviewed New York cash-session anchor, DST, holidays and early closes.

References: https://docs.delta.exchange/ (history/candles; mark bars have no
traded volume); https://www.nyse.com/trade/hours-calendars (09:30 core open,
early closes). ORB's session is a strategy anchor, not a new global hours gate.
The existing registry's pause affects future entries only; management retains
priority. Added-feed or analytics failures leave retained candidates intact.

Scoring adds the three family IDs without changing score arithmetic,
thresholds or allocation tiers. All six use the same mark ATR and mark close
for bracket translation; original strategy price evidence is retained
separately. Leverage remains 20x. Adaptive SL, TP, sizing and management code
are unchanged. No BTC/Options activation, new trading gate or reconciliation
condition is included.

## Deployment and rollback requirements

This is unsigned review material, not installation or activation authority.
The existing builder and registry bind exact immutable source and payload
inventories. Obtain independent approval of the final Admin head and frozen
Gold pair, then use the existing Ed25519 signing, passkey installation and
Gold deployment controls. Existing journals, policies, reporting epoch
(December 1, 2026 IST), trades and P&L must be preserved. No database restore.

Before code-only rollback to 90b612e2, use the currently installed authenticated
policy API to return only the three new modes to shadow, with fresh confirmed
revisions and durable audit. The predecessor intentionally rejects their enabled
modes. Preserve the three retained modes and all history. Then follow the
existing authorized rollback process and its fresh exposure/protection checks.
Do not run rollback unless needed and authorized. No new workflow is added.

After installation verify loaded commit/manifest, service PID, current demo
identity/exposure/orders, protective management, unpaused gate, six confirmed
enabled modes, audit, executed/shadow analytics and reporting epoch. A running
service or offline tests alone do not prove exchange fills.

## Live observation evidence during preparation

Admin read-only postdeploy verification at epoch 1797140768 passed all eight
checks for current Gold 90b612e2. Root read-only receipt job
`71ea000a62544d21a886bc46ab2868cc`, exit 0: demo identity true, flat,
no active orders, zero unresolved orders/pending management, gate unpaused
(generation 13), PID 2561033. Historical fill coverage remains incomplete and
is not represented as verified P&L.

QA read-only job `269fb1b9ebb948f09441af26183f8eff` observed 196 distinct
recent boundaries: 133 data_unusable, 58 no_candidate, five entry_dispatch
attempts. These are attempts, not independently confirmed fills. Initial
current five-minute true-range rejection later became historical; the hourly
anomaly was corroborated. Public candle read job
`210f6dfff1144e6d8a50344478ba82d9` independently observed the range flags.
No data-validation rule has been bypassed or relaxed. Current Gold PID 2561033,
restart count 2; hybrid PID 989114/0, shadow PID 989718/0 remained unchanged.

## Local validation

87 research/policy/authentication/analytics tests passed, including 31,104
retained scoring scenarios against the pinned prior scorer plus new-family
scoring/allocation parity. Seven focused engine tests passed (12 directional
family/sizing/bracket subcases), including invalid-data and failure isolation.
Dashboard TypeScript/Vite build passed. Full Linux CI and independent review
remain required. Windows could not run Linux fcntl suites; an initial local
policy suite also encountered existing Windows SQLite cleanup behavior. The
browser runner required a Chromium binary, so Linux CI is the acceptance
source for its three-viewpoint browser checks. Do not describe those as passed
until the actual CI result is recorded.

## Observed deployment compatibility correction

Admin 36d4d69 installed successfully through both genuine passkeys, installation
plan 2d67af022b7fcb0b4f66230d96e000943f4b2652b55259f5f5955d45a19c8526.
The subsequent Gold provisioning preflight correctly rejected the current
dashboard alias: it resolves to recover-gold-pin-v1, rather than the old
recover-gold-dashboard-01 expected by the provisioner. No Gold cutover occurred.

The correction pins the exact current dashboard directory, retaining the strict
alias/working-directory and file-digest checks. The signed reader payload now
matches the actual deployed adapter byte-for-byte (SHA256
3c75381a60bff22dbd1622ba53056d81de89dac7744452d0b7489487e191484c), preserving
wallet transactions, ISO observation timestamps and boolean protective-quantity
evidence. This is a reporting/provisioning correction; the frozen 9e200ea Gold
source, manifest and archive remain unchanged. New Admin bytes require a fresh
exact-head review and signature through the same workflow before installation.
