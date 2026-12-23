# Share capital / free-float history candidate collector

Dataset: `share_capital_free_float_history`.

Uses AkShare `stock_share_change_cninfo(symbol, start_date, end_date)` per
security code and preserves source rows, query range, capture time, task states,
and SHA-256.

```bash
python scripts/collect_share_capital_free_float_history.py --codes-file data/security_codes.txt --start-date 19900101 --end-date 20261223 --output-dir artifacts/share-capital
```

## Acceptance limits

Provider field semantics must be verified before mapping total shares,
circulating shares, and free float. Effective dates, announcement timestamps,
corporate actions, code reuse, and full historical coverage need independent
reconciliation. Empty results remain `empty_unverified`; strict PIT is false.
