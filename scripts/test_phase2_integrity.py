from __future__ import annotations
import unittest
from mainwave.beneficiary_evidence import _classify_beneficiary_evidence, _find_order_context_hits, _find_business_context_hits
from mainwave.radar_signal import generate_main_wave_signal
from run_event_timing_research import extract_events


class Phase2IntegrityTests(unittest.TestCase):
    def test_static_profile_alone_never_upgrades_historical_beneficiary(self):
        status, grade = _classify_beneficiary_evidence(
            has_structured_match=False, matched_revenue_pct=0,
            has_order_or_project_match=False, has_periodic_report_pit=True,
            has_periodic_report_body_match=False, has_filing_kw_match=False,
            has_fulltext_body_match=False, has_profile_kw_match=True,
        )
        self.assertEqual((status, grade), ("CONCEPT_ONLY", "C_PARTIAL"))

    def test_business_context_requires_anchor_and_keyword_in_same_sentence(self):
        self.assertEqual(_find_business_context_hits("风险提示：新能源尚未形成订单。公司主营业务包括新能源设备制造。", ["新能源"])[0]["business_anchor_hits"], ["主营业务"])
        self.assertEqual(_find_business_context_hits("新能源行业市场空间巨大。", ["新能源"]), [])

    def test_order_context_rejects_unformed_orders_and_framework_only(self):
        text = "风险提示：新能源尚未形成订单。公司签订新能源销售合同，合同金额明确。公司另签新能源框架协议。"
        hits = _find_order_context_hits(text, ["新能源"])
        self.assertEqual(len(hits), 1)
        self.assertIn("销售合同", hits[0]["order_term_hits"])

    def test_financial_tables_and_same_day_filings_are_deduplicated(self):
        events = extract_events({"code":"sh.600000", "modules": {
            "beneficiary_evidence":{"evidence_records":[
                {"evidence_grade":"B_FILING_ANNOUNCEMENT_PIT","published_date":"2024-03-20","title":"2023年年度报告全文","url":"https://x/a"},
                {"evidence_grade":"B_FILING_ANNOUNCEMENT_PIT","published_date":"2024-03-20","title":"2023年年度报告摘要","url":"https://x/b"},
                {"evidence_grade":"B_FILING_FULLTEXT_PIT","published_date":"2024-03-20","title":"其他公告","url":"https://x/c","order_body_verified":True},
            ]},
            "pit_financials":{"tables_meta":{
                "income":{"notice_date":"2024-03-20","source_url":"https://x/fin"},
                "balance":{"notice_date":"2024-03-20","source_url":"https://x/fin"},
                "cashflow":{"notice_date":"2024-03-20","source_url":"https://x/fin"},
            }}
        }})
        self.assertEqual(sum(x["event_type"]=="FINANCIAL_DISCLOSURE" for x in events),1)
        self.assertEqual(sum(x["event_type"]=="ORDER" for x in events),1)
        self.assertEqual(sum(x["event_type"]=="ISSUER_FILING" for x in events),0)
        self.assertEqual(next(x for x in events if x["event_type"]=="FINANCIAL_DISCLOSURE")["source_record_count"],3)

    def test_radar_does_not_emit_prelaunch_without_authoritative_benefit(self):
        out=generate_main_wave_signal(
            policy={"status":"NOT_AVAILABLE"}, pit_industry={"status":"NOT_AVAILABLE"},
            beneficiary={"beneficiary_status":"PRODUCT_TECH_RELATED","confidence_level":"C_PARTIAL"},
            financials={"status":"NOT_AVAILABLE"}, institutional_flow={},
            technical={"status":"COMPUTED_REAL_OHLCV","ma_bullish_aligned":True,"pre_breakout_unusual_activity":True},
        )
        self.assertEqual(out["tier"],"NO_SIGNAL")

    def test_radar_does_not_emit_prelaunch_without_technical_precursor(self):
        out=generate_main_wave_signal(
            policy={"status":"NOT_AVAILABLE"}, pit_industry={"status":"NOT_AVAILABLE"},
            beneficiary={"beneficiary_status":"DIRECT_BUSINESS","confidence_level":"B_AUTHORITATIVE"},
            financials={"status":"NOT_AVAILABLE"}, institutional_flow={},
            technical={"status":"COMPUTED_REAL_OHLCV","ma_bullish_aligned":False},
        )
        self.assertEqual(out["tier"],"NO_SIGNAL")

if __name__ == "__main__":
    unittest.main()
