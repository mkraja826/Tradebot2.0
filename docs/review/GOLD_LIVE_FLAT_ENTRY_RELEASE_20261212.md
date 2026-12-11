# Gold demo flat-history candidate: deployment review

Scope: XAUTUSD, Delta Exchange India demo only. Candidate source: f6950d60adebae02bc16f08b37afb90bc3046d1c. Installed baseline label: gold-v21-consolidated-bfb51cca0349ed4739e640957e09fbd35f5791a4; baseline manifest SHA-256: 65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da.

Unsigned offline package: `/tmp/gold-live-flat-release.SsCGtVsV/review-package`. Manifest SHA-256: `2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb`. Exact 166-file baseline inventory verified; only three changed blobs:
- recover_trading/gold_v2_controller.py: 1bee3bcde5eee0d395cd99f738552e0da14a118e
- recover_trading/gold_v2_episode.py: 0e3b9fb9f1fef56c6720980577bc79df30da6838
- tests/test_gold_v2_episode.py: ccc6f525238b15ba569dd6ba49defea2b39cde2e

Targeted offline VM validation: 26 tests passed against isolated installed baseline, shell job 270b2f42ec454a89b3904260c628be6e. Package build job 010f06d3fa20423ab22dd0c5d2423344 completed with exit 0. No further engine test run.

Remaining limits: verified flat + complete empty active-order inventory + exact terminal entry receipt are still required to retire an episode as an attribution warning. Ambiguous submissions, unverified current exposure, unresolved management, and missing entry receipts remain fenced. Existing open-position management remains unchanged and can still require historical evidence. The deployment controller currently requires complete fill history in its maintenance boundary; the control backend is not independently verified. This candidate supersedes the earlier two-file review proposal, but must not be installed using its old signed policy. Independent review, exact policy binding to the existing signing key, and supported deployment authorization are outstanding. Do not overwrite an existing release or journal, or fabricate reconciliation evidence. No live release change has occurred.
