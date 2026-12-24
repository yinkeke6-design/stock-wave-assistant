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


## Historical all-market breadth source audit (2026-12-24)

A previously retained real BaoStock full-history artifact is available from Actions run `48123450347` (artifact `baostock-full-dataset`, 594,124,777 bytes, ZIP SHA-256 `617862abfdaf26107e091d17c4c1175ac19b80101d59aa3ce4a16723cf6496d2`). Its checked-in audit summary reports 5,568 securities, 18,767,274 daily rows, 8,781 exchange-calendar sessions and 8,721 derived market-breadth days over 1990-12-19 through 2026-12-09.

This is a real historical daily-bars base and is materially better than the five sentiment feeds. It is **not yet C2-complete**: the audit explicitly records `bse_included=false`; the BaoStock merge manifest says historical delisted BSE coverage is not validated; and the source collector itself warns that security-master completeness, especially delisted stocks, needs independent audit. Existing breadth derivation excludes ST rows and only includes securities with 60 observations and required lagged closes, so its daily denominator is not a verified full listed universe. It cannot be relabeled full A-share breadth.

C2 remaining work: reconcile the 5,568 BaoStock codes against the official historical security identity master (including IPO/outDate intervals and delisted securities), add historical BSE and delisted BSE bars from a separately verified source, reconcile every requested trading session against the exchange calendar and suspension status, and publish per-date expected/observed/missing security counts plus source pagination/window evidence. Until those checks pass, `coverage_complete=false`.

## PIT timestamp semantics

For each raw/normalized record, `known_at` is the first time this collector observed and persisted that source record (UTC retrieval time); it is never represented as the source publication time. `source_public_at` is populated only from an explicit timezone-aware source field such as an official publish-time field. No trade-date, report-date, or captured-at fallback is permitted. The Eastmoney limit-pool and SSE daily-overview rows used by this collector do not provide a verified official publication timestamp, so those live rows retain `source_public_at=null` and strict PIT remains false. A fixture test with a timezone-aware publication field validates binding logic; it is not evidence that the current live sources supply such a field.


## C2 evidence acquisition upgrade (2026-12-24)

The bounded probe now saves the full BaoStock `query_stock_basic(code='', code_name='')` response as `source-audit/security-master-all-instruments.jsonl` and a separate `type=1` equity-only universe as `source-audit/equity-universe.jsonl`. The live snapshot contains 9,086 total instrument rows but only 5,569 equity rows (5,224 status=1 and 345 status=0); indices, funds and bonds must not be counted as stocks. The probe chooses active SH/SZ samples plus one SH and one SZ delisted equity whose listing intervals span the 2010, 2018 and 2024 sample windows. It saves daily rows and a source-audit manifest with SHA-256 hashes, unique/duplicate counts and per-window row statuses. The first probe revision incorrectly escaped JSONL line delimiters and sampled two index codes as if they were delisted stocks; that artifact is superseded and is not valid line-oriented evidence. The corrected probe writes actual newline-delimited JSON, filters `type=1`, and has a regression test for delisted equity selection.

This is an evidence improvement, **not C2 PASS**. The corrected snapshot is BaoStock-only and cannot establish the complete historical SH/SZ/BSE issuer universe; it does not contain BSE securities or verified historical delisted-BSE coverage. It also does not yet reconcile every exchange-calendar session against expected/observed/suspended/missing securities. The workflow must retain the resulting source-audit artifact and its hashes; missing BSE and per-session reconciliation remain open C2 blockers.

PIT boundary remains explicit: BaoStock daily history exposes `date` (trade date), not a source-publication timestamp. `source_public_at=UNKNOWN`, `known_at` is first-observed retrieval time, and `strict_pit_ready=false`. Do not convert this bounded source probe into a strict-PIT claim.
