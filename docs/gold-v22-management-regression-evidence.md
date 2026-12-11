# M7 — Actual Gold V2.1 management regression evidence

Baseline: bfb51cca0349ed4739e640957e09fbd35f5791a4.
Integration branch predecessor: b2643bba0e3fb0850627a45828aa73bd0065f735.
Executed via authorized Admin shell in a disposable /tmp directory using a git archive of the exact baseline subtree, non-root support user, clean environment, temporary HOME and Python socket connection/DNS functions patched to reject networking. Temporary directory removed by EXIT trap. No live trading journal, service, order or configuration touched.

First attempt (job 3e523bbe8b8448359622c0814c69a6b2) exited 2 before tests because the unprivileged account could not read the source checkout. Successful authorized root archival/non-root test job 9632e791d5054bc3ad6f002494f66711, completion_verified true, exit code 0.
Actual output: Ran 42 tests in 0.447s; OK; TEST_RESULT 42 0 0 0.
Modules: test_gold_v2_management_adapter (13), test_gold_v2_episode (24), test_gold_v2_mark_controller (5).

Verified source blobs:
- recover_trading/gold_v2_episode.py 1603dca42eb63c300b466603fc618a8624bfd91c
- recover_trading/gold_v2_controller.py 27f212be403a742fce5885bbd8472a425c454fa3
- recover_trading/gold_v2_management_adapter.py 5cb63750e96530460f40c57731507292eca6b28c
- tests/test_gold_v2_episode.py 24b6f21f55c50641f1000b56b3b9cb884c74e15d
- tests/test_gold_v2_management_adapter.py 4f28bc4881ed1fbc8a6dfbf6589cf9486f911846
- tests/test_gold_v2_mark_controller.py d2439e83dfbb9bbfcc3b7762be5dc11239d6c3e9

These are actual baseline regression tests with fixtures/mock exchange interfaces, not actual exchange stop/target amendments or tests of an integrated V2.2 runtime. V2.2 research files were not part of this run. Runtime policy/analytics separation, dashboard integration, data provenance, profitability validation and signed deployment still pending. Retain existing safety checks. Do not promote the new strategies solely on this result.
