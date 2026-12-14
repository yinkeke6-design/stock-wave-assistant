import unittest
from scripts.audit_main_wave_financial_features import audit

class FeatureAuditTests(unittest.TestCase):
    def test_reports_metric_missingness_and_sector_concentration(self):
        data={'summary':{'events':2},'edges':[
          {'event_id':'a','event_date':'2026-12-01','linked_code':'sh.600000','industry':'I65软件','link_confidence':'sector_proxy',
           'financial_pit':{'tables':{'profit':{'pubDate':'2026-10-30','values':{'roeAvg':'0.1'}}}}},
          {'event_id':'b','event_date':'2026-12-02','linked_code':'sh.600001','industry':'I65软件','link_confidence':'sector_proxy',
           'financial_pit':{'tables':{'profit':{'pubDate':'2026-10-31','values':{'roeAvg':'0.2'}}}}}]}
        r=audit(data)
        self.assertEqual(r['financial_metric_coverage']['roeAvg']['n'],2)
        self.assertEqual(r['financial_metric_coverage']['YOYNI']['missing'],2)
        self.assertEqual(r['top_industry']['share_pct'],100.0)
        self.assertEqual(r['no_lookahead_check'],'PASS')
    def test_cash_flow_metric_redundancy_counts_unique_issuers(self):
        data={'edges':[
          {'event_id':'a','event_date':'2026-01-01','linked_code':'sh.600000','financial_pit':{'tables':{'cash_flow':{'values':{'CFOToOR':'0.1','CFOToGr':'0.1'}}}}},
          {'event_id':'b','event_date':'2026-01-02','linked_code':'sh.600000','financial_pit':{'tables':{'cash_flow':{'values':{'CFOToOR':'0.1','CFOToGr':'0.1'}}}}},
          {'event_id':'c','event_date':'2026-01-03','linked_code':'sh.600001','financial_pit':{'tables':{'cash_flow':{'values':{'CFOToOR':'0.2','CFOToGr':'0.1'}}}}}]}
        r=audit(data)['metric_redundancy']['CFOToOR_vs_CFOToGr']
        self.assertEqual(r['comparable_rows'],3)
        self.assertEqual(r['unique_issuers_compared'],2)
        self.assertEqual(r['unique_issuers_exact_equal'],1)
        self.assertEqual(r['unique_issuers_exact_equal_pct'],50.0)
    def test_detects_future_publication(self):
        data={'edges':[{'event_id':'x','event_date':'2026-01-01','linked_code':'sh.600000',
          'financial_pit':{'tables':{'profit':{'pubDate':'2026-01-02','values':{}}}}}]}
        self.assertEqual(audit(data)['no_lookahead_check'],'FAIL')
    def test_detects_future_statement_period(self):
        data={'edges':[{'event_id':'x','event_date':'2026-01-01','linked_code':'sh.600000',
          'financial_pit':{'tables':{'profit':{'pubDate':'2025-10-30','statDate':'2026-03-31','values':{}}}}}]}
        r=audit(data)
        self.assertEqual(r['no_lookahead_check'],'FAIL')
        self.assertEqual(len(r['future_period_rows']),1)
if __name__=='__main__':unittest.main()
