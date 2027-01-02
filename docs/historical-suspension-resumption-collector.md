# Historical suspension/resumption event collector

Dataset: `historical_suspension_resumption`.

Uses AkShare `stock_tfp_em(date=YYYYMMDD)` to collect event candidates for each
requested date, preserving raw provider rows, retry status, capture timestamp,
and SHA-256. Supply one query date per line:

```bash
python scripts/collect_historical_suspension_resumption.py --dates-file data/query_dates.txt --output-dir artifacts/suspension-resumption
```

## Acceptance limits

This adapter does not establish full historical coverage. The provider query
date is not assumed to be the event date. Normalize event intervals and
reconcile suspension date, reason, resumption date, and publication time against
exchange notices. Empty responses are `empty_unverified`. Strict PIT is false.


## CONTRACT-v1 coverage model and recovery

`stock_tfp_em` exposes a date argument but no page number or cursor. The collector
therefore uses `coverage_model=full_dump_per_symbol_or_window`: one complete
provider response per explicitly queried date window, checkpointed independently.
This does **not** mean full historical coverage. The Actions smoke workflow samples
one recent date and dates in 2023, 2020, 2018, 2015, and 2010; the exact sample list, per-window
states, row counts, and SHA-256 hashes are retained in the manifest. A sampled
window returning no rows is `empty_unverified`, never a verified zero-event day.

For recovery, the workflow first runs one bounded date task and persists its
checkpoint, then starts a second process with `--resume`. The second manifest
must show `resumed=true` and `skipped_completed_count>=1`; normalized rows are
deduplicated by (query_date, source_record_sha256). This is a process-restart
checkpoint test, not a claim that the provider supports pagination.


## 2026-12-27 full-span calendar-index probe (bounded)

The live workflow now asks the provider trading calendar for the full A-share
market-era interval (1990-12-19 through 2026-12-27), asserts that the returned
calendar contains a substantial multi-decade date index with unique ascending
dates, and deliberately caps event collection at one task. This validates the
calendar index and range-expansion path without launching a historical event
backfill. The probe must keep `requested_range_coverage_verified=false` and
`full_history_coverage_verified=false`; a complete calendar index is not proof
that the event endpoint has complete records for every date.
