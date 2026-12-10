# Gold operations single-release workstream

This candidate integrates review-package registration and verification with the existing authenticated Admin host ledger. It does **not** install, restart, resume, or submit orders. It does not change strategy or journal data.

## Provisioning contract

Root-provisioned inputs: `/etc/recover-admin-v2/gold-release-policy.json`, the pinned baseline under `/opt/recover-gold/releases`, the exact candidate at `/opt/recover-gold/review-candidates/<commit>/package`, optional detached Ed25519 signature beside the package, and a pinned Gold review public key at `/etc/recover-admin-v2/gold-release-review.pub`. The root-owned registry directory is `/var/lib/recover-admin-host/gold-release-registry`. All package and policy files require protected root ownership. Caller arguments are only exact commit and manifest digests.

Registration records a review candidate, never approval or deployment authority. Signature validation alone is not independent review.

## Remaining operational controls

Gold entry pause, coordinated checkpoint, deploy, rollback, reconcile, resume and post-deploy verification require a supported runtime control protocol. The existing engine has an account owner lock and management-first loop but no authenticated external entry control. Do not add dummy mutating endpoints or use generic shell to bypass that gap. Preserve existing Gold recovery candidate PR #152 and verify its exact composite source separately.

One eventual signed Admin deployment is the intended infrastructure delivery. Do not activate a partial candidate or confuse Admin connector signing with Gold engine release signing.
