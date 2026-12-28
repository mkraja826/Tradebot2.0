"""Independent review checks for the single standalone XAUTUSD demo candidate.

This module never selects a release, mutates a gate, or authorizes deployment.
Registration still goes through the host operation ledger and Registry.register.
"""
from pathlib import Path
import io
import tarfile

import consolidated_package as package
import ema_runtime as runtime
import vm_release
from ema_package import tree_digest
from ema_package_binding import verify_bound_ema
from gold_release_registry import OperationalReview, bounded, decode, sha

PROFILE = runtime.V42_PROFILE
PREVIOUS = runtime.LEGACY_PROFILE
ADMIN = "2270e0a88c983f74e61db4ef77ddb5eb5f3f1bf2"
SEQUENCE = 1798433026
ENVELOPE = "0ab8d2eb196370ca9641b218d3a173634cd53ebe5b8540067c5a0614b3ecd8db"
REPORTING = "a4b80f612c31e0b35ae0be4f1518838a066bb2b91de39e8d7773804c19d061aa"
PIN = "98f0768d1fa8898862c5eccd4357d6964e0e21d99fe5c4f66a462c4b09a988b4"
REVIEW = "https://github.com/mkraja826/Tradebot2.0/pull/191#pullrequestreview-6526321570"
POLICY = dict(version=1, scope="standalone_gold_v42_review", environment="demo",
              symbol="XAUTUSD", strategy=PROFILE.strategy, commit=PROFILE.commit,
              manifest_sha256=PROFILE.manifest, inventory_sha256=PROFILE.tree,
              base_commit=PREVIOUS.commit, base_manifest_sha256=PREVIOUS.manifest,
              base_inventory_sha256=PREVIOUS.tree, reporting_sha256=REPORTING,
              admin_commit=ADMIN, admin_manifest_sha256=ENVELOPE,
              sequence=SEQUENCE, deployment_authorized=False)


def require(value, reason):
    if not value:
        raise PermissionError(reason)


def verify_tree(archive, profile):
    hashes = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as stream:
        for member in stream:
            name = member.name.removeprefix("./")
            path = Path(name)
            require(not path.is_absolute() and ".." not in path.parts, "unsafe member")
            if member.isdir():
                continue
            require(member.isfile() and path.as_posix() == name and name not in hashes
                    and len(hashes) < profile.file_limit and member.size <= 2**20,
                    "invalid runtime inventory")
            hashes[name] = sha(stream.extractfile(member).read())
    require(len(hashes) == profile.file_limit and tree_digest(hashes) == profile.tree,
            "wrong standalone inventory")


def verify_policy(raw):
    doc = decode(raw)
    require(type(doc) is dict and set(doc) == set(POLICY)
            and all(type(doc[k]) is type(v) and doc[k] == v for k, v in POLICY.items()),
            "V4.2 review policy mismatch")


def inspect_standalone(registry, commit, manifest):
    require((commit, manifest) == (PROFILE.commit, PROFILE.manifest), "wrong V4.2 identity")
    read = lambda path, limit: bounded(path, limit, registry.trust)
    verify_policy(read(registry.policy.with_name("gold-v42-release-policy.json"), 4096))
    stage = registry.directory(registry.staging_root / commit)
    candidate = registry.directory(stage / "package")
    members = {"source.tar.gz", "runtime.tar.gz", "ema-release-manifest.json"}
    require({p.name for p in candidate.iterdir()} == members, "unexpected V4.2 package")
    for name in members:
        registry.trust(candidate / name)
    require(sha(read(candidate / "ema-release-manifest.json", 16384)) == manifest,
            "wrong engine manifest")
    verify_tree(read(candidate / "runtime.tar.gz", 2**20), PROFILE)
    require(sha(read(stage / "reporting-candidate.tar.gz", 2**20)) == REPORTING,
            "wrong analytics release")
    prior = read(stage / "rollback-runtime.tar.gz", 2**20)
    require(sha(prior) == PREVIOUS.manifest, "wrong rollback archive")
    verify_tree(prior, PREVIOUS)

    key_path = vm_release.KEYS / "release.pub"
    key = read(key_path, 32)
    require(sha(key) == PIN, "wrong Admin trust pin")
    directory = registry.directory(vm_release.CONSOLIDATED_CANDIDATES / ADMIN)
    for name in (*package.ARTIFACTS, package.ENVELOPE, package.SIGNATURE):
        registry.trust(directory / name)
    require(sha(read(directory / package.ENVELOPE, 16384)) == ENVELOPE, "wrong Admin manifest")
    report = verify_bound_ema(directory, ADMIN, SEQUENCE, key, candidate)
    require(report["commit"] == commit and report["admin_commit"] == ADMIN
            and report["admin_signature_verified"] is True and report["ema_binding_verified"] is True
            and report["integrity_verified"] is True, "Admin binding failed")
    review = OperationalReview(commit, manifest, ADMIN, ENVELOPE, root=registry.staging_root,
                               key=key_path, trust=registry.trust).inspect(PREVIOUS.manifest)
    require(review["independent_review_verified"] is True and review["review_reference"] == REVIEW
            and review["deployment_authorized"] is False, "wrong operational review")

    record = registry.directory(registry.root / "gold-release-registry") / (commit + ".json")
    try:
        document = decode(read(record, 4096))
    except FileNotFoundError:
        registered = False
    else:
        require(document == dict(commit=commit, manifest_sha256=manifest,
                                 base_manifest_sha256=PREVIOUS.manifest), "registration mismatch")
        registered = True
    return dict(status="registered_review" if registered else "verified_unregistered_review",
                environment="demo", symbol="XAUTUSD", commit_sha=commit, manifest_sha256=manifest,
                base_manifest_sha256=PREVIOUS.manifest, baseline_files=PREVIOUS.file_limit,
                candidate_files=PROFILE.file_limit, integrity_verified=True,
                signature_verified=report["admin_signature_verified"],
                signature_source="signed_admin_ema_binding", registered=registered,
                independent_review_verified=review["independent_review_verified"],
                review_sha256=review["review_sha256"], deployment_authorized=False,
                execution_effect="none")
