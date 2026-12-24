# Daily market breadth and sentiment proxy collector

The collector queries AkShare/Eastmoney limit-up, limit-down, broken-board and previous-limit-up pools plus the SSE daily turnover feed. These feeds are **sentiment proxies only**; they do not establish all-A-share advancing/declining breadth or total A-share turnover.

## Persistence and recovery

- Writes separate `raw.jsonl` and `normalized.jsonl` layers.
- Writes `checkpoint.json` after each successful non-empty date/feed task. A later run skips checkpointed successes and retries failed or empty tasks.
- Writes a manifest containing requested dates, per-task statuses, counts, SHA-256 hashes, row counts, coverage and PIT flags.
- Empty responses remain `empty_unverified`; they are not interpreted as zero events.
- `first_public_at` and `known_at` remain null because this collector has no defensible source evidence for those timestamps.
- `coverage_complete=false` and `strict_pit_ready=false` are hard-coded until a complete all-A source, PIT evidence, and forced-interruption recovery test are supplied.

## Known source limits

- Eastmoney limit-pool feeds are recent-only.
- SSE turnover is Shanghai-only, not total A-share turnover.
- Complete market breadth requires complete all-A daily bars plus listing, suspension, board and historical price-limit controls.

## Command

```bash
python scripts/collect_market_daily_breadth_sentiment_history.py --dates-file dates.txt --output-dir artifacts/market-breadth --retries 3
```
