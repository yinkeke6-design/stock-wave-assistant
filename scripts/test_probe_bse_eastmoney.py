import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bse_probe", ROOT / "scripts/probe_bse_eastmoney.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class BseProbeTests(unittest.TestCase):
    def test_kline_without_optional_market_cap_is_preserved(self):
        row = "2026-01-02,10,11,12,9,1000,11000,2.0,1.0,0.1,3.0"
        result = MODULE.normalize_kline_row(row, "920000")
        self.assertEqual(len(result), len(MODULE.FIELDS))
        self.assertEqual(result[0:2], ["2026-01-02", "920000"])
        self.assertEqual(result[-1], "")

    def test_kline_with_market_cap_is_preserved(self):
        row = "2026-01-02,10,11,12,9,1000,11000,2.0,1.0,0.1,3.0,999999"
        result = MODULE.normalize_kline_row(row, "920000")
        self.assertEqual(result[-1], "999999")

    def test_stale_checkpoint_is_not_reused_for_new_end_date(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "920000.json"
            path.write_text('{"code":"920000","rows":["2026-12-09,10,10,10,10,1,10,0,0,0,0"]}', encoding="utf-8")
            self.assertIsNone(MODULE.load_checkpoint(path, "920000", "2026-12-23"))

    def test_checkpoint_with_sufficient_end_date_is_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "920000.json"
            path.write_text('{"code":"920000","requested_end_date":"2026-12-23","rows":["2026-12-22,10,10,10,10,1,10,0,0,0,0"]}', encoding="utf-8")
            self.assertEqual(len(MODULE.load_checkpoint(path, "920000", "2026-12-23")), 1)

    def test_unexpected_kline_schema_is_rejected(self):
        with self.assertRaises(ValueError):
            MODULE.normalize_kline_row("2026-01-02,10,11", "920000")


    def test_kline_request_retries_transient_connection_resets(self):
        original_urlopen = MODULE.urlopen
        original_sleep = MODULE.time.sleep
        calls = []
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self):
                return b'{"data":{"klines":["2026-01-02,10,11,12,9,1000,11000,2.0,1.0,0.1,3.0"]}}'
        def flaky_open(request, timeout=25):
            calls.append(request.full_url)
            if len(calls) < 7:
                raise MODULE.URLError("Remote end closed connection without response")
            return Response()
        MODULE.urlopen = flaky_open
        MODULE.time.sleep = lambda seconds: None
        try:
            rows = MODULE.fetch_kline("920000", "20261223")
            self.assertEqual(len(rows), 1)
            self.assertEqual(len(calls), 7)
        finally:
            MODULE.urlopen = original_urlopen
            MODULE.time.sleep = original_sleep

    def test_duplicate_pages_do_not_claim_complete_universe(self):
        with tempfile.TemporaryDirectory() as temp:
            original = MODULE.get_json
            def fake_get_json(urls, params, attempts=8):
                rows = [{"f12": f"920{i:03d}", "f14": "sample", "f26": "20210101"} for i in range(100)]
                return {"data": {"total": 200, "diff": rows}}
            MODULE.get_json = fake_get_json
            try:
                _, report = MODULE.fetch_universe(Path(temp))
                self.assertEqual(report["raw_rows_fetched"], 200)
                self.assertEqual(report["raw_unique_rows"], 100)
                self.assertFalse(report["list_complete"])
            finally:
                MODULE.get_json = original

    def test_failed_universe_page_is_resumable(self):
        with tempfile.TemporaryDirectory() as temp:
            original = MODULE.get_json
            calls = []
            def fake_get_json(urls, params, attempts=8):
                page = int(params["pn"])
                calls.append(page)
                if page == 2 and calls.count(2) == 1:
                    raise RuntimeError("temporary 502")
                rows = [{"f12": f"92{page}{i:03d}", "f14": "sample", "f26": "20210101"} for i in range(100)]
                return {"data": {"total": 200, "diff": rows}}
            MODULE.get_json = fake_get_json
            try:
                first, report1 = MODULE.fetch_universe(Path(temp))
                self.assertFalse(report1["list_complete"])
                self.assertEqual(report1["missing_pages"], [2])
                second, report2 = MODULE.fetch_universe(Path(temp))
                self.assertTrue(report2["list_complete"])
                self.assertEqual(report2["missing_pages"], [])
                self.assertEqual(len(second), 200)
                self.assertEqual(calls, [1, 2, 2])
            finally:
                MODULE.get_json = original

if __name__ == "__main__":
    unittest.main()
