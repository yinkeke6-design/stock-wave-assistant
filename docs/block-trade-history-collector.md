# Block trade history collector

Dataset: `block_trade_history`.

The collector queries AkShare's `stock_dzjy_mrmx(date=YYYYMMDD)` once per
caller-supplied trading date, writes raw provider rows to JSONL, records per-date
success/empty/failure status, retries transient failures, and hashes the output.

## Run

Prepare an exchange-verified CSV with a `date` header, then run:

```bash
python scripts/collect_block_trade_history.py --calendar data/trading_dates.csv --output-dir artifacts/block-trade
```

## Acceptance limits

- `empty_unverified` is not evidence that the exchange had no block trades.
- The provider's historical coverage must be measured and reconciled against
  exchange disclosures before claiming completeness.
- Capture time is not original publication time. `first_public_at` and
  `known_at` remain null; this output is not strict point-in-time ready.
- This collector is a source adapter, not proof that the full historical dataset
  has been acquired.
