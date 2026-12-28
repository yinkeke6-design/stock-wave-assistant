import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.build_suspension_acceptance_manifest import build


class SuspensionManifestTests(unittest.TestCase):
    def test_manifest_hashes_files_and_fails_closed_without_resume_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "out"
            (output / "tasks").mkdir(parents=True)
            source = root / "collector.py"
            source.write_text("print('collector')\n", encoding="utf-8")
            (output / "raw.jsonl").write_text(
                json.dumps({"source_record_id": "r1", "payload": {"x": 1}}) + "\n",
                encoding="utf-8",
            )
            row = {"event_id": "e1", "source_public_at": "UNKNOWN", "known_at": "UNKNOWN"}
            (output / "normalized.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            (output / "checkpoint.json").write_text(
                json.dumps({"schema": "longxing.suspension-checkpoint.v1", "completed_dates": ["2024-01-01"]}),
                encoding="utf-8",
            )
            (output / "run_summary.json").write_text(json.dumps({
                "requested_start": "2024-01-01", "requested_end": "2024-01-01",
                "dates_acquired_this_run": 1, "resumed_from_checkpoint": False,
                "timestamp_limitations": ["publication time unknown"],
            }), encoding="utf-8")
            task = output / "tasks" / "2024-01-01.json"
            task.write_text(json.dumps({"status": "completed"}), encoding="utf-8")
            with patch.dict("os.environ", {
                "GITHUB_RUN_ID": "12345", "GITHUB_SHA": "a" * 40,
                "GITHUB_REPOSITORY": "owner/repo",
            }, clear=True):
                manifest = build(output, source)
            self.assertFalse(manifest["coverage"]["complete"])
            self.assertFalse(manifest["pagination"]["resume_verified"])
            self.assertFalse(manifest["tests"]["forced_kill_resume_passed"])
            self.assertEqual(manifest["collector_commit_sha"], "a" * 40)
            for item in [
                manifest["files"]["raw"], manifest["files"]["normalized"],
                manifest["pagination"]["checkpoint"], manifest["tasks"][0]["evidence"],
                manifest["collector_entrypoint"],
            ]:
                target = output / item["path"]
                self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), item["sha256"])
            self.assertTrue((output / "manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
