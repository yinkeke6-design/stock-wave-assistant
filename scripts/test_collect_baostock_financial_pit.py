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


    def test_merger_accepts_current_collector_summary_schema(self):
        from scripts.merge_baostock_financial_pit import merge
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"shards"; root.mkdir()
            for i in range(2):
                summary={"shard_index":i,"shard_count":2,"start_year":2020,"end_year":2021,
                         "requests_expected":40,"requests_attempted_this_run":20,
                         "requests_skipped_from_checkpoint":0,"request_states":{"success":18,"empty":2}}
                (root/f"financial-summary-{i}.json").write_text(json.dumps(summary),encoding="utf-8")
                with gzip.open(root/f"financial-shard-{i}.csv.gz","wt",newline="",encoding="utf-8") as f:
                    w=__import__("csv").DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
                    w.writeheader()
                    w.writerow({"table":"profit","code":f"sh.{600000+i}","pubDate":"2021-04-30","statDate":"2021-03-31","payload_json":"{}"})
            result=merge(root,Path(td)/"out.csv.gz",Path(td)/"summary.json",2)
            self.assertEqual(result["requests_expected"],80)
            self.assertEqual(result["rows_written"],2)
            self.assertEqual(result["start_year"],2020)

    def test_merger_rejects_duplicate_pit_keys(self):
        from scripts.merge_baostock_financial_pit import merge
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"shards"; root.mkdir()
            for i in range(2):
                summary={"shard_index":i,"shard_count":2,"start_year":2020,"end_year":2020,
                         "requests_expected":20,"requests_attempted_this_run":20,
                         "requests_skipped_from_checkpoint":0,"request_states":{"success":20}}
                (root/f"financial-summary-{i}.json").write_text(json.dumps(summary),encoding="utf-8")
                with gzip.open(root/f"financial-shard-{i}.csv.gz","wt",newline="",encoding="utf-8") as f:
                    w=__import__("csv").DictWriter(f,fieldnames=["table","code","pubDate","statDate","payload_json"])
                    w.writeheader()
                    w.writerow({"table":"profit","code":"sh.600000","pubDate":"2021-04-30","statDate":"2021-03-31","payload_json":"{}"})
            with self.assertRaisesRegex(SystemExit,"Duplicate financial PIT key"):
                merge(root,Path(td)/"out.csv.gz",Path(td)/"summary.json",2)

if __name__=="__main__": unittest.main()
