"""Exclusive local runtime ownership."""

import fcntl
from contextlib import contextmanager
from pathlib import Path

@contextmanager
def exclusive_runtime(path):
    path = Path(path)

    with path.open("a+") as handle:
        try:
            fcntl.flock(
                handle.fileno(),
                fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError as exc:
            raise RuntimeError(
                "Runtime ownership already held"
            ) from exc

        try:
            yield
        finally:
            fcntl.flock(
                handle.fileno(),
                fcntl.LOCK_UN
            )
