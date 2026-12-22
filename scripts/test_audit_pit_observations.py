import unittest
from scripts.audit_pit_observations import audit_row, audit

class PitObservationAuditTests(unittest.TestCase):
    def base(self):
        return {"first_public_at":"2024-03-20T10:00:00+08:00",
                "known_at":"2024-03-20T10:00:00+08:00",
                "captured_at":"2024-03-20T11:00:00+08:00",
                "source_time_precision":"timestamp","time_semantics_verified":True}

    def test_verified_time_chain_is_pit_ready(self):
        self.assertEqual(audit_row(self.base())["status"],"PIT_READY")

    def test_report_period_is_not_substitute_for_publication_time(self):
        row={"report_period":"2023-12-31","captured_at":"2024-03-20T10:00:00Z"}
        result=audit_row(row)
        self.assertEqual(result["status"],"NOT_PIT_READY")
        self.assertIn("first_public_at:missing",result["reasons"])

    def test_known_time_cannot_precede_publication(self):
        row=self.base(); row["known_at"]="2024-03-20T09:00:00+08:00"
        self.assertIn("known_before_first_publication",audit_row(row)["reasons"])

    def test_timezone_and_source_semantics_required(self):
        row=self.base(); row["known_at"]="2024-03-20T10:00:00"
        row["time_semantics_verified"]=False
        result=audit_row(row)
        self.assertIn("known_at:timezone_missing",result["reasons"])
        self.assertIn("source_time_semantics_unverified",result["reasons"])

    def test_aggregate_reports_not_ready_rows(self):
        result=audit([self.base(),{"report_period":"2023-12-31"}])
        self.assertEqual(result["rows"],2)
        self.assertEqual(result["pit_ready_rows"],1)
        self.assertFalse(result["strict_pit_ready"])

if __name__=="__main__": unittest.main()
