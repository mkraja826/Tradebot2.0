"""Continuous simulation-only runtime."""

from .runtime import Runtime
from .simulated_runtime import SimulatedRuntime


def build_runner(scheduler, execution, snapshot,
                 interval=15):
    coordinator = SimulatedRuntime(
        scheduler, execution, snapshot
    )
    return Runtime(
        coordinator, interval=interval
    )
