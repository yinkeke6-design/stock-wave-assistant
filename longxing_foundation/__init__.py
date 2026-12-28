"""Minimal shared foundation for A-share collectors. No domain archaeology."""

__version__ = "1.0.0"

from .paths import RunPaths, ensure_run_dirs
from .manifest import Manifest, sha256_file, sha256_bytes
from .checkpoint import CheckpointStore
from .status import RowStatus, TaskStatus
from .pit import PitStamp, pit_from_trade_date_only

__all__ = [
    "RunPaths",
    "ensure_run_dirs",
    "Manifest",
    "sha256_file",
    "sha256_bytes",
    "CheckpointStore",
    "RowStatus",
    "TaskStatus",
    "PitStamp",
    "pit_from_trade_date_only",
]
