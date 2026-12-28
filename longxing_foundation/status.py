from __future__ import annotations

from enum import Enum


class RowStatus(str, Enum):
    SUCCESS = "success"
    EMPTY = "empty_unverified"
    FAILED = "failed"
    PARTIAL = "partial"


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    EMPTY = "empty_unverified"
    FAILED = "failed"
    BLOCKED = "blocked"
