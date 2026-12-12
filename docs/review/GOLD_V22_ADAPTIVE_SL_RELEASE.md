# Gold V2.2 adaptive stop-loss release integration

Scope: Delta Exchange India Demo, XAUTUSD only, PR #162. The frozen engine
commit is `90b612e2d90b2b1dafd39d08e0032704ecaddc8d`; the Admin release commit
is the final reviewed integration head and is a separate identity.

The candidate manifest is
`releases/gold-v22/adaptive-sl-runtime-manifest.review.json`, SHA256
`053894fecc8477fea6ebea4b5565e10088b69ab69c95459146189664abcfcbb2`.
The deterministic 172-file runtime archive SHA256 is
`39b08a00c7abf1ca0b78dfdf79e120816facab47dd045a3af4d40a6c65f3e06b`.
Its manifest remains an unsigned provenance document. Operational trust comes
from the existing signed Admin envelope binding and separate signed independent
operational review; neither document grants deployment authority.

## Immediate predecessor and scope

The current Gold package is
`ed569713e8bf5051ee73f082f7fade094bb7cd12`, manifest SHA256
`1fc330360efb6a987518944386a0a22ec00d4b4edede67b7fd2da04d8a6dff8f`.
The adaptive operational policy binds this package as its immediate predecessor
and code-only rollback target. The manifest's original f695 baseline remains
historical provenance; it is not the cutover source or immediate rollback.

VM receipt `055d13f71d5741c883e79eb7299f2f1a` compared the staged archive with
the actual current package: 168 identical payload files, no additions, and
exactly these four changed files:

- `recover_trading/gold_v2_management_adapter.py`
- `recover_trading/gold_v2_mark_controller.py`
- `tests/test_gold_v21_management_window.py`
- `tests/test_gold_v2_management_adapter.py`

Entry strategy, leverage, allocation, entry intelligence, TP calculations,
strategy selection and shared entry data-quality rules are retained. Existing
strategy-policy history and reporting epochs must survive both directions.
No BTC or Options activation is included.

The source integration updates the existing operational builder, exact review
profiles, Admin bootstrap binding, runtime policy identity, provisioning and
reporting compatibility. It retains the prior exact profiles and verifies the
complete predecessor/candidate inventories. It adds no per-trade gate or
approval mechanism. The builder reads immutable Git objects and reproduces
the pre-existing unsigned archive exactly.

## Existing evidence and current state

The engine's completed validation is retained: 20 integration, 40 protective
order offline and 65 regression tests passed; 1,773 historical candles and
1,024 windows were examined, including 1,002 newly eligible management windows.
The engine and manifest commits passed GitHub CI. Release integration requires
only its relevant tests, reproducible envelope build and final-head CI.

VM receipts `5ef9aec279674011a96d3ef0c278c28f` and
`8c6bdc8c0ca24ae5a38e60bf0ffa93ad` confirm the supplied unsigned archive and
manifest hashes and canonical runtime archive metadata.

The installed Admin is `c97e508dac56b134940cabb63c07ef82e53550a4`, sequence
`1797054670`, envelope SHA256
`2a1d2036298a55324fed80ad3bfcde5eaf0c5fd3e55cd920f8a3a1549d1254b9`.
Its existing release public-key SHA256 is
`98f0768d1fa8898862c5eccd4357d6964e0e21d99fe5c4f66a462c4b09a988b4`.

Read-only receipt `9f69c08581294a768f4b9b1396520e21` verified the installed
Gold package's signature/registration/integrity and authenticated demo account
at observation `1797070347`: one owned SHORT with matching protective legs,
complete orders/fills, zero unresolved orders and zero pending management.
The entry gate was unpaused, generation 10. Exact runtime argv/cwd, process
identity and owner lock verified Gold PID 2478835/start 207025172 with execution
enabled. The controller reported `market_data_unavailable`; service health
alone does not establish market readiness or actual stop amendment success.
Read-only receipt `3f86c433ad4f449a881e06b1b0714581` further identified
`management_data_quality=historical_extreme_range_unverified` in this running
predecessor, the behavior addressed by the frozen refinement.

The original reporting epoch SHA256 remains
`156bd7641bcd5b4ca2327f1e689179cc91c7076cd8cb0be1d55a369c6ff10dc5`.
The reporting snapshot was fresh, with 27 historical episodes and three
numbered trades, but three unresolved outcomes made numbering incomplete.
Preserve this uncertainty and the original journals; do not reset or fabricate
outcomes. These are point-in-time observations and must be refreshed for cutover.

## Review, signing and cutover

1. Review the final immutable PR head, Gold inventory, immediate predecessor,
   release integration tests and reproducible Admin envelope. Record the actual
   independent GitHub review URL against that head. Retain draft status until
   the existing review process permits progression.
2. Build the existing consolidated Admin envelope twice using
   `consolidated_package.build(repo, commit, sequence, destination)` and compare
   all bytes. Build the frozen Gold operational package through
   `package_review.build_operational`. Verify the embedded
   `GOLD-REVIEW-BINDING.json` and full Gold package with `verify_bound_gold`.
3. Reuse the existing external Cloud Shell signing key at
   `$HOME/recover-admin-signing/release.key`; do not create or transfer keys.
   Sign the exact Admin envelope with domain `recover-admin-consolidated-v3\0`.
   Sign the exact independent operational review with domain
   `recover-gold-operational-review-v1\0`, binding the final Admin commit and
   envelope digest, Gold commit/manifest, immediate predecessor manifest,
   actual review URL/time and expiry. Keep `deployment_authorized` false.
   The accompanying final release handoff supplies concrete hashes and commands.
4. Retain and verify current signed Admin code recovery. Use the existing real
   root console installer `consolidated_host_installer.py plan/request/install`,
   owner passkey and independent rollback authorization. Real stdin/stdout TTYs
   are required by that installer; connector shell execution is not a substitute.
   Use one consolidated Admin installation for this release integration.
5. Stage the exact signed Gold inventory and operational review in the existing
   review-candidate location. Use the existing console-authorized operational
   provisioner with its exact plan hash. Preserve existing strategy policies,
   journals, reporting epoch and dashboard/service continuity.
6. Refresh authenticated account, positions and protective orders. The observed
   SHORT currently prevents the existing flat-only cutover. Keep its existing
   management running. Do not force-close it or cancel/recreate its protection.
   When the existing prerequisites pass, use the existing authorized pause,
   coordinated checkpoint, Gold deploy and verified paused startup controls.
   Inspect durable receipts on uncertainty; never replay consumed claims.
7. Verify the exact engine/manifest, service and execution state, unchanged
   strategy policies/epoch, fresh dashboard/analytics and broker-side protection.
   Resume through the existing approved control. Observe genuine exchange stop
   amendments independently; offline LONG/SHORT tests do not prove live effects.
   Do not force a trade or amendment to manufacture acceptance evidence.

Rollback remains code-only to the exact ed569 predecessor through the existing
reviewed controls. It never restores checkpoint databases or rewinds records.
No signing, deployment, resume or exchange amendment is claimed by this packet.
