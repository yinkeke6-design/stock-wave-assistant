# historical_suspension_resumption — CONTRACT-v1 FAILURE / LIMITATION

Date: 2026-12-24  
Implementation PR: #152  
Current status: **partial — C1/C3/C4/C5/C6/C7 evidenced; C2 remains blocked**

## C2 — BLOCKED: source capability / full-history coverage

- Source adapter: AkShare `stock_tfp_em(date=YYYYMMDD)`.
- The endpoint exposes a date argument but no page/cursor.
- The verified run sampled four discrete dates in 2018, 2020, 2023 and 2026. It is not a continuous historical scan and does not prove 1990–present coverage.
- Coverage model remains `full_dump_per_symbol_or_window`; this describes each requested date-window response only.
- C2 remains **NO** until a source/coverage design demonstrates complete historical coverage with recoverable pagination or equivalent complete window enumeration.
- Blocker type: `source_capability` / `continuous_full_history_coverage_missing`.

## C7 — PASSED: unit, live source, forced-kill resume

- Unit test run `51393426799`: **6 passed**.
- Live run `51393465005`: collector process was forcibly killed after the first date task checkpoint was persisted; a new process resumed with `--resume` and completed the remaining windows.
- Manifest evidence: `resumed=true`, `skipped_completed_count=1`, sampled years `[2018, 2020, 2023, 2026]`.
- Artifact: `suspension-resumption-contract-smoke-51393465005`, artifact ID `17689055365`.
- Counts: 4 successful date tasks cumulatively; 6,086 raw rows and 6,086 normalized rows; 0 empty-unverified dates; 0 failed dates. Resume process fetched 3 dates / 6,070 rows and skipped the previously completed date.
- Raw SHA-256: `432f83edea78889a0faee67d8f83a5a463c20cff087cdb46bb4a6551bc4b1623`.
- Normalized SHA-256: `47d8b2acba9768f88550665e2bea17b4b2176dc53e755097a454a3b240b4b0a4`.
- Checkpoint SHA-256: `a218011cb3f6888757582772369a4460eaf01c0c3cb911079d0ece141379d8e6`.
- Artifact ZIP SHA-256: `b76bbe55af4d2199ec72602401abebf1c0a318a76a3288e062fe29c7534d1e05`.

## PIT and interpretation limits

- `report_period` is null; `source_public_at` and `known_at` remain `UNKNOWN`; `captured_at` is separately recorded.
- Provider query date is not assumed to equal the actual suspension/resumption event date.
- Candidate event rows still require exchange-source reconciliation and normalized interval construction.
- Empty responses remain `empty_unverified`, not verified zero-event days.

No CONTRACT-v1 pass is claimed. No formal full-market historical backfill, no merge to main, and no production deployment.