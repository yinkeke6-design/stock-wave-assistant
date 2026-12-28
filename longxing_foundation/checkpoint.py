from __future__ import annotations
import json
from pathlib import Path
from typing import Iterable

class CheckpointStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"completed": []})

    def _read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data):
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def is_done(self, key: str) -> bool:
        return key in set(self._read().get("completed", []))

    def mark_done(self, key: str) -> None:
        data = self._read()
        completed = set(data.get("completed", []))
        completed.add(key)
        data["completed"] = sorted(completed)
        self._write(data)

    def pending(self, keys: Iterable[str]) -> list[str]:
        done = set(self._read().get("completed", []))
        return [key for key in keys if key not in done]
