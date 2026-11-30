"""Unified commissioning runtime. No order transmission path."""
from dataclasses import replace
from btc_v2_research.demo_worker_lock import exclusive_worker
from btc_v2_research.demo_runtime_readiness import ReadinessEvidence, assess
from btc_v2_research.demo_scan_service import run

def commission(*, directory, provider, evidence_provider, emit, interval=15,
               stop=None, max_cycles=None):
    with exclusive_worker(directory):
        def checked_provider():
            evidence=evidence_provider()
            if type(evidence) is not ReadinessEvidence:
                raise ValueError("invalid readiness evidence")
            report=assess(replace(evidence,exclusive_worker_lock_held=True))
            emit(dict(event="btc_v3_readiness",**report))
            return provider()
        run(checked_provider,emit,interval=interval,stop=stop,max_cycles=max_cycles)
