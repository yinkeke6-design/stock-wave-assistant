"""Fail-closed strict PIT eligibility; never infer publication time."""
from datetime import datetime
from urllib.parse import urlparse

OFFICIAL_SUFFIXES = (".bse.cn", ".sse.com.cn", ".szse.cn", ".cninfo.com.cn", ".csrc.gov.cn")\nSTRICT_PIT_MODE = True

def _aware(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.tzinfo is not None and dt.utcoffset() is not None
    except (TypeError, ValueError):
        return False

def strict_pit_eligible(row):
    evidence = row.get("source_publication_evidence") or {}
    published = row.get("source_public_at")
    host = (urlparse(str(evidence.get("url") or "")).hostname or "").lower()
    official = any(host == suffix[1:] or host.endswith(suffix) for suffix in OFFICIAL_SUFFIXES)
    digest = str(evidence.get("source_payload_sha256") or "")
    return bool(
        row.get("source_public_at_verified") is True
        and _aware(published)
        and evidence.get("published_at") == published
        and evidence.get("document_id")
        and evidence.get("source_field")
        and len(digest) == 64
        and evidence.get("source_payload_hash_verified") is True
        and evidence.get("publisher")
        and official
    )

def strict_pit_filter(rows):
    return [row for row in rows if strict_pit_eligible(row)]
