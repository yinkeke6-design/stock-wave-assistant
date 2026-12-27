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

## Current acceptance status — CONTRACT-v2 (2026-12-26)

The CONTRACT-v1 C2 result above is retained as historical evidence and is not being rewritten: the AkShare endpoint still does not prove continuous full-history coverage. Under the newer fixed-tier CONTRACT-v2 registry, this dataset is assigned **T2_CORPORATE_CONTEXT**, for which full-history completeness and strict first-publication PIT are not mandatory when limitations are explicit. Therefore the correct current result is **T2 PASS within the declared sampled/date-window scope**, not “full historical suspension ledger passed”.

- Unit tests: run 51971643383, **8 passed**.
- Live source smoke: run 51971643383, successful; three date tasks returned 6,071 rows, 3,290 duplicate rows suppressed, zero failed tasks, zero empty-unverified tasks; one previously completed task was skipped on resume (resumed=true, skipped_completed_count=1).
- Artifact: suspension-resumption-contract-smoke-51971643383, artifact ID 17921437058; uploaded ZIP SHA-256 de1422a52f39d961bba2d3d08ff1559cd95165aeb8c5d1fc354d948e3dc58157.
- Separate forced-kill/resume audit: run 51971647871, successful; artifact ID 17921143014; uploaded ZIP SHA-256 2bb6fe768ed572be1391f59870483f21158518a4f94f703b72070817cf9e53b7.
- source_public_at / known_at remain UNKNOWN; this dataset is not strict-PIT eligible. It is contextual market-state evidence only.
- This T2 pass does not satisfy any other domain, does not authorize full-market backfill, merge to main, or production deployment.

The earlier CONTRACT-v1 C2 blocker and the current CONTRACT-v2 T2 pass are different acceptance scopes, not contradictory results.


## Source-pagination finding correction (2026-12-27)

A review of the upstream AkShare implementation at commit `6772b8db175e81a6f9071624bb85eecf1ad7d4a4` found that the earlier statement “the endpoint has no page/cursor” was too broad. `akshare/stock/issue/stock_tfp_em.py` sets Eastmoney `pageSize=500`, reads `result.pages`, and loops through every `pageNumber` for each requested date. Therefore the provider response for a queried date is internally paginated by AkShare. The remaining C2 gap is not page traversal within one date; it is exhaustive historical date enumeration, proof of the endpoint's historical availability boundary, and coverage accounting for every date window. The smoke sample is being expanded to include 2010 and 2015, but remains a sample and does not pass full-history coverage by itself.


## 2026-12-27 correction: trading-calendar interface and empty-window semantics

- The initial range-enumeration live probe exposed an AkShare breaking rename: `tool_trade_date_hist_sina` was removed in AkShare 1.20.45 and replaced by `calendar_trade_date_hist_sina`. The collector now calls the current interface and fails explicitly if it is unavailable; the workflow asserts the current source name.
- A live probe against the current AkShare package completed the requested 2026-12-01 through 2026-12-10 trading-date enumeration. This proves the calendar adapter is callable and the date field is parseable for that bounded interval; it does not prove historical event-source completeness.
- Empty response handling is now three-way: a normally returned empty list/DataFrame is checkpointed as `empty_response_acquired` (request completed; zero-event meaning remains unverified); a `None` payload remains `empty_unverified` and is retried; thrown exceptions remain `failed` and are retried. Acquired-empty tasks are resumable and are not silently counted as event-free days.
- Unit tests for these states passed in Actions run 52065484901.
- The C2 limitation remains: enumerating every trading date is only the request schedule. It does not establish that Eastmoney/AkShare retains complete suspension-event records for every date since listing inception, nor that a successful empty payload proves no event existed. Full-history completeness therefore remains unverified and `full_history_coverage_verified=false`.
