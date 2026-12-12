# Gold V2.2 — M7 management baseline audit
Offline only. No runtime modifications.

## Routing tests
Ran 6 unittest methods locally, 0 failures, using the extracted actual MarkController.cycle method from source blob 4deebe63461c087f0a258c03dd3c0bd653e72862 (Git hash verified). Test source blob 234fa29beac8bc92a68c4fa364902152d7bf1efb.
Management and entry boundary calls, outstanding episodes and market report are mocked. Tests exercise existing-episode priority with absent entry reference, pause and reporting-warning metadata; stale data routing; multiple unresolved episodes; wrong episode source; flat entry routing; global disabled behavior. These are routing tests, not actual stop or target amendment, authenticated policy integration, broker receipt, or end-to-end fault-isolation tests.

## Blocking baseline mismatch
The deployed Gold baseline bfb51cca0349ed4739e640957e09fbd35f5791a4 and development parent Admin revision 1f8ff55eb4509be3dd04fe2c11e32a6c1942f068 are not identical Gold release sources. At research commit ca2ecfb47636bbb6d2e5e6e7b5d8551446e780c7 the following files match Admin parent, not Gold baseline:
- recover_trading/gold_v2_controller.py: deployed 27f212be403a742fce5885bbd8472a425c454fa3 vs research f3b76e3e02cddc6e2c9bef62324fac2395085b83. Historical FLAT_ATTRIBUTION_WARNING handling absent from research copy.
- recover_trading/gold_v2_episode.py: deployed 1603dca42eb63c300b466603fc618a8624bfd91c vs research 9ad1695e47564311eb4caffed7b07c4cccece3b2. Deployed warning handling absent from research copy.
- tests/test_gold_v2_episode.py: deployed 24b6f21f55c50641f1000b56b3b9cb884c74e15d vs research e227895ad807aa73538c294e1efa7788e6b6783a. Deployed regression tests absent.

All paths relative to releases/gold-management-amendment/source/. The previous match of five selected scoring/management-interface blobs did not establish whole-release equivalence. Do not package this branch as a Gold runtime release. Create a reviewed integration base from the exact verified active Gold release, carry over only reviewed research changes, compare entire release manifests and preserve Admin fixes separately as appropriate. Do not blindly overwrite deployed sources or weaken current exposure safeguards.

## Pending
Actual evaluate_episode adaptive SL and TP tests using pinned release dependency tree; authenticated controller integration; actual reconciled journal/fee evidence; replay and dashboard acceptance; signed release and separately approved cutover. Research-only prototypes do not meet full M7/M8 acceptance.
