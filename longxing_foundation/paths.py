from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunPaths:
    """Standard layout under a single run root."""

    root: Path

    @property
    def raw(self) -> Path:
        return self.root / "raw"

    @property
    def normalized(self) -> Path:
        return self.root / "normalized"

    @property
    def checkpoints(self) -> Path:
        return self.root / "checkpoints"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"


def ensure_run_dirs(root: Path) -> RunPaths:
    p = RunPaths(root=root)
    for d in (p.raw, p.normalized, p.checkpoints, p.logs):
        d.mkdir(parents=True, exist_ok=True)
    return p
