from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Manifest:
    dataset_id: str
    run_id: str
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    files: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    coverage_complete: bool = False
    contract_pass: bool = False

    def add_file(self, path: Path, role: str) -> None:
        self.files.append(
            {
                "path": str(path),
                "role": role,
                "bytes": path.stat().st_size if path.exists() else 0,
                "sha256": sha256_file(path) if path.exists() else None,
            }
        )

    def bump(self, key: str, n: int = 1) -> None:
        self.counts[key] = int(self.counts.get(key, 0)) + n

    def finalize(self, path: Path) -> None:
        self.finished_at = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(asdict_manifest(self), ensure_ascii=False, indent=2), encoding="utf-8")


def asdict_manifest(m: Manifest) -> dict[str, Any]:
    return {
        "dataset_id": m.dataset_id,
        "run_id": m.run_id,
        "started_at": m.started_at,
        "finished_at": m.finished_at,
        "params": m.params,
        "counts": m.counts,
        "files": m.files,
        "notes": m.notes,
        "coverage_complete": m.coverage_complete,
        "contract_pass": m.contract_pass,
        "rules": {
            "empty_is_not_zero_events": True,
            "no_fake_source_public_at": True,
            "contract_pass_default_false": True,
        },
    }
