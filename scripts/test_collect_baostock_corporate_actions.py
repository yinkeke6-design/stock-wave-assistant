import gzip, hashlib, json, tempfile, unittest
from pathlib import Path
from scripts.collect_baostock_corporate_actions import (
    atomic_bytes, atomic_json, build_code_year_tasks, migrate_legacy_archive,
    rebuild_raw_archive, task_chunk_bytes, task_chunk_path, verify_task_chunks, collect_eastmoney, build_eastmoney_report_periods,
)

class CorporateActionCollectorTests(unittest.TestCase):
    def test_code_year_ranges_respect_ipo_year(self):
        universe = [
            {"code": "sh.600001", "ipoDate": "1999-11-10"},
            {"code": "sz.000001", "ipoDate": "1991-04-03"},
            {"code": "bj.430001", "ipoDate": "2010-01-01"},
        ]
        selected, tasks = build_code_year_tasks(universe, 1990, 1992, 0, 1)
        self.assertEqual([x["code"] for x in selected],
                         ["bj.430001", "sh.600001", "sz.000001"])
        self.assertEqual(tasks, [
            ("sz.000001", 1991), ("sz.000001", 1992),
        ])

    def test_shards_are_disjoint_and_cover_universe(self):
        universe = [{"code": f"sh.{i:06d}", "ipoDate": "2000-01-01"} for i in range(11)]
        shards = [build_code_year_tasks(universe, 2000, 2001, i, 4) for i in range(4)]
        selected_codes = [x["code"] for selected, _ in shards for x in selected]
        self.assertEqual(sorted(selected_codes), sorted(x["code"] for x in universe))
        self.assertEqual(len(selected_codes), len(set(selected_codes)))
        all_tasks = [task for _, tasks in shards for task in tasks]
        self.assertEqual(len(all_tasks), 22)
        self.assertEqual(len(all_tasks), len(set(all_tasks)))

    def test_invalid_shard_rejected(self):
        with self.assertRaises(ValueError):
            build_code_year_tasks([], 2000, 2001, 4, 4)

    def test_immutable_chunks_rebuild_aggregate_after_interrupted_rewrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payloads = [
                {"task_id": "sh.600000:2024:report", "status": "records", "rows": [["a"]]},
                {"task_id": "sh.600000:2025:report", "status": "queried_empty_unverified", "rows": []},
            ]
            chunks = {}
            for payload in payloads:
                encoded = task_chunk_bytes(payload)
                path = task_chunk_path(root, payload["task_id"])
                atomic_bytes(path, encoded)
                chunks[payload["task_id"]] = {
                    "file": str(path.relative_to(root)),
                    "sha256": hashlib.sha256(encoded).hexdigest(),
                    "status": payload["status"],
                    "row_count": len(payload["rows"]),
                }
            state = {
                "schema_version": 1, "shard_index": 0, "shard_count": 1,
                "completed_tasks": sorted(chunks), "task_chunks": chunks,
            }
            atomic_json(root / "checkpoint.json", state)
            raw_path = root / "corporate-actions-shard-0.jsonl.gz"
            raw_path.write_bytes(b"interrupted partial gzip")
            loaded = json.loads((root / "checkpoint.json").read_text(encoding="utf-8"))
            verified_chunks, completed, invalid = verify_task_chunks(root, loaded)
            self.assertEqual(completed, set(chunks))
            self.assertEqual(invalid, [])
            rebuild_raw_archive(root, raw_path, verified_chunks)
            with gzip.open(raw_path, "rt", encoding="utf-8") as stream:
                rebuilt = [json.loads(line) for line in stream]
            self.assertEqual([x["task_id"] for x in rebuilt], sorted(chunks))

    def test_corrupt_task_chunk_is_removed_from_completed_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task_id = "sh.600000:2024:report"
            encoded = task_chunk_bytes({"task_id": task_id, "rows": []})
            path = task_chunk_path(root, task_id)
            atomic_bytes(path, encoded)
            state = {
                "completed_tasks": [task_id],
                "task_chunks": {task_id: {
                    "file": str(path.relative_to(root)),
                    "sha256": "0" * 64,
                }},
            }
            chunks, completed, invalid = verify_task_chunks(root, state)
            self.assertEqual(completed, set())
            self.assertEqual(invalid, [task_id])
            self.assertNotIn(task_id, chunks)



    def test_checkpoint_chunk_path_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "archive"
            root.mkdir()
            outside = Path(directory) / "outside.gz"
            outside.write_bytes(task_chunk_bytes({"task_id": "outside", "rows": []}))
            task_id = "sh.600000:2024:report"
            state = {"completed_tasks": [task_id], "task_chunks": {task_id: {
                "file": "../outside.gz",
                "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
            }}}
            chunks, completed, invalid = verify_task_chunks(root, state)
            self.assertEqual(completed, set())
            self.assertEqual(invalid, [task_id])
            self.assertNotIn(task_id, chunks)

    def test_rebuild_refuses_chunk_path_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "archive"
            root.mkdir()
            outside = Path(directory) / "outside.gz"
            outside.write_bytes(task_chunk_bytes({"task_id": "outside", "rows": []}))
            raw_path = root / "aggregate.jsonl.gz"
            with self.assertRaisesRegex(RuntimeError, "outside archive root"):
                rebuild_raw_archive(root, raw_path, {"task": {
                    "file": "../outside.gz",
                    "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
                }})
    def test_legacy_archive_is_migrated_to_verified_task_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_path = root / "corporate-actions-shard-0.jsonl.gz"
            payload = {"task_id": "sh.600000:2024:report", "status": "records", "rows": [["a"]]}
            with gzip.open(raw_path, "wt", encoding="utf-8") as stream:
                stream.write(json.dumps(payload) + "\n")
            state = {"completed_tasks": [payload["task_id"]]}
            migrate_legacy_archive(root, raw_path, state)
            chunks, completed, invalid = verify_task_chunks(root, state)
            self.assertEqual(completed, {payload["task_id"]})
            self.assertEqual(invalid, [])
            self.assertIn(payload["task_id"], chunks)

if __name__ == "__main__":
    unittest.main()

    def test_eastmoney_period_collector_archives_raw_and_normalized_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            calls = []
            def provider(period):
                calls.append(period)
                return [{
                    "代码": "600000", "名称": "浦发银行", "预案公告日": "2026-10-28",
                    "最新公告日期": "2026-10-28", "股权登记日": "2026-11-05",
                    "除权除息日": "2026-11-06", "方案进度": "实施",
                }]
            result = collect_eastmoney(directory, ["20260930"], provider=provider)
            root = Path(directory)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            rows = [json.loads(line) for line in (root / "corporate-actions-eastmoney-normalized.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(calls, ["20260930"])
            self.assertEqual(result, 0)
            self.assertEqual(manifest["counts"]["rows"], 1)
            self.assertEqual(rows[0]["security_code"], "600000")
            self.assertEqual(rows[0]["source_public_at"], "UNKNOWN")
            self.assertEqual(rows[0]["report_period"], "20260930")
            self.assertTrue((root / "raw" / "20260930.jsonl").is_file())
            self.assertTrue((root / "normalized" / "20260930.jsonl").is_file())
            self.assertFalse(manifest["strict_pit_ready"])

    def test_eastmoney_full_history_period_window_is_quarterly_and_bounded(self):
        periods = build_eastmoney_report_periods(2024, 2025)
        self.assertEqual(periods[0], "20240331")
        self.assertEqual(periods[-1], "20251231")
        self.assertEqual(len(periods), 8)
        with self.assertRaises(ValueError):
            build_eastmoney_report_periods(2026, 2025)


def test_eastmoney_contract_v2_package_is_hash_verified_and_fail_closed(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setenv("GITHUB_RUN_ID", "987654321")
    monkeypatch.setenv("COLLECTOR_UNIT_TESTS_PASSED", "1")
    def provider(period):
        return [{
            "代码": "600000", "名称": "浦发银行", "预案公告日": "2026-10-28",
            "最新公告日期": "2026-10-28", "股权登记日": "2026-11-05",
            "除权除息日": "2026-11-06", "方案进度": "实施",
        }]
    package_root=tmp_path/"contract"
    result=collect_eastmoney(str(tmp_path/"source"),["20260930"],provider=provider,
                             contract_artifact_root=str(package_root))
    assert result==0
    domain=package_root/"corporate_action_event_history"
    manifest=json.loads((domain/"manifest.json").read_text(encoding="utf-8"))
    raw=(domain/"raw.jsonl").read_bytes()
    normalized=(domain/"normalized.jsonl").read_bytes()
    assert manifest["schema"]=="longxing.collector-contract.v2"
    assert manifest["coverage"]["complete"] is False
    coverage_ref=manifest["coverage"]["evidence"][0]
    coverage_file=domain/coverage_ref["path"]
    assert coverage_ref["sha256"]==hashlib.sha256(coverage_file.read_bytes()).hexdigest()
    assert manifest["strict_pit_ready"] is False
    assert manifest["tests"]["unit_tests_passed"] is True
    assert manifest["files"]["raw"]["sha256"]==hashlib.sha256(raw).hexdigest()
    assert manifest["files"]["normalized"]["sha256"]==hashlib.sha256(normalized).hexdigest()
    row=json.loads(normalized.decode("utf-8").splitlines()[0])
    raw_row=json.loads(raw.decode("utf-8").splitlines()[0])
    assert row["dataset_id"]=="corporate_action_event_history"
    assert raw_row["dataset_id"]=="corporate_action_event_history"
    assert row["source_public_at"]=="UNKNOWN"
    assert row["first_public_at"] is None
    assert row["known_at"] and row["captured_at"]


def test_eastmoney_attempt_checkpoint_is_durable_before_provider_call(tmp_path):
    checkpoint=tmp_path/"source"/"checkpoint.json"
    def provider(period):
        state=json.loads(checkpoint.read_text(encoding="utf-8"))
        assert state["in_progress_period"]==period
        assert state["updated_at"]
        return [{"代码":"600000","名称":"浦发银行","预案公告日":"2026-10-28"}]
    result=collect_eastmoney(str(tmp_path/"source"),["20260930"],provider=provider)
    state=json.loads(checkpoint.read_text(encoding="utf-8"))
    assert result==0
    assert state["in_progress_period"] is None
    assert state["completed_periods"]==["20260930"]


def test_eastmoney_retries_transient_provider_failures(tmp_path, monkeypatch):
    calls = []
    def flaky_provider(period):
        calls.append(period)
        if len(calls) < 3:
            raise ConnectionError("Response ended prematurely")
        return [{"代码": "600000", "名称": "浦发银行", "预案公告日": "2026-10-28"}]
    monkeypatch.setenv("EASTMONEY_REQUEST_ATTEMPTS", "4")
    monkeypatch.setattr("scripts.collect_baostock_corporate_actions.time.sleep", lambda _: None)
    result = collect_eastmoney(str(tmp_path / "source"), ["20260930"], provider=flaky_provider)
    manifest = json.loads((tmp_path / "source" / "manifest.json").read_text(encoding="utf-8"))
    assert result == 0
    assert calls == ["20260930", "20260930", "20260930"]
    assert manifest["counts"]["rows"] == 1
    assert manifest["counts"]["failed"] == 0
