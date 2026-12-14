import tempfile,gzip,json,unittest
from pathlib import Path
from scripts.probe_historical_financial_pit import sample_issuers,YEARS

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
    def test_years_cover_multiple_market_eras(self):
        self.assertEqual(YEARS,(2007,2010,2015,2020,2023,2024,2025,2026))
    def test_empty_universe_is_empty(self):
        self.assertEqual(sample_issuers({"edges":[]}),[])

if __name__=="__main__": unittest.main()
