# historical_suspension_resumption — CONTRACT-v1 FAILURE / LIMITATION

Date: 2026-12-24  
Implementation PR: #152  
Current status: **partial — not CONTRACT-v1 passed**  
Last completed Actions evidence: run `51390609759`

## C2 — BLOCKED: source capability / coverage evidence

- The selected AkShare adapter is `stock_tfp_em(date=YYYYMMDD)`.
- The adapter signature exposes a date argument; it does not expose page number or cursor parameters. No page-2 continuation can be implemented against this endpoint.
- The collector now documents `coverage_model=full_dump_per_symbol_or_window`, checkpoints each requested date window, and carries a proposed bounded sample list spanning 2018, 2020, 2023, and 2026 in the live workflow.
- This is only a per-window dump model. It is **not** evidence of continuous historical coverage.
- No real multi-year/multi-security sample artifact has been produced. Therefore C2 remains **NO**.
- Blocker type: `source_capability` plus `live_sample_evidence_missing`.

## C7 — BLOCKED: real-source execution evidence

- Run `51390609759` completed its `test` job successfully: **5 passed**.
- Its `live_smoke` job was **skipped** because the workflow version used for that run only enabled live smoke for `workflow_dispatch`; the run was a pull-request event.
- That run produced no artifact. It proves neither a real provider response nor raw-file persistence.
- The collector now supports `--max-tasks 1` followed by a second `--resume` invocation. The second manifest is designed to record `resumed=true` and `skipped_completed_count`. A regression test covers this checkpoint/restart behavior, but the newly added test has not yet been run in Actions.
- A PR/push live workflow has been committed, but no corresponding Actions run is visible for the current head SHA. Consequently there is no verified live raw file, no real-source row count, no artifact SHA, and no real-run resume evidence.
- Blocker type: `live_execution_evidence_missing` / `actions_run_not_created_or_not_visible`.

## Existing positive implementation evidence (not a contract pass)

- C1: runnable AkShare adapter exists.
- C3: successful candidate rows, `empty_unverified`, and `failed` are distinct; empty/failed tasks are retryable.
- C4: separate raw and normalized JSONL layers are written.
- C5: manifest records request windows, task counts, row counts, retry policy, and SHA-256 for raw, normalized, and checkpoint files.
- C6: `report_period` is null; `source_public_at` and `known_at` remain `UNKNOWN`; `captured_at` is separately recorded.

## Required evidence before changing status

1. An Actions run on the current PR head that executes the real AkShare smoke workflow.
2. Uploaded artifact containing raw JSONL, normalized JSONL, checkpoint, and manifest.
3. Manifest showing at least one real source row, a resumed second invocation, and at least one skipped completed window; record exact row/empty/failure counts and SHA-256.
4. If the endpoint cannot support continuous full-history pagination, C2 must remain NO unless an alternate source/coverage design supplies verifiable full-history coverage.

No formal full-market historical backfill is authorized. No merge to main is authorized.
