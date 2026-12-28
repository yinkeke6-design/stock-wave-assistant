from __future__ import annotations
import hashlib, json
from pathlib import Path
from datetime import datetime, timezone

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

def sha256_file(path: str | Path) -> str:
    return sha256_bytes(Path(path).read_bytes())

class Manifest:
    def __init__(self, dataset_id: str, run_id: str):
        self.data = {
            "dataset_id": dataset_id, "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status_counts": {"success": 0, "empty_unverified": 0, "failed": 0},
            "files": [], "contract_pass": False,
        }

    def add_file(self, path: str | Path, layer: str) -> None:
        p = Path(path)
        self.data["files"].append({
            "path": str(p), "layer": layer, "size_bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        })

    def bump(self, status: str, count: int = 1) -> None:
        if status not in self.data["status_counts"]:
            raise ValueError(f"unsupported status: {status}")
        if count < 0:
            raise ValueError("count must be non-negative")
        self.data["status_counts"][status] += count

    def finalize(self, path: str | Path) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        self.data["files"] = sorted(self.data["files"], key=lambda x: (x["layer"], x["path"]))
        p.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
