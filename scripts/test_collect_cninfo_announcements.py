import importlib.util
from datetime import date
from pathlib import Path

spec = importlib.util.spec_from_file_location("cninfo", Path("scripts/collect_cninfo_announcements.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

def test_month_ranges_cross_year():
    got = list(m.month_ranges(date(2023, 12, 15), date(2024, 2, 3)))
    assert [(a.isoformat(), b.isoformat()) for a,b in got] == [
        ("2023-12-15", "2023-12-31"),
        ("2024-01-01", "2024-01-31"),
        ("2024-02-01", "2024-02-03")]

def test_month_ranges_single_month():
    assert list(m.month_ranges(date(2024, 2, 2), date(2024, 2, 9))) == [
        (date(2024,2,2), date(2024,2,9))]

def test_market_allowlist():
    assert set(m.MARKETS) == {"sz", "sh", "bj"}
