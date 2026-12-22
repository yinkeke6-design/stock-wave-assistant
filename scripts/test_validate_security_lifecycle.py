import unittest
from scripts.validate_security_lifecycle import audit


class SecurityLifecycleAuditTests(unittest.TestCase):
    def valid(self):
        return {
            "security_observation_id": "obs-1",
            "security_key": "SSE:600000",
            "source_id": "exchange_registry",
            "source_record_id": "row-1",
            "captured_at": "2026-12-21T10:00:00+00:00",
            "known_at": "2026-12-20T08:00:00+00:00",
            "effective_from": "1999-11-10T00:00:00+00:00",
            "identity_resolution_status": "unresolved_observation_only",
            "security_id": None,
            "issuer_id": None
        }

    def test_valid_unresolved_observation_is_accepted_but_not_strict_pit(self):
        result = audit([self.valid()])
        self.assertTrue(result["passed"])
        self.assertFalse(result["strict_pit_ready"])

    def test_unresolved_observation_cannot_claim_permanent_identity(self):
        row = self.valid()
        row["issuer_id"] = "issuer-1"
        result = audit([row])
        self.assertIn("unresolved_identity_has_permanent_id",
                      [item["code"] for item in result["issues"]])

    def test_known_at_cannot_follow_capture_time(self):
        row = self.valid()
        row["known_at"] = "2026-12-22T00:00:00+00:00"
        result = audit([row])
        self.assertIn("known_after_capture", [item["code"] for item in result["issues"]])

    def test_effective_interval_must_be_ordered(self):
        row = self.valid()
        row["effective_to"] = "1998-01-01T00:00:00+00:00"
        result = audit([row])
        self.assertIn("invalid_effective_interval", [item["code"] for item in result["issues"]])

    def test_resolved_identity_requires_ids_and_evidence(self):
        row = self.valid()
        row["identity_resolution_status"] = "resolved"
        result = audit([row])
        codes = [item["code"] for item in result["issues"]]
        self.assertIn("resolved_identity_missing_ids", codes)

    def test_timezone_is_required_for_pit_timestamps(self):
        row = self.valid()
        row["known_at"] = "2026-12-20T08:00:00"
        result = audit([row])
        self.assertIn("invalid_timestamp", [item["code"] for item in result["issues"]])

    def test_resolved_identity_requires_evidence_id(self):
        row = self.valid()
        row.update({"identity_resolution_status": "resolved", "security_id": "sec-1", "issuer_id": "issuer-1"})
        result = audit([row])
        self.assertIn("resolved_identity_without_evidence", [item["code"] for item in result["issues"]])

    def test_same_security_key_cannot_overlap_two_issuers(self):
        a = self.valid()
        a.update({"identity_resolution_status": "resolved", "security_id": "sec-1", "issuer_id": "issuer-A", "identity_evidence_id": "ev-A"})
        b = dict(a)
        b.update({"security_observation_id": "obs-2", "issuer_id": "issuer-B", "identity_evidence_id": "ev-B", "captured_at": "2026-12-21T10:00:00+00:00"})
        result = audit([a, b])
        self.assertIn("security_key_overlapping_issuer_assignments", [item["code"] for item in result["issues"]])

    def test_sequential_issuer_change_is_not_overlap(self):
        a = self.valid()
        a.update({"identity_resolution_status": "resolved", "security_id": "sec-1", "issuer_id": "issuer-A", "identity_evidence_id": "ev-A", "effective_to": "2010-01-01T00:00:00+00:00"})
        b = dict(a)
        b.update({"security_observation_id": "obs-2", "issuer_id": "issuer-B", "identity_evidence_id": "ev-B", "effective_from": "2010-01-02T00:00:00+00:00", "effective_to": None, "captured_at": "2026-12-21T10:00:00+00:00"})
        result = audit([a, b])
        self.assertNotIn("security_key_overlapping_issuer_assignments", [item["code"] for item in result["issues"]])


if __name__ == "__main__":
    unittest.main()
