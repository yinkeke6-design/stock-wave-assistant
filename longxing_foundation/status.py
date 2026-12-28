from enum import Enum

class RowStatus(str, Enum):
    SUCCESS = "success"
    EMPTY_UNVERIFIED = "empty_unverified"
    FAILED = "failed"

class TaskStatus(str, Enum):
    SUCCESS = "success"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    FAILED = "failed"
