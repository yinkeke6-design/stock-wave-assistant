import gzip,json,tempfile,unittest
from pathlib import Path
from scripts.collect_baostock_financial_pit import load_codes

class FinancialCollectorTests(unittest.TestCase):
    def test_reads_unique_candidate_issuers_from_linkage_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"linkage.json.gz"
            report={"edges":[{"linked_code":"sh.600000"},{"linked_code":"sz.000001"},
                             {"linked_code":"sh.600000"},{"linked_code":""}]}
            with gzip.open(p,"wt",encoding="utf-8") as f: json.dump(report,f)
            self.assertEqual(load_codes(p),["sh.600000","sz.000001"])

if __name__=="__main__": unittest.main()
