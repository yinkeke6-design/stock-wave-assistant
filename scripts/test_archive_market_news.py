import datetime as dt,gzip,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts.archive_market_news import capture,fetch_json,payload_count,announcement_sample_codes,summarize_source

class ArchiveTests(unittest.TestCase):
    def test_announcement_sample_balances_movers_and_falls_back_to_limit_pools(self):
        limitup={"items":[{"code":f"600{i:03d}"} for i in range(30)],
                 "downItems":[{"code":f"000{i:03d}"} for i in range(30)]}
        movers={"advancers":[{"code":f"601{i:03d}"} for i in range(25)],
                "decliners":[{"code":f"002{i:03d}"} for i in range(25)]}
        selected=announcement_sample_codes(limitup,movers)
        self.assertEqual(len(selected),50)
        self.assertEqual(selected[:20],[f"601{i:03d}" for i in range(20)])
        self.assertEqual(selected[20:40],[f"002{i:03d}" for i in range(20)])
        fallback=announcement_sample_codes(limitup,{})
        self.assertEqual(len(fallback),50)
        self.assertEqual(fallback[:25],[f"600{i:03d}" for i in range(25)])
        self.assertEqual(fallback[25:],[f"000{i:03d}" for i in range(25)])

    def test_latest_summary_exposes_event_sentiment_and_cause_counts(self):
        summary=summarize_source("announcements",{"ok":True,"count":3,"payload":{"items":[
            {"sentiment":"positive","eventCategory":"业绩财务"},
            {"sentiment":"negative","eventCategory":"监管诉讼"},
            {"sentiment":"unclear","eventCategory":"并购股权"}
        ]}})
        self.assertEqual(summary["sentiment_counts"]["positive"],1)
        self.assertEqual(summary["sentiment_counts"]["negative"],1)
        self.assertEqual(summary["event_category_counts"]["业绩财务"],1)
        movers=summarize_source("movers",{"ok":True,"count":5,"payload":{
            "advancers":[{"code":"600001"},{"code":"600002"}],
            "decliners":[{"code":"000001"},{"code":"000002"},{"code":"000003"}]
        }})
        self.assertEqual(movers["advancers_count"],2)
        self.assertEqual(movers["decliners_count"],3)

    def test_fetch_json_accepts_market_mover_arrays(self):
        class FakeResponse:
            status=200
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self):
                return b'{"ok":true,"advancers":[{"code":"600001"}],"decliners":[{"code":"000001"}]}'
        with patch("scripts.archive_market_news.urllib.request.urlopen",return_value=FakeResponse()):
            payload=fetch_json("https://example.test/api/market-movers")
        self.assertEqual(payload_count(payload),2)

    @patch("scripts.archive_market_news.fetch_json")
    def test_capture_archives_multiple_market_factors_and_partial_failures(self,mock):
        mock.side_effect=[
            {"ok":True,"items":[{"title":"news"}],"updatedAt":"2026-12-10T10:00:00Z"},
            RuntimeError("policy unavailable"),
            {"ok":True,"items":[{"code":"600000"},{"code":"000001"}],"downItems":[{"code":"600002"}],"date":"2026-12-10"},
            {"ok":True,"advancers":[{"code":"600010"},{"code":"000010"}],"decliners":[{"code":"600020"},{"code":"000020"}]},
            {"ok":True,"items":[{"name":"industry board"}]},
            {"ok":True,"items":[{"name":"concept board"}]},
            {"ok":True,"boards":[{"name":"sector flow"}],"stocks":[{"code":"600000"}]},
            {"ok":True,"items":[{"code":"600000"}],"date":"2026-12-10"},
            {"ok":True,"items":[{"code":"600000"}],"month":"2026-12"},
            {"ok":True,"items":[{"code":"600000"}],"updatedAt":"2026-12-10T10:00:00Z"},
            {"ok":True,"themes":[{"name":"theme"}]},
            {"ok":True,"items":[{"title":"announcement"}],"date":"2026-12-10"}]
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/"snapshot.json.gz"
            now=dt.datetime(2026,12,10,10,30,tzinfo=dt.timezone.utc)
            result=capture("https://example.test",out,now)
            self.assertEqual(result["snapshot_id"],"2026-12-10T10-30Z")
            self.assertTrue(result["sources"]["news"]["ok"])
            self.assertFalse(result["sources"]["policy"]["ok"])
            self.assertEqual(result["sources"]["limitup"]["count"],3)
            self.assertEqual(result["sources"]["movers"]["count"],4)
            self.assertEqual(result["sources"]["boards_industry"]["count"],1)
            self.assertEqual(result["sources"]["flow"]["count"],2)
            self.assertEqual(result["sources"]["themes"]["count"],1)
            self.assertEqual(result["sources"]["announcements"]["count"],1)
            self.assertEqual(mock.call_args_list[-1].args[0],"https://example.test/api/announcements?codes=600010,000010,600020,000020,600000,000001,600002")
            with gzip.open(out,"rt",encoding="utf-8") as f:
                loaded=json.load(f)
            self.assertEqual(loaded["snapshot_id"],result["snapshot_id"])
            latest=json.loads((Path(td)/"latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest["snapshot_id"],result["snapshot_id"])
            self.assertEqual(latest["sources"]["limitup"]["count"],3)
            self.assertEqual(latest["sources"]["movers"]["count"],4)

if __name__=="__main__": unittest.main()
