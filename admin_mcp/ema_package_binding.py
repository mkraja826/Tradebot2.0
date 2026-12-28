"""Verify EMA release binding through signed Admin envelope."""
import json
import hashlib
from pathlib import Path
import consolidated_package as package
from ema_package_verifier import verify_ema_package, EMA_STRATEGIES

def verify_bound_ema(directory, commit, sequence,
                     public_key, ema_directory):
    report = package.verify_signature(
        directory, commit, sequence, public_key
    )

    raw = (Path(directory) / 'bootstrap.tar.gz').read_bytes()
    envelope = (Path(directory) / package.ENVELOPE).read_bytes()

    if hashlib.sha256(envelope).hexdigest() != report['manifest_sha256']:
        raise ValueError('Envelope changed')

    evidence = json.loads(envelope)['artifacts']['bootstrap.tar.gz']
    if evidence != {
        'bytes': len(raw),
        'sha256': hashlib.sha256(raw).hexdigest()
    }:
        raise ValueError('Bootstrap changed')

    files = package.verified_bootstrap_payload(raw, commit)
    binding = json.loads(files['EMA-REVIEW-BINDING.json'])

    if binding.get('strategy') not in EMA_STRATEGIES:
        raise ValueError('Unknown EMA-family strategy')

    expected = {
        'version': 1,
        'scope': 'gold_demo_ema_review_binding',
        'symbol': 'XAUTUSD',
        'environment': 'demo',
        'strategy': binding['strategy'],
        'deployment_authorized': False
    }

    if set(binding) != set(expected) | {'commit', 'manifest_sha256'}:
        raise ValueError('Invalid binding fields')

    for key, value in expected.items():
        if type(binding[key]) is not type(value) or binding[key] != value:
            raise ValueError('Invalid EMA binding')

    result = verify_ema_package(
        ema_directory,
        binding['commit'],
        binding['manifest_sha256'],
        expected_strategy=binding['strategy']
    )

    return dict(
        result,
        admin_commit=commit,
        admin_signature_verified=True,
        ema_binding_verified=True,
        deployment_authorized=False
    )
