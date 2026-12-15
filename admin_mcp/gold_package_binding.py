"""Bind one Admin envelope signature to an exact external Gold review package.

No new signing key, no Gold service control, no deployment authorization.
The Admin envelope must be verified with the existing trusted Admin key.
The Gold package is verified separately against its digest inside the
signed bootstrap. This is review evidence, not an operational installer.
"""
import consolidated_package as package
from gold_release_registry import validate_policy,verify_composite_package,verify_amendment_package,decode
from vm_release import trusted
from pathlib import Path

NAME="GOLD-REVIEW-BINDING.json"

def bound_policy(directory,commit,sequence,*,public_key=None):
    directory=Path(directory)
    report=(package.verify_signature(directory,commit,sequence,public_key) if public_key is not None
            else package.verify_contents(directory,commit,sequence))
    raw=package._read(directory/package.ENVELOPE,16384)
    if package._sha(raw)!=report["manifest_sha256"]:
        raise ValueError("Admin manifest changed")
    payload=package._read(directory/"bootstrap.tar.gz")
    if package._json(raw)["artifacts"]["bootstrap.tar.gz"]!={"bytes":len(payload),"sha256":package._sha(payload)}:
        raise ValueError("bootstrap changed")
    files=package.verified_bootstrap_payload(payload,commit)
    if NAME not in files:raise ValueError("Gold binding missing")
    doc=decode(files[NAME])
    if (type(doc) is not dict or set(doc)!={"version","scope","gold_policy"}
        or type(doc["version"]) is not int or doc["version"]!=1 or doc["scope"]!="gold_demo_review_binding"):
        raise ValueError("invalid Gold binding")
    p=doc["gold_policy"]
    p=validate_policy(p,p["commit"],p["manifest_sha256"])
    if p["version"] not in (2,3,4) or p["public_key_sha256"] is not None:
        raise ValueError("Gold binding must use Admin envelope trust")
    return report,p

def verify_bound_gold(directory,commit,sequence,base,candidate,recovery_manifest,*,public_key=None,trust=trusted):
    report,p=bound_policy(directory,commit,sequence,public_key=public_key)
    if p["version"] in (3,4):
        raw,before,after=verify_amendment_package(Path(base),Path(candidate),p,trust=trust)
    else:
        raw,before,after=verify_composite_package(Path(base),Path(candidate),Path(recovery_manifest),p,trust=trust)
    return dict(admin_commit=commit,admin_manifest_sha256=report["manifest_sha256"],
                gold_commit=p["commit"],gold_manifest_sha256=package._sha(raw),
                baseline_files=before,candidate_files=after,integrity_verified=True,
                admin_envelope_signature_verified=report["signature_verified"],
                gold_binding_signature_verified=report["signature_verified"],
                independent_review_verified=False,deployment_authorized=False,execution_effect="none")
