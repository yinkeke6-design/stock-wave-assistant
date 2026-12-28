from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class RunPaths:
    root: Path
    raw: Path
    normalized: Path
    checkpoints: Path
    logs: Path
    manifest_path: Path

def ensure_run_dirs(root: str | Path) -> RunPaths:
    root = Path(root)
    raw, normalized = root / "raw", root / "normalized"
    checkpoints, logs = root / "checkpoints", root / "logs"
    for path in (raw, normalized, checkpoints, logs):
        path.mkdir(parents=True, exist_ok=True)
    return RunPaths(root, raw, normalized, checkpoints, logs, root / "manifest.json")
