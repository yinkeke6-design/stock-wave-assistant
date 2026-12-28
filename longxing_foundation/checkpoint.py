from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class CheckpointStore:
    """Simple JSON checkpoint for resume. Idempotent skip of completed keys."""

    def __init__(self, path: Path):
        self.path = path
        self._data: dict[str, Any] = {"completed_keys": [], "meta": {}}
        if path.exists():
            self._data = json.loads(path.read_text(encoding="utf-8"))
            self._data.setdefault("completed_keys", [])
            self._data.setdefault("meta", {})

    def is_done(self, key: str) -> bool:
        return key in self._data["completed_keys"]

    def mark_done(self, key: str) -> None:
        if key not in self._data["completed_keys"]:
            self._data["completed_keys"].append(key)
        self.save()

    def set_meta(self, **kwargs: Any) -> None:
        self._data["meta"].update(kwargs)
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
