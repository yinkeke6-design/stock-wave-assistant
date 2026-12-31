import unittest

from audit_workflow_artifacts import build_inventory


class ArtifactInventoryTests(unittest.TestCase):
    def test_completed_announcement_run_keeps_artifact_and_coverage_separate(self):
        runs = [{
            "id": 10,
            "name": "Full-universe announcement backfill",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        artifacts = [{
            "name": f"company-announcements-shard-{i}-10",
            "size_in_bytes": 100,
            "expired": False,
            "workflow_run": {"id": 10},
        } for i in range(20)]
        report = build_inventory(runs, artifacts, "2026-12-23T00:00:00Z")
        row = report["runs"][0]
        self.assertEqual(row["artifact_count"], 20)
        self.assertEqual(row["shard_artifact_counts"]["announcements"], 20)
        self.assertFalse(report["summary"]["coverage_claimed_complete"])
        self.assertFalse(report["summary"]["strategy_live_approval"])

    def test_failed_run_with_artifacts_is_still_flagged(self):
        runs = [{
            "id": 11,
            "name": "Eight-domain D4-D8 event candidate backfill",
            "status": "completed",
            "conclusion": "failure",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        artifacts = [{
            "name": f"domain-event-candidates-shard-{i}-11",
            "size_in_bytes": 10,
            "expired": False,
            "workflow_run": {"id": 11},
        } for i in range(8)]
        report = build_inventory(runs, artifacts, "2026-12-23T00:00:00Z")
        self.assertEqual(report["runs"][0]["artifact_count"], 8)
        self.assertTrue(any(
            f["kind"] == "data_workflow_non_success"
            for f in report["findings"]
        ))

    def test_missing_shard_artifacts_are_reported(self):
        runs = [{
            "id": 12,
            "name": "Full-universe announcement backfill",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        artifacts = [{
            "name": "company-announcements-shard-0-12",
            "size_in_bytes": 10,
            "expired": False,
            "workflow_run": {"id": 12},
        }]
        report = build_inventory(runs, artifacts, "2026-12-23T00:00:00Z")
        self.assertTrue(any(
            f["kind"] == "shard_artifact_set_incomplete"
            and f["observed_shard_artifacts"] == 1
            and f["expected_shards"] == 20
            for f in report["findings"]
        ))

    def test_expired_artifacts_do_not_count_as_live_shards(self):
        runs = [{
            "id": 14,
            "name": "Full-universe announcement backfill",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        artifacts = [{
            "name": f"company-announcements-shard-{i}-14",
            "size_in_bytes": 10,
            "expired": i != 0,
            "workflow_run": {"id": 14},
        } for i in range(20)]
        report = build_inventory(runs, artifacts, "2026-12-23T00:00:00Z")
        self.assertEqual(report["runs"][0]["artifact_count"], 20)
        self.assertEqual(report["runs"][0]["unexpired_artifact_count"], 1)
        self.assertEqual(report["runs"][0]["shard_artifact_counts"]["announcements"], 1)

    def test_retry_artifacts_for_same_shard_count_once(self):
        runs = [{
            "id": 15,
            "name": "Historical A-share data audit",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        artifacts = [
            {
                "name": "baostock-audit-shard-0-attempt-1",
                "size_in_bytes": 10,
                "expired": False,
                "workflow_run": {"id": 15},
            },
            {
                "name": "baostock-audit-shard-0-attempt-2",
                "size_in_bytes": 10,
                "expired": False,
                "workflow_run": {"id": 15},
            },
            {
                "name": "baostock-audit-shard-1-attempt-1",
                "size_in_bytes": 10,
                "expired": False,
                "workflow_run": {"id": 15},
            },
        ]
        report = build_inventory(runs, artifacts, "2026-12-23T00:00:00Z")
        self.assertEqual(report["runs"][0]["artifact_count"], 3)
        self.assertEqual(report["runs"][0]["shard_artifact_counts"]["market"], 2)

    def test_pull_request_validation_is_not_expected_to_upload_full_data_shards(self):
        runs = [{
            "id": 16,
            "name": "Historical A-share data audit",
            "event": "pull_request",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        report = build_inventory(runs, [], "2026-12-23T00:00:00Z")
        self.assertFalse(any(
            f["kind"] == "completed_data_run_without_artifacts"
            for f in report["findings"]
        ))
        self.assertFalse(any(
            f["kind"] == "shard_artifact_set_incomplete"
            for f in report["findings"]
        ))

    def test_non_data_runs_are_excluded(self):
        runs = [{
            "id": 13,
            "name": "Website lint",
            "status": "completed",
            "conclusion": "success",
            "created_at": "2026-12-23T00:00:00Z",
        }]
        report = build_inventory(runs, [], "2026-12-23T00:00:00Z")
        self.assertEqual(report["runs"], [])
        self.assertEqual(report["summary"]["data_related_run_count"], 0)


if __name__ == "__main__":
    unittest.main()
