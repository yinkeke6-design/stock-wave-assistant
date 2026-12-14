import gzip, json, tempfile, unittest
from pathlib import Path
from scripts.unify_main_wave_linkage import build

class UnifiedLinkageTests(unittest.TestCase):
    def test_keeps_proxy_unverified_and_no_signal(self):
        linkage={"summary":{"events":1},"edges":[{
            "event_id":"e1","event_date":"2026-12-01","linked_code":"sh.600004",
            "link_method":"event_sector_to_pit_industry","industry":"airline",
            "industry_snapshot_date":"2026-11-30","price_link_status":"available_prior_session"
        }]}
        with tempfile.TemporaryDirectory() as td:
            fp=Path(td)/"financial.csv.gz"
            rows=[]
            for table in ("profit","growth","operation","balance","cash_flow"):
                payload={"roeAvg":"1","YOYNI":"2","NRTurnRatio":"3","currentRatio":"4","CFOToOR":"5"}
                rows.append({"table":table,"code":"sh.600004","pubDate":"2026-04-30",
                             "statDate":"2026-03-31","payload_json":json.dumps(payload)})
            import csv
            with gzip.open(fp,"wt",newline="",encoding="utf-8") as f:
                w=csv.DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
                w.writeheader(); w.writerows(rows)
            result, summary=build(linkage,fp)
        edge=result["edges"][0]
        self.assertEqual(edge["beneficiary_verification"],"sector_proxy_unverified")
        self.assertEqual(edge["trade_signal"],"NONE_LINKAGE_ONLY")
        self.assertTrue(edge["financial_pit"]["all_five_tables_available"])
        self.assertEqual(summary["edges_with_complete_feature_chain"],1)
        self.assertFalse(summary["trade_signal_generated"])


    def test_exact_issuer_code_is_counted_as_exact_but_not_verified_exposure(self):
        linkage={"summary":{"events":1},"edges":[{
            "event_id":"e3","event_date":"2026-12-01","linked_code":"sh.600004",
            "link_method":"issuer_code_exact","industry":"airline",
            "industry_snapshot_date":"2026-11-30","price_link_status":"available_prior_session"
        }]}
        with tempfile.TemporaryDirectory() as td:
            fp=Path(td)/"financial.csv.gz"
            import csv
            with gzip.open(fp,"wt",newline="",encoding="utf-8") as f:
                w=csv.DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
                w.writeheader()
            result, summary=build(linkage,fp)
        self.assertEqual(result["edges"][0]["beneficiary_verification"],
                         "exact_issuer_reference_unverified_business_exposure")
        self.assertEqual(summary["exact_issuer_edges"],1)
        self.assertFalse(summary["verified_company_beneficiary_exposure"])

    def test_rejects_future_financial_publication(self):
        linkage={"summary":{"events":1},"edges":[{
            "event_id":"e2","event_date":"2025-03-01","linked_code":"sh.600004",
            "link_method":"exact_issuer_code","industry":"x","industry_snapshot_date":"2025-02-28",
            "price_link_status":"available_prior_session"
        }]}
        with tempfile.TemporaryDirectory() as td:
            fp=Path(td)/"financial.csv.gz"
            import csv
            with gzip.open(fp,"wt",newline="",encoding="utf-8") as f:
                w=csv.DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
                w.writeheader()
                w.writerow({"table":"profit","code":"sh.600004","pubDate":"2025-04-30",
                             "statDate":"2024-12-31","payload_json":"{}"})
            result, _=build(linkage,fp)
        self.assertEqual(result["edges"][0]["financial_pit"]["table_count"],0)

if __name__ == "__main__":
    unittest.main()
