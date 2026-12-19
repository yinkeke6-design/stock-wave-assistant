import unittest

from scripts.mainwave.stock_balanced_audit import build_stock_balanced_audit


def snapshot(date, event_date, ret20, vol):
    return {
        "status": "AVAILABLE",
        "snapshot_date": date,
        "features": {
            "technical_path_evidence": {
                "volatility": {"recent_to_prior_volatility_ratio": vol},
            }
        },
        "forward_close_returns_pct": {"20": ret20, "40": None, "60": None},
    }


class StockBalancedAuditTests(unittest.TestCase):
    def test_each_stock_has_equal_weight_after_within_stock_median(self):
        report = {
            "schema_version": "pilot-v1",
            "universe_design": {"sampled_stock_count": 2, "securities_master_count": 5568},
            "stock_reports": [
                {
                    "code": "sh.600001",
                    "events": [
                        {"retrospective_episode_label": {"signal_start_date": "2024-02-01"},
                         "pre_event_snapshots": {"20": snapshot("2024-01-01", "2024-02-01", 100.0, 0.5)}},
                        {"retrospective_episode_label": {"signal_start_date": "2024-03-01"},
                         "pre_event_snapshots": {"20": snapshot("2024-02-01", "2024-03-01", 100.0, 0.5)}},
                        {"retrospective_episode_label": {"signal_start_date": "2024-04-01"},
                         "pre_event_snapshots": {"20": snapshot("2024-03-01", "2024-04-01", 100.0, 0.5)}},
                    ],
                },
                {
                    "code": "sz.000001",
                    "events": [
                        {"retrospective_episode_label": {"signal_start_date": "2024-02-01"},
                         "pre_event_snapshots": {"20": snapshot("2024-01-01", "2024-02-01", -10.0, 1.5)}},
                    ],
                },
            ],
        }
        result = build_stock_balanced_audit(report)
        row = result["stock_balanced_results"]["20"]
        summary = row["forward_returns_stock_balanced"]["20"]
        self.assertEqual(row["event_snapshots"], 4)
        self.assertEqual(summary["stocks_available"], 2)
        self.assertEqual(summary["stock_median_median"], 45.0)
        self.assertEqual(summary["stock_positive_rate_pct"], 50.0)
        self.assertEqual(summary["stock_medians"]["sh.600001"], 100.0)
        self.assertEqual(summary["stock_medians"]["sz.000001"], -10.0)

    def test_future_or_same_day_snapshot_is_excluded(self):
        report = {
            "stock_reports": [{
                "code": "sh.600001",
                "events": [{
                    "retrospective_episode_label": {"signal_start_date": "2024-02-01"},
                    "pre_event_snapshots": {
                        "20": snapshot("2024-02-01", "2024-02-01", 10.0, 0.8)
                    },
                }],
            }]
        }
        result = build_stock_balanced_audit(report)
        self.assertEqual(result["stock_balanced_results"]["20"]["event_snapshots"], 0)


if __name__ == "__main__":
    unittest.main()
