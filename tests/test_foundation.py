import json
from pathlib import Path

from longxing_foundation import (
    CheckpointStore,
    Manifest,
    ensure_run_dirs,
    pit_from_trade_date_only,
    sha256_bytes,
)


def test_paths(tmp_path: Path):
    p = ensure_run_dirs(tmp_path / "run1")
    assert p.raw.is_dir()
    assert p.manifest_path.name == "manifest.json"


def test_checkpoint_resume(tmp_path: Path):
    cp = CheckpointStore(tmp_path / "cp.json")
    assert not cp.is_done("a")
    cp.mark_done("a")
    cp2 = CheckpointStore(tmp_path / "cp.json")
    assert cp2.is_done("a")


def test_pit_no_fake_publish():
    pit = pit_from_trade_date_only(trade_date="2020-01-02", captured_at="2026-01-01T00:00:00Z")
    assert pit.source_public_at is None
    assert pit.source_public_at_status == "UNKNOWN"
    assert pit.known_at_precision == "date_eod_aggregate"


def test_manifest_hash(tmp_path: Path):
    f = tmp_path / "x.txt"
    f.write_text("hello", encoding="utf-8")
    m = Manifest(dataset_id="demo", run_id="r1")
    m.add_file(f, "raw")
    m.bump("success", 1)
    out = tmp_path / "manifest.json"
    m.finalize(out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["contract_pass"] is False
    assert data["files"][0]["sha256"] == sha256_bytes(b"hello")
