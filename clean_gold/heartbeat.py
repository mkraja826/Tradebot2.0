"""Atomic EMA runtime status reporting."""
import json
import os
import tempfile
import time
from pathlib import Path

class Heartbeat:
    def __init__(self, path):
        self.path = Path(path)

    def publish(self, result=None, error=None):
        report = {
            "symbol": "XAUTUSD",
            "mode": "demo_ema_multiframe",
            "timestamp": time.time(),
            "pid": os.getpid(),
            "controller": {
                "status": (
                    "error" if error else
                    (result or {}).get("status", "unknown")
                )
            },
            "errors": [type(error).__name__] if error else [],
            "execution_effect": (
                (result or {}).get("execution_effect", "unknown")
            )
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)

        fd, name = tempfile.mkstemp(
            dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(report, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

        return report
