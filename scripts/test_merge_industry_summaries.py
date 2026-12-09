import csv,gzip,json,tempfile,unittest
from pathlib import Path
from scripts.merge_industry_summaries import merge

class MergeIndustryTests(unittest.TestCase):
    def test_merges_shards_and_counts_unique_codes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for i,(day,code) in enumerate([("2024-01-31","600000"),("2024-02-29","000001")]):
                with gzip.open(root/f"industry-snapshots-{i}.csv.gz","wt",newline="",encoding="utf-8") as f:
                    w=csv.writer(f); w.writerow(["snapshot_date","updateDate","code","code_name","industry","industryClassification"])
                    w.writerow([day,day,code,"name","行业A","证监会行业分类"])
                summary={"schema_version":1,"shard_index":i,"shard_count":2,"start_date":"2024-01-01",
                    "snapshot_frequency":"monthly","snapshots":[{"date":day,"ok":True,"rows":1}],
                    "limitations":[],"calendar_trading_days":22,
                    "coverage":{"requested_months":1,"nonempty_months":1,"failed_months":0,
                        "unique_codes_seen":1,"rows_written":1,"classification_types_row_counts":{"证监会行业分类":1}}}
                (root/f"industry-summary-{i}.json").write_text(json.dumps(summary),encoding="utf-8")
            out=root/"merged.json"
            result=merge(root,out,2)
            self.assertEqual(result["coverage"]["requested_months"],2)
            self.assertEqual(result["coverage"]["unique_codes_seen"],2)
            self.assertEqual(result["coverage"]["rows_written"],2)

if __name__=="__main__": unittest.main()
