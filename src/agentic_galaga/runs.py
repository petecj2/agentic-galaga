"""Run directories: ``runs/<timestamp>-<tag>/``, gitignored.

Only creation for now. Pruning (`clean`) ports from agentic-pac-man once there
are enough runs to need it; it depends on this naming convention, so keep it.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from .config import RUNS_DIR

TIMESTAMP_FORMAT = "%Y-%m-%dT%H-%M-%S"


def new_run_dir(tag: str, runs_dir: Path = RUNS_DIR) -> Path:
    """Create and return a fresh run directory for ``tag``."""
    stamp = dt.datetime.now().strftime(TIMESTAMP_FORMAT)
    path = runs_dir / f"{stamp}-{tag}"
    path.mkdir(parents=True, exist_ok=True)
    return path
