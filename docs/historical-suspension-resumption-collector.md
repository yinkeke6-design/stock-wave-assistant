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
