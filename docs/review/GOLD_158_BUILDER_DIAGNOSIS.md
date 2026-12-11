# PR #158 packaging diagnosis

The installed read-only preview runs as `tb2-admin` (UID 997). Its configured
public-source repository is owned by `recover-operations` (UID 992), with the
existing `tb2-admin` read-only group. The normal support account is deliberately
unable to traverse this repository. Its permission error is not the builder's
failure evidence.

Actual preview for `13a3a04f81a358e84a1d982d97b05a42d5eacf90` returned
`candidate_build_failed` after `candidate_inputs_observed`.

Reproduction under the actual reader UID, using the installed builder:

- Job `10dbb808a7d34d82861b6f3ecb9e8f39`: first packaging Git command exited
  128 with `detected dubious ownership`. Preflight uses a command-local
  `safe.directory` exception, but all three packaging modules omitted it.
- Job `be4220af9a91443194ca5197cd060f6e`: supplying only that exact temporary
  trust exception exposed another failure: Git object
  `492c7b3adf11669243c74762ed083cf7ba9ed40f` was unreadable. Its object directory
  was mode 02700 and the object 0400, owned by `recover-operations:tb2-admin`.

The source correction reuses `build_vm_connector.git_read` across the existing
connector, bootstrap and consolidated builders. Trust is scoped to the canonical
repository argument for each command; no global configuration or wildcard trust
is written. A regression uses Git's real different-owner guard, confirms an
unscoped command fails, builds both artifacts twice successfully, and confirms
the repository configuration and subsequent unscoped command remain unchanged.

VM job `dab98da9049240b8bb41f895ebce7b60` corrected 63 object/directory modes
for the existing authorized reader group, adding only group read/traversal.
No group write or world access was added. `git fsck --no-reflogs --no-dangling`
exited 0. This public-source repository now has local `core.sharedRepository=0640`
so new Git objects preserve the intended read-only group access. Original Git
configuration and every affected mode were backed up under
`/var/lib/recover-admin-host/gold158-build-permissions` before changes.
No service, trading configuration, journal, epoch or credential was modified.

Targeted packaging/immutable-source/preview/integrity tests: 20 passed.
The former exact-head independent approval of `13a3a04...` is genuine, but
does not cover the changed Admin packaging code. The final Admin commit requires
its own exact-head review. Gold source `bfb51cca0349ed4739e640957e09fbd35f5791a4`
and manifest `65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da`
remain unchanged. No release has been signed or installed by this correction.
