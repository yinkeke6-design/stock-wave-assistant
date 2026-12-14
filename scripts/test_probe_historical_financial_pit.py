import tempfile,unittest
from pathlib import Path
from scripts.probe_historical_financial_pit import sample_issuers,YEARS,load_checkpoint

class HistoricalPITProbeTests(unittest.TestCase):
    def test_samples_are_stratified_and_deterministic(self):
        report={"edges":[
          {"linked_code":"sh.600000","industry":"银行"},
          {"linked_code":"sh.600001","industry":"银行"},
          {"linked_code":"sh.600002","industry":"银行"},
          {"linked_code":"sz.000001","industry":"软件"},
          {"linked_code":"sz.000002","industry":"软件"}]}
        self.assertEqual(sample_issuers(report,2,10),[
          ("软件","sz.000001"),("软件","sz.000002"),
          ("银行","sh.600000"),("银行","sh.600001")])
    def test_years_cover_continuous_history_since_2007(self):
        self.assertEqual(YEARS,tuple(range(2007,2027)))
    def test_empty_universe_is_empty(self):
        self.assertEqual(sample_issuers({"edges":[]}),[])
    def test_checkpoint_resume_keys(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"requests.jsonl"
            p.write_text('{"key":"sh.600000|2007|1|profit","successful":true}\n',encoding="utf-8")
            loaded=load_checkpoint(p)
            self.assertIn("sh.600000|2007|1|profit",loaded)
            self.assertTrue(loaded["sh.600000|2007|1|profit"]["successful"])

if __name__=="__main__": unittest.main()
