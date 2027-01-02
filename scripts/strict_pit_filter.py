"""Fail-closed, data-class-aware strict PIT eligibility.

Official publication time is required only for official source events. Market
observations and derived metrics use evidenced availability time and lineage.
A trade date, captured_at, known_at, or computed_at never substitutes for
available_at or a strategy decision timestamp.
"""
from datetime import datetime
from urllib.parse import urlparse

OFFICIAL_SUFFIXES = (".bse.cn", ".sse.com.cn", ".szse.com.cn", ".cninfo.com.cn", ".csrc.gov.cn")
STRICT_PIT_MODE = True


def _aware(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.tzinfo is not None and dt.utcoffset() is not None
    except (TypeError, ValueError):
        return False


def _at_or_before(available_at, decision_at):
    if not (_aware(available_at) and _aware(decision_at)):
        return False
    return datetime.fromisoformat(str(available_at).replace("Z", "+00:00")) <= datetime.fromisoformat(
        str(decision_at).replace("Z", "+00:00")
    )


def _valid_official_event(row):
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


def _valid_market_observation(row):
    digest = str(row.get("source_payload_sha256") or "")
    return bool(
        row.get("trade_date")
        and (row.get("source") or row.get("provider"))
        and row.get("source_payload_path")
        and len(digest) == 64
        and row.get("source_payload_hash_verified") is True
        and _aware(row.get("captured_at"))
        and _aware(row.get("available_at"))
        and _aware(row.get("known_at"))
    )


def _valid_derived_metric(row):
    digest = str(row.get("input_snapshot_sha256") or "")
    inputs = row.get("input_dataset_ids")
    return bool(
        row.get("observation_date")
        and row.get("formula_id")
        and row.get("formula_version")
        and isinstance(inputs, list) and len(inputs) > 0
        and row.get("input_snapshot_path")
        and len(digest) == 64
        and row.get("input_snapshot_hash_verified") is True
        and _aware(row.get("computed_at"))
        and _aware(row.get("available_at"))
        and _aware(row.get("known_at"))
    )


def strict_pit_eligible(row):
    """Return true only when class-specific lineage is verified and available in time."""
    data_class = row.get("data_class") or row.get("record_class")
    decision_at = row.get("pit_decision_at")
    if not _aware(decision_at):
        return False
    if data_class == "official_source_event":
        valid = _valid_official_event(row)
        available_at = row.get("source_public_at")
    elif data_class == "market_observation":
        valid = _valid_market_observation(row)
        available_at = row.get("available_at")
    elif data_class == "derived_metric":
        valid = _valid_derived_metric(row)
        available_at = row.get("available_at")
    else:
        return False
    return valid and _at_or_before(available_at, decision_at)


def strict_pit_filter(rows):
    return [row for row in rows if strict_pit_eligible(row)]
