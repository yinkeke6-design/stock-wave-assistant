import gzip,json,sqlite3,tempfile,unittest
from pathlib import Path
from scripts.collect_baostock_financial_pit import load_codes,init_checkpoint,export_atomic

class FinancialCollectorTests(unittest.TestCase):
    def test_reads_unique_candidate_issuers_from_linkage_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"linkage.json.gz"
            report={"edges":[{"linked_code":"sh.600000"},{"linked_code":"sz.000001"},{"linked_code":"sh.600000"},{"linked_code":""}]}
            with gzip.open(p,"wt",encoding="utf-8") as f: json.dump(report,f)
            self.assertEqual(load_codes(p),["sh.600000","sz.000001"])

    def test_checkpoint_persists_success_empty_and_failed_states(self):
        with tempfile.TemporaryDirectory() as td:
            db=init_checkpoint(Path(td)/"state.sqlite")
            with db:
                db.execute("INSERT INTO requests(request_key,status,row_count) VALUES(?,?,?)",("a","success",2))
                db.execute("INSERT INTO requests(request_key,status,row_count) VALUES(?,?,?)",("b","empty",0))
                db.execute("INSERT INTO requests(request_key,status,row_count,error) VALUES(?,?,?,?)",("c","failed",0,"timeout"))
            db.close()
            db=init_checkpoint(Path(td)/"state.sqlite")
            states=dict(db.execute("SELECT request_key,status FROM requests"))
            self.assertEqual(states,{"a":"success","b":"empty","c":"failed"})
            db.close()

    def test_atomic_export_contains_only_committed_rows(self):
        with tempfile.TemporaryDirectory() as td:
            db=init_checkpoint(Path(td)/"state.sqlite")
            with db:
                db.execute("INSERT INTO requests(request_key,status,row_count) VALUES(?,?,?)",("p","success",1))
                db.execute("INSERT INTO rows VALUES(?,?,?,?,?,?)",("p","profit","sh.600000","2026-04-30","2026-03-31",'{"pubDate":"2026-04-30"}'))
            out=Path(td)/"out.csv.gz"
            export_atomic(db,out)
            with gzip.open(out,"rt",encoding="utf-8") as f: lines=f.read().splitlines()
            self.assertEqual(len(lines),2)
            self.assertFalse(list(Path(td).glob("out.csv.gz.*.tmp")))
            db.close()

if __name__=="__main__": unittest.main()
