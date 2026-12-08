# Gold V2.1 adaptive entry candidate

This is an opt-in implementation PR, not an installation or trading authorization.
Default behavior and existing systemd units are unchanged. The proposed policy is
a fixed, reviewable hypothesis; weights were not fitted to the 29 supplied episodes.
No profitability or rejected-opportunity counterfactual is established by those
aggregate figures.

## Base and observed production state

On 3 December 2026, authenticated read-only VM inspection found Gold Demo's current
symlink at `7c721dd43b1bfdb9aa9b3507118059cea4d7bef7`. Its mark runtime SHA-256
`6d095c4f2ec74880a6e01a48cfd363704e6ceab9d0545ed43e4ded1b6fb9d131`
matches that exact Git blob. This verifies the inspected file and release path,
not the full release inventory or the provenance of every loaded module.
The branch `recover/gold-v2-nyse-hours` contains this revision, although PR #109
is still open. This PR is based on that branch to preserve the deployed entry
hours. Gold Demo PID 1518634, Hybrid PID 1340983 and shadow PID 1205199 were all
active with zero automatic restarts. No VM code, configuration or services were
changed. Hybrid and shadow are separate releases and receive no policy update.

The Admin Gold QA call returned `export_not_configured`. Actual current rejection
reasons and full installed-release integrity remain unverified. An earlier
detached checkout is not by itself an installation defect. No SSH access was used.

## Policy

Only an explicit `--adaptive-entry` enables collection and controller acceptance
of the new policy. An adaptive report reaching an old/default controller is
rejected; enabling the controller with an old report also fails closed. Existing
positions always take the existing reconciliation/management path first.

The existing six pattern families retain their technical conditions. In the
adaptive path, hour and quarter-hour direction no longer veto pullback, breakout,
retest or swing candidates. Quarter-hour separation and the other technical
pattern conditions remain unchanged. Range rejection and RSI recovery already
allow independent countertrend hypotheses. Complete, fresh, valid candle evidence
remains mandatory; soft direction disagreement does not relax feed integrity.

For each side, count distinct supporting/opposing strategy families once:

| Contribution | Proposed points |
| --- | ---: |
| At least one valid supporting family | 60 |
| Each aligned timeframe direction | +5 |
| Each opposed timeframe direction | -5 |
| Each neutral timeframe direction | 0 |
| Each opposing strategy family | -12 |
| Additional supporting family | +5, at most +10 |
| Missing nonessential macro context | -5 |

Scores clamp to 0–100. Select a side only with score >=40 and margin >=8 over the
other side. A tie is rejected. Multiple same-side confirmations are optional;
duplicate candidate rows cannot inflate either bonus or conflict penalty.
Unknown families, invalid directions/context or unusable reports cannot qualify.
The production collector currently supplies `macro_context=missing`; this PR
does not invent or introduce a macro feed. An `observed` value is available for
offline evaluation/future trusted integration, not claimed as live coverage.

| Score | Proposed allocation cap |
| --- | ---: |
| 40–54 | 5% |
| 55–69 | 10% |
| 70–79 | 15% |
| 80–100 | 20% |

The actual requested fraction is the smaller of this cap and the existing
operator-configured allocation. No configuration is expanded. Available-margin,
whole-contract sizing, 20x leverage and supported Gold/USD contract checks still
apply. Scoring is recomputed from the report; cached score/allocation fields are
not trusted. Selected same-side candidates still require compatible translated
SL/TP geometry. Wrong account/product, existing exposure, unresolved receipts,
duplicate episodes, stale/crossed quotes and incompatible brackets retain their
existing rejection paths. A winning side's original pattern attribution and
scoring evidence are stored in the durable episode seed before dispatch.

Existing intelligent stop/profit management is reused without modification.
No broker mutation endpoint, authentication change, new credentials, service
unit change, automatic installation or BTC code change is included.

## QA and replay

The existing entry QA records now explain soft technical conditions separately
from the directional score, its opposing-family penalties, selection/rejection
reason, margin and sizing tier. Invalid quote/account/execution checks remain
separate from entry confidence. The existing management and dispatch receipts
remain authoritative for broker effects.

Run on Linux from the repository root:

```
python3 -m unittest discover -s tests -p 'test_gold_v2*.py' -v
python3 -m unittest discover -s tests -v
python3 -m recover_trading.gold_v21_replay snapshots.json
```

`snapshots.json` is an array ordered strictly by integer `as_of`. Each element
contains `primary` and `peer` dictionaries keyed by `"300"`, `"900"`, `"3600"`,
and `fine` five-minute bars. Each candle is `[close_timestamp,o,h,l,c,volume]`.
The same existing quality/corroboration checks apply. Each supplied list is
bounded to 1000 candles, the run to 1000 snapshots, and future closes are excluded
at each observation. Replay compares legacy and adaptive candidates/decisions;
the separate entry-session field preserves the existing NYSE/calendar gate.
it does not dispatch, simulate fills, calculate P&L or claim independent feeds.

Tests cover independent countertrend eligibility, different penalty categories,
duplicate-family co-occurrence, opposing-side ties, optional confirmations,
all four sizing tiers and the operator cap, missing macro, invalid evidence,
recomputed forged scores, existing exposure, quote freshness, technical pattern
requirements, future-data invariance, chronology, model/QA agreement and preserved
quality gates. Real controller/journal simulations exercise both legacy and
adaptive long/short lifecycle, protective management, lost acknowledgement,
restart recovery and durable scoring provenance. The lifecycle's synthetic
1970 clock is isolated from the NYSE calendar; dedicated session tests remain.

The 29 original episode rows and their entry-time candle snapshots were not
provided in this chat or retrieved by this PR. Consequently there is no claimed
29-episode replay, out-of-sample performance result or inferred improvement.
Those records, bounded fill/fee evidence and independently withheld periods are
required for a meaningful later evaluation. Future outcomes must not become
entry-time scoring inputs.

## Deployment gates

Review the explicit weights/thresholds, pass CI, complete historical evaluation
with actual snapshots, verify the deployed inventory and account isolation, and
obtain separate installation/activation approval. Provision the sanitized Gold
QA export separately if desired. This PR does not merge itself, install on the
VM, restart Gold, change scheduling, adopt positions or enable any trading mode.

## Macro-neutral amendment (entry policy .2)

The proposed execution scorer no longer deducts five points for unavailable macro context. Unknown and observed-but-unscored macro both contribute zero; the 80-point technical maximum can now reach the existing 20% tier subject to the operator cap. The 40-point qualification, eight-point margin, technical conditions, bracket and sizing safeguards remain unchanged. The policy version is bumped so earlier reports are not silently reinterpreted by the planner.

`shadow_score(report, refs)` is an offline comparison only. It reuses validated FRED/ALFRED publication-history snapshots available at the original decision cutoff. Both broad-dollar and real-yield series must be available; each supportive/adverse five-observation change contributes +5/-5 points per side, with opposing votes cancelling. Dollar threshold is 0.2% and real yield threshold is 5 basis points, inherited from existing research. Missing, future, stale or partial evidence is neutral. The existing official fallback is not yet commissioned for this shadow comparison. No live collection or directional entry scoring is enabled by this patch. Historical point-in-time shadow validation and exact combined-release inventory verification are required before deployment. Scores are hypotheses, not probabilities or evidence of profitable leverage.
