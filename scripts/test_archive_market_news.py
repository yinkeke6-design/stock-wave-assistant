import datetime as dt,gzip,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scripts.archive_market_news import capture

class ArchiveTests(unittest.TestCase):
    @patch("scripts.archive_market_news.fetch_json")
    def test_capture_archives_multiple_market_factors_and_partial_failures(self,mock):
        mock.side_effect=[
            {"ok":True,"items":[{"title":"news"}],"updatedAt":"2026-12-10T10:00:00Z"},
            RuntimeError("policy unavailable"),
            {"ok":True,"items":[{"code":"600000"},{"code":"000001"}],"downItems":[{"code":"600002"}],"date":"2026-12-10"},\n            {"ok":True,"advancers":[{"code":"600010"},{"code":"000010"}],"decliners":[{"code":"600020"},{"code":"000020"}]},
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
            self.assertEqual(result["sources"]["limitup"]["count"],3)\n            self.assertEqual(result["sources"]["movers"]["count"],4)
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
            self.assertEqual(latest["sources"]["limitup"]["count"],3)\n            self.assertEqual(latest["sources"]["movers"]["count"],4)

if __name__=="__main__": unittest.main()
