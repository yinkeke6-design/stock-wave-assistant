# Insider and management share-trade history collector

Dataset: `insider_management_share_trade_history`.

Per security, queries two documented AkShare/THS interfaces:
- `stock_management_change_ths(symbol)`: management/personnel share changes.
- `stock_shareholder_change_ths(symbol)`: shareholder share changes.

```bash
python scripts/collect_insider_management_share_trade_history.py --codes-file data/security_codes.txt --output-dir artifacts/insider-trades
```

Raw source rows are stored separately by feed type with code, function name,
capture time, per-task state, and SHA-256. The interfaces' available history
must be measured by security. Link each event to its original announcement and
publication timestamp before strict PIT use. Empty results remain
`empty_unverified`.
