# Gold management amendment: integrated release acceptance

Scope: Delta Exchange India Demo, XAUTUSD only. Refs #157; consolidates
PR #156 into an executable review. Its earlier document approval is not an
approval of this package. BTC and Options remain retired.

## Executable identity

Gold source commit: `44bd8e653fef8ea0b8c8d7c83a08a97ced68c323`.
The exact 166 files are committed under
`releases/gold-management-amendment/source/`. This is an isolated executable
inventory, not a replacement of the repository's research source tree.

Gold manifest SHA-256:
`14caf000377b5b8c92d025db406727bfce8239ebd3fa36c7d79fb1893f96e47c`.
The manifest is `releases/gold-management-amendment/management-amendment-manifest.json`.
The signed Admin bootstrap binds this policy through `GOLD-REVIEW-BINDING.json`.
The final Admin commit and reproducible envelope hashes belong in the PR's
release packet, avoiding a self-referential commit inside its own manifest.

Prior Gold source: `4422498a56fee8713768d7057044a57022b87a2a`;
prior manifest `4420b279a291aad87a9a680981e190ff792b53f4603cd3c51be3012a0a9b8517`.
The complete prior inventory has 165 files. Only the management controller
and its new safety-matrix test differ. Existing receipt precision recovery,
entry strategy, risk parameters and entry gate are retained byte-for-byte.
The retained draft manifest and original review evidence are provenance,
not the release identity or an operational authorization.

Preserved VM candidate source archive SHA-256:
`0ccf1bd5af2a862ad79c481510e4060e72fc63eea9ae6016b7465ed89d23567d`.
Ten missing baseline files plus its manifest were recovered separately,
archive SHA-256 `4b4b53beb6adf61ca4c05aa1829d3499ac3e41f5b1cba7628e0e01054bdbf508`;
the other 155 files were matched to existing Git blobs by SHA-256.

## Integration and confirmed corrections

- The existing Backend, host authorization ledger, one-shot operation lock,
  maintenance guard, checkpoint verifier, selector and entry gate are reused.
  Version 3 policies verify the exact prior/candidate inventories, including
  rejection of unlisted prior files and symlinks.
- The approved release endpoint performs a stopped, flat, paused transition;
  starts the exact candidate paused; independently rechecks broker/runtime
  evidence; verifies the original reporting epoch; and returns its durable
  result. Resume remains a separately authorized operation.
- The previous runtime can be paused using its own authenticated identity.
  It cannot be resumed under the candidate's authority. Failed starts and
  ambiguous transitions retain the pause; a consumed request is never replayed.
- The older candidate would have removed the service-UID evidence child,
  sanitized reporting refresh, dashboard reader provisioning and strict
  unknown-outcome reporting behavior. Those installed safeguards are retained.
- Live diagnostic receipt `105d6c8362cd4ffea5894c9d1297af73` proves that only
  `mark_price` changed between authenticated position snapshots. The probe now
  binds every other position field and uses the same identity in its evidence
  digest. Original snapshots still reach reconciliation. Invalid marks and
  changes to quantity, ownership, entry cost, margin, liquidation or unknown
  fields fail closed.

## Actual validation

- Exact Gold release regression: 426 tests passed, 3.734 seconds. Three known
  SQLite ResourceWarnings remain; these were not silently counted as failures
  or fixed by changing trading code.
- Repository regression: 390 tests passed, 4.061 seconds.
- Full Admin baseline with integration: 1,001 tests run, 992 passed, nine
  environment-dependent skips, 60.504 seconds. This was a canonical Git export
  under trusted Linux ancestors with the hash-pinned approval dependencies.
- Additional market-quote identity regressions: six passed, 0.052 seconds.
- Dedicated operational lifecycle run: ten passed, 27.275 seconds. Includes
  real SIGKILL of a disposable child, durable pending claim and SQLite
  integrity checks, denial of replay, stale state, missing authorization,
  failed startup, paused finishing without another start, and code-only rollback.
- Earlier failed local runs exposed missing approval packages and unsafe
  test checkout ancestors under `/var/tmp`; these were environment errors,
  not evidence that the final suite passed. Final GitHub CI is required.

Fresh read-only market replay receipt `8386e72d7458428ca673b2c3d6f8fd73`:
observed at `1796992784`, owned episode boundary `1796983800`, 750 demo candles,
last close `1796992500`. The prior controller returned `data_unusable` /
`historical_extreme_range_unverified`; the exact candidate controller
`4dcde711f7c94376717ca4e1dae0efd4969dd08043c6864de8bb915920a22d15`
returned `observed`, selecting 201 clean candles starting `1796932500`.
No engine was instantiated or modified by this replay; broker requests were
GET-only. Actual deployed management behavior remains unverified.

## Reporting and runtime preservation

Original reporting epoch SHA-256:
`156bd7641bcd5b4ca2327f1e689179cc91c7076cd8cb0be1d55a369c6ff10dc5`;
start `1796976165`. Amendment reporting authenticates the completed original
deployment claim. Initialization/reset is explicitly forbidden. Existing trade
numbers, historical P&L and observations are projected using that same cutoff.
No journal is restored during either direction of a code transition.

Pre-work Gold runtime PID `2040610`, restart counter `1`, release `4422498...`;
Admin control PID `2034066`, restart counter `0`. The existing installed Admin
is `77208fedee71dfd3f52160b188ea52e8adc4a316`. Recheck these before authorization.
Read-only receipt `b503e775d44f41ef9a26278e9f638911` verified the correct demo
identity, one owned short position, matching protective legs, complete fill
history, zero unresolved submissions and zero pending management attempts.
It did not prove flatness: deployment is currently prohibited.

## Independent review, signing and operational approval

1. Require green complete CI, including the existing disposable VM acceptance
   job and its opt-in root/systemd checks. Independently review the final PR
   head, both executable inventories, envelope hashes, lifecycle tests and this
   rollback plan. Record a new review against that exact head. The old document
   review is insufficient. Do not sign a moving branch or an unreviewed package.
2. Build the Admin envelope twice from the exact committed Git objects with
   the existing `consolidated_package.build(repo, commit, sequence, destination)`;
   compare every artifact byte and inventory. Project the Gold source from
   the fixed Gold source commit, add the exact management manifest, and run the
   existing amendment verifier against the exact prior release. Keep all
   unsigned artifacts private in existing candidate staging, not the live tree.
3. Reuse Cloud Shell `$HOME/recover-admin-signing/release.key` (0600), public
   fingerprint `98f0768d1fa8898862c5eccd4357d6964e0e21d99fe5c4f66a462c4b09a988b4`.
   Sign the exact Admin manifest bytes with Ed25519 and domain
   `recover-admin-consolidated-v3\0`. Sign the operational review JSON with
   domain `recover-gold-operational-review-v1\0`. The review must bind the
   reviewed Admin commit/envelope, Gold commit/manifest, prior manifest and
   actual review reference/time; `deployment_authorized` stays false.
   Do not generate, export, transfer or display a private key.
4. Use the existing real root console installer. First retain and verify the
   current signed Admin recovery inventory. Its `plan`/`request` arguments are
   `--commit`, `--sequence`, `--source`, `--manifest-sha256`, `--recovery-sha256`,
   plus the returned `--plan-sha256` for `request`. Verify exact rendered
   rollback-signer/approval continuity against the final candidate, retaining
   the original files and modes. Obtain the owner's passkey approval and the
   separate rollback authorization. `install` requires `--request-id`,
   `--fingerprint`, `--plan-sha256`, `--rollback-authorization`. Real stdin and
   stdout must be TTYs; do not pipe the installer or simulate approval.
5. After authorized Admin installation, stop only the Admin Gold-control
   service/socket while running `gold_operational_provision.plan/apply` from
   the real console. Compare the returned plan hash; retain its verified
   configuration backup. Restart only those Admin components. Gold remains
   on the old release at this stage. No service policy expansion is required.
6. Obtain supported entry-pause evidence. Wait for an independently verified
   flat demo account, no residual orders, zero unresolved submissions, no
   pending management and exclusive ownership. Do not force-close the current
   position or change its protective orders. After the specifically authorized
   Gold stop, create a fresh amendment-bound checkpoint under the held
   maintenance boundary. Use a fresh observed state and a distinct approved
   `gold_release_deploy` intent. Inspect the durable receipt if dispatch times
   out; never replay a claimed request.
7. Verify exact running argv/cwd, PID/start identity, owner lock, signed source,
   fresh management/reconciliation observations, unchanged reporting epoch and
   sanitized dashboard/reporting continuity. The 201-bar correction must be
   distinguished from a stale report, entry pause or a successful component
   test. Resume through a separate approved `gold_resume` intent only after
   all existing account, calendar, journal and protection checks pass. Never
   force an entry to demonstrate readiness.

## Rollback and interrupted effects

Rollback is code-only. With a fresh independently verified flat account,
supported paused gate, separately authorized stop and current checkpoint,
observe and authorize `gold_release_rollback`. It rebinds the paused gate and
selector to the exact prior composite and leaves that service stopped. It
never copies checkpoint journals back or resets the reporting epoch.
Restoring the prior Admin/provider configuration and any subsequent start or
resume require their own existing console approval and rollback procedure.

If the gate and selector disagree after a process kill, or systemd reload
did not complete, both release identities deny entry. The endpoint must refuse
to infer completion or automatically start/roll back. Retain the pending claim,
exact selector/gate bytes and inode metadata, checkpoint and original epoch.
An operator must independently approve an inspected recovery through the
existing selector/gate primitives under the stopped maintenance boundary;
re-observe and authorize a new intent afterward. Never reuse the killed request.
If startup failed with an otherwise consistent selected candidate, a fresh
authorized intent may start it after renewed preconditions. A verified paused
running candidate can finish missing postconditions without another restart.

## Acceptance still required

New independent executable review, signatures, console/passkey and independent
rollback authorization, a flat deployment window, staged installation and
fresh runtime/reporting acceptance. No live deployment, autonomous readiness
or protective-management success is claimed by this document.

## Post-development preservation receipt

VM receipt `6d6be19caa4b4f2fb87738d68a8c64a9` confirms Gold PID `2040610`
and restart counter `1`, Admin control PID `2034066` / counter `0`, and dashboard
PID `2022448` / counter `0`, all unchanged. The private epoch hash still matches
the original exactly. Its sanitized snapshot at `1796993015` was six seconds
old: 27 historical episodes, two numbered current-session trades, next number
3, complete numbering and zero unresolved outcomes. No reset was performed.
Available RAM was 1,744,498,688 bytes; root filesystem free space
12,706,918,400 bytes of 31,460,429,824. Existing BTC read-only monitors/relay
remain active; no BTC or Options trading engine was activated or modified.

CI at implementation head `16c04a93aff0631808b0be02fabc1e4e654ff22e` passed
both repository unit/Admin/Gold and browser jobs (runs `48784977003` and
`48784978686`). A final synchronization after changing PR #156's base to
`review/gold-checkpoint-failure-cleanup` also invokes the existing disposable
VM acceptance workflow. The final release packet must report that result
and the exact final head, rather than treating these earlier checks as its proof.
