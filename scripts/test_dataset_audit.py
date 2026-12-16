#!/usr/bin/env python3
"""Regression tests for dataset audit numeric and key-order diagnostics."""
from __future__ import annotations

import csv
import gzip
import tempfile
import unittest
from pathlib import Path

from mainwave.dataset_audit import audit_csv_gz, REQUIRED_DAILY, REQUIRED_ADJUST


class DatasetAuditDiagnosticsTests(unittest.TestCase):
    def _write_gzip_csv(self, rows, header):
        tmp = tempfile.TemporaryDirectory()
        path = Path(tmp.name) / "fixture.csv.gz"
        with gzip.open(path, "wt", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=header)
            writer.writeheader()
            writer.writerows(rows)
        self.addCleanup(tmp.cleanup)
        return path

    def test_daily_audit_separates_missing_from_malformed_numbers_and_samples_key_order(self):
        header = sorted(REQUIRED_DAILY)
        base = {
            "open": "10", "high": "11", "low": "9", "close": "10",
            "preclose": "10", "volume": "100", "amount": "1000",
            "adjustflag": "3", "turn": "1", "tradestatus": "1", "pctChg": "0", "isST": "0",
        }
        rows = [
            {**base, "date": "2024-01-02", "code": "sh.600000"},
            {**base, "date": "2024-01-01", "code": "sh.600000", "volume": ""},
            {**base, "date": "2024-01-01", "code": "sh.600001", "amount": "bad", "high": "8"},
            {**base, "date": "2024-01-01", "code": "sh.600001"},
            {**base, "date": "2024-01-02", "code": "sh.600000"},  # non-adjacent duplicate
        ]
        got = audit_csv_gz(self._write_gzip_csv(rows, header), REQUIRED_DAILY, "daily")
        self.assertEqual(got["numeric_missing_by_column"]["volume"], 1)
        self.assertEqual(got["numeric_invalid_by_column"]["amount"], 1)
        self.assertEqual(got["numeric_parse_errors"], 1)
        self.assertEqual(got["out_of_order_keys"], 1)
        self.assertEqual(got["duplicate_adjacent_key"], 1)
        self.assertEqual(len(got["out_of_order_samples"]), 1)
        self.assertEqual(len(got["duplicate_adjacent_samples"]), 1)
        self.assertEqual(got["code_group_reentries"], 1)
        self.assertEqual(len(got["code_group_reentry_samples"]), 1)
        self.assertEqual(got["full_duplicate_key_count"], 2)
        self.assertEqual(got["nonadjacent_duplicate_key_count"], 1)
        self.assertEqual(len(got["duplicate_key_samples"]), 2)
        self.assertEqual(got["duplicate_detection_method"], "numpy_sorted_uint64_code_date_keys")
        self.assertEqual(got["key_encoding_skipped_rows"], 0)
        self.assertEqual(got["ohlc_order_errors"], 1)
        self.assertEqual(len(got["ohlc_order_samples"]), 1)
        self.assertFalse(got["key_order_monotonic"])
        self.assertTrue(got["duplicate_detection_complete"])

    def test_adjust_factor_blank_is_missing_not_malformed(self):
        header = sorted(REQUIRED_ADJUST)
        rows = [
            {"code": "sh.600000", "dividOperateDate": "2024-01-01", "backAdjustFactor": ""},
            {"code": "sh.600000", "dividOperateDate": "2024-02-01", "backAdjustFactor": "not-a-number"},
        ]
        got = audit_csv_gz(self._write_gzip_csv(rows, header), REQUIRED_ADJUST, "adjust")
        self.assertEqual(got["numeric_missing_by_column"]["backAdjustFactor"], 1)
        self.assertEqual(got["numeric_invalid_by_column"]["backAdjustFactor"], 1)
        self.assertEqual(got["numeric_parse_errors"], 1)
        self.assertEqual(got["full_duplicate_key_count"], 0)
        self.assertTrue(got["duplicate_detection_complete"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
