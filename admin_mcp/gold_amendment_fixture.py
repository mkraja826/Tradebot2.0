"""Disposable exact-source fixtures for the existing amendment regressions."""
import json
from pathlib import Path
import shutil
import tempfile

_temp=None

def fixture_root():
    global _temp
    if _temp is not None:return Path(_temp.name)
    _temp=tempfile.TemporaryDirectory(prefix='gold-amendment-test-')
    root=Path(_temp.name)
    release=Path(__file__).resolve().parents[1]/'releases/gold-management-amendment'
    manifest=json.loads((release/'management-amendment-manifest.json').read_bytes())
    baseline=json.loads((release/'base-composite-manifest.json').read_bytes())
    for name in baseline['sha256']:
        src=release/'source'/name;dst=root/'fixture/base'/name
        dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dst)
    shutil.copyfile(release/'base-controller.py.source',root/'fixture/base/recover_trading/gold_v2_mark_controller.py')
    shutil.copyfile(release/'base-composite-manifest.json',root/'fixture/base/composite-review-manifest.json')
    for name in manifest['sha256']:
        dst=root/'fixture/candidate'/name;dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(release/'source'/name,dst)
    shutil.copyfile(release/'management-amendment-manifest.json',root/'fixture/candidate/management-amendment-manifest.json')
    shutil.copyfile(Path(__file__).with_name('gold-amendment-policy.candidate.json'),root/'gold-amendment-policy.candidate.json')
    return root
