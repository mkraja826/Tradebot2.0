# Gold V2.2 consolidated development review

Development only. Nothing in this branch installs a service, changes a running
strategy, submits an order or activates a new strategy.

## Actual deployment baseline observed on 2026-12-12 IST

- Gold `f6950d60adebae02bc16f08b37afb90bc3046d1c`, manifest
  `2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb`.
- Admin `220f455abd864d2b39ef9bad0e804865b2f255e6`, manifest
  `5e4b232589054712a40adf167aa80a060b3ca7cbf66c75e9db61caf5c5ca7da1`.
- Gold PID 2314497, restart count 0; dashboard PID 2022448, restart count 0.
- Existing protected reporting-session SHA256 remains
  `156bd7641bcd5b4ca2327f1e689179cc91c7076cd8cb0be1d55a369c6ff10dc5`.
  The dashboard's independent since-launch reporting scope remains December 1,
  2026 at midnight IST (`1796063400`). Neither epoch is reset or rewritten.

The request's bfb51cca / 1f8ff55 versions were predecessors. The V2.2 candidate
in `releases/gold-v22/source` preserves the three exact f6950d60 correction files
from `releases/gold-live-flat-entry-review/source`. Existing management,
intelligence, 20x leverage, allocation tiers and protective execution stay intact.
Historical signed release source in `gold-management-amendment` stays immutable.

## Integrated changes

- The existing Nexus entrypoint is reused as a small release overlay at
  `releases/gold-v22-dashboard/source`. Its starting SHA256 was verified against
  the VM: `70db852d98c7b898a900850457b496fb93505069f36381c9c15fc2f76a1955e3`.
- `research/gold_v22/dashboard/backend.py` mounts only `/api/gold/strategies`,
  `/policy`, `/history` and `/analytics` into the existing HTTP handler.
  Storage owner/origin/CSRF verification is reused unchanged. Signed Access
  assertions use existing `enrollment_ingress.protect` and the provisioned
  `enrollment_key_cache.load_keys`; forwarded email alone is insufficient.
- Production opt-in requires the existing owner identity, verified dashboard
  Access audience and root-provisioned `/etc/recover-dashboard/gold-v22-access.json`.
  No writable strategy route is mounted without explicit configuration.
- Registry updates persist transactionally with expected revision and audit.
  Confirmed readback is required. Reads/edits cannot recreate a missing policy.
  The engine reads the local registry; dashboard HTTP and analytics are absent
  from its entry/management interfaces.
- The existing React application contains a Strategies page, six cards, all
  requested metrics, date filters, separate executed/shadow views, confirmed
  mode updates and audit history. Unknown financial amounts stay unknown.
- V2.2 runtime opt-in wires the existing `--strategy-policy` reader. Individual
  pause affects future entry selection; management routing remains independent.
- Existing research worker supports `--mark-study --v22-shadow`, optionally
  using the same local policy. It calls the three existing prototypes, publishes
  their observations through existing `hybrid_status.json`, and never adds them
  to the live execution candidate list.

## Accounting and input limits

Metrics use verified closed-episode net results. Gross P&L, signed fees/funding,
net P&L, win/loss/breakeven counts, profit factor, expectancy and cumulative
closed-trade USD drawdown are calculated independently for executed and shadow
records. Breakeven is included in the verified win-rate denominator. Missing
cash flows/attribution create warnings and unknown values, never trading gates.
The API consumes bounded sanitized episode/cash-flow exports, not private
trading databases or credentials. A genuine production export with complete
funding/attribution still needs verification; fixtures are not live P&L evidence.

VWAP collects ordinary XAUTUSD traded candles, never MARK volume or zero-filled
replacement volume. It is a typical-price candle approximation, not trade-tape
VWAP. A read-only public demo candle query returned 37 recent rows, 32 with
positive volume; this includes a potentially unfinished bar and is not evidence
of historical sample sufficiency. Closed-bar validation remains in the adapter.
New families remain shadow-only; enabling them is deliberately
unsupported until validation and separately approved activation are complete.

ORB uses the documented [NYSE cash-session calendar](https://www.nyse.com/trade/hours-calendars)
as an explicit research anchor, with DST, holidays and published early closes.
This is not Delta's trading calendar and does not change existing global hours.

## Acceptance and rollback

Run research tests from the repository root, historical Gold tests from
`releases/gold-management-amendment/source`, V2.2 engine tests from
`releases/gold-v22/source` with repository root also on PYTHONPATH, and the
existing dashboard `npm ci && npm run build`. CI runs real HTTP signed-auth
tests and 375/768/1440-pixel frontend fixture acceptance. Financial fixtures
and sampled shadow returns are not profitability evidence.

Use the existing independently reviewed, signed installation/checkpoint/release
controls for any future cutover. The installed Admin profile currently binds
f6950d60 and exact runtime arguments; V2.2 compatibility must be reviewed within
that infrastructure before deployment. This branch does not modify deployed
Admin or bypass its selector/authorization checks.

Rollback is code/configuration only through the existing authorized workflow:
retain f6950d60 and its exact prior unit/reader configuration; preserve the stable
policy database, both reporting epochs, all orders and journals. Never restore
a stale trading database. Reverify current exposure/protection before resume.

Owner deployment approval, exact signing and independent review apply to the
final executable package. New-strategy activation is separate. None is claimed
complete by local unit tests or this document.

## Review package and remaining release work

The operator subsequently installed Admin 7a984d5 successfully and provisioned
the original signed V2.2 package, without selecting it or changing Gold's PID or
epoch. Genuine acceptance then found an existing protected long position and
257 account fills. The five-page/250-fill account-wide read falsely marked its
episode incomplete. [The focused correction](gold-v22-fill-window-correction.md)
now scopes episode and management-receipt reads to their immutable anchors,
retaining the same pagination budget and all reconciliation/SL/TP/order checks.
Seven protected engine files remain byte-identical; tests additionally compare
all unaffected controller decisions and management submission methods by AST.
The earlier independent approval/signatures cover 7a984d5, not these changed
bytes. Corrected exact packages require fresh review and existing signatures.

`python releases/gold-v22/package_review.py` inventories committed source, not
dirty checkout bytes. It fixes Git archive line endings and canonicalizes the
compiled HTML wrapper. The review artifact is an uncompressed deterministic tar
to avoid platform-specific compression differences; GitHub compresses its upload.
No signing key, installer or deployment capability is added.

The operational integration additionally builds `gold-v22-runtime.tar` with the
frozen engine source commit `ed569713e8bf5051ee73f082f7fade094bb7cd12`.
Its 172 Python files preserve the exact 166-file f6950d60 baseline except seventeen
explicitly pinned changes/additions, including the active-episode fill-window
correction. The operational Gold manifest SHA256 is
`1fc330360efb6a987518944386a0a22ec00d4b4edede67b7fd2da04d8a6dff8f`.
The moving Admin integration commit is a separate executable identity.

The existing version-three signed Admin/Gold binding recognizes only this exact
profile. The selector and runtime observer agree on the fixed local policy path
`/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite`.
The existing console-authorized operational provisioner initializes a missing
policy under Gold's UID, with private permissions and exclusive creation; it
never reinitializes existing settings. Dashboard and analytics outages remain
independent of the registry and management path. New families remain shadow.

Before cutover, use the existing sequence: exact Admin candidate build, exact
independent review and existing Ed25519 signatures, console-authorized Admin
installation with recovery snapshot, operational provisioning plan/apply,
authenticated position/order/protection observation, existing entry pause and
checkpoint, existing signed Gold selector/gate transition, verified paused
startup, unchanged reporting epoch and current exposure checks, then the existing
owner-controlled resume. Failed or interrupted operations retain their durable
fences; do not replay uncertain effects or restore stale journals. Rollback uses
the same reviewed release pair and original f695 arguments; retain strategy
policy/history. These are deployment steps, not new per-trade approvals.

The remaining operational items must not be confused with successful tests:

The first signed V2.2 cutover selected the exact target and paused gate, but
startup was rejected before any process launch: `start_paused` compared the
selector with a legacy argument list missing V2.2's policy option. The correction
uses the existing exact `runtime_argv` shared by selector rendering and runtime
identity checks. Regression exercises the actual signed V2.2 selector, rejects a
missing/altered policy path without starting, and preserves pause after failed
runtime verification. Gold source and manifest are unchanged. The corrected
Admin bytes require independent review and signatures; never hot-patch the
installed bootstrap or bypass its startup check. The existing target-selected
recovery mode can finish an inspected, freshly authorized paused startup without
repeating the completed selector/gate transition. Retain the original failed
receipt and checkpoint, and verify their actual postconditions first.

- Verify the actual dashboard Access application's audience and existing owner
  subject before provisioning its public configuration and writable routes.
- Connect a genuine sanitized export to the normalized episode/event contract.
  Existing historical records lack complete strategy attribution/funding; do not
  guess those fields or report synthetic fixtures as financial evidence.
- Collect and review sufficient ordinary-candle and shadow observations for the
  new families. This candidate has no new-family live promotion path.
- Review V2.2 compatibility in the existing signed Admin profile, obtain exact
  independent package review, then existing signing and owner deployment approval.
  No current Admin or engine modification is part of development validation.
