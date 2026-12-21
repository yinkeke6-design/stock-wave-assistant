# Research v4 isolation and PIT audit — 2026-12-21

## Scope and safety
- Work branch: `research/rigorous-wave-v4`
- Audited branch HEAD: `362fbcc21f9d760dc4b8a71ba74916c2d293f7e6`
- Main HEAD observed separately: `d754a70c1e02639387eb9370dfa4f17450692c8b`
- No main-branch or Cloudflare changes made.
- Main has advanced independently (including a merge titled "将全A股历史行情合并数据直接持久化到 Hugging Face"). This main-branch work is not treated as v4 data or code and was not copied/merged.

## Latest v4 workflow evidence
- Latest v4 workflow run remains `50480136091`, commit `4051f6bf29...`, completed failure.
  - 7/8 collection shard jobs succeeded.
  - shard 2 failed in the collection step at BaoStock login with error 10001011 (blacklisted user); merge job skipped.
  - 7 shard artifacts exist; no merged full-run artifact.
- Prior run `50480117140`, commit `5ac1156d9b...`, completed success.
  - all 8 shard jobs and merge succeeded.
  - merged artifact `17307290522`, 98,052 bytes.
  - 3,200 expected requests; 2,330 success; 870 successful-empty; 0 failed; 2,330 rows; 8 issuers with rows; 2007–2026.
  - This is only the 8 issuers in that linkage input, not full-market coverage. Empty means API returned no valid row, not proof no filing existed.
- Earlier run `50287211790` failed during merge because collector/merger summary schemas differed; later fixed in `5ac1156d`.

## Code review findings on current v4 collector/workflow
Files reviewed:
- `scripts/collect_baostock_financial_pit.py`
- `scripts/merge_baostock_financial_pit.py`
- `.github/workflows/main-wave-financial-pit.yml`
- `scripts/test_collect_baostock_financial_pit.py`

Confirmed:
1. Collector has a local SQLite WAL checkpoint and skips requests already marked success/empty. Failed requests are retried on a later invocation.
2. Each shard uploads its SQLite file, but the workflow never downloads a previous run's shard checkpoint. Therefore checkpoint durability exists within a runner/workspace, not across fresh GitHub runners/runs.
3. BaoStock login is performed independently in every shard. There is no single provider preflight job that can fail fast before the matrix starts.
4. Workflow's linkage run ID is pinned to `49253368874`; it is an old but previously successful linkage artifact. Workflow does not verify that the artifact universe/schema digest matches the intended current source registry.
5. Merger checks shard count, shard indices, year range, request-state totals and duplicate keys, but not issuer × table × reporting period coverage or publication-date distribution.
6. Collector's `load_codes` only reads linked issuers from event linkage. It is not a complete A-share issuer universe.

## Next acceptance gates
1. Add provider preflight before matrix; classify BaoStock blacklist separately from transient network failures and abort the matrix when preflight is blocked.
2. Implement cross-run checkpoint restore with a strict manifest key: linkage artifact digest, issuer-universe digest, years, shard count, table schema, collector version. Do not restore mismatched checkpoints.
3. Add a compact coverage report grouped by issuer × table × statDate, with pubDate min/max and explicit missing/empty/observed states.
4. Expand the issuer universe only from an explicitly versioned full-market security master; do not infer full-market coverage from policy-linked candidates.
5. Add company-beneficiary evidence (products, contracts/orders, customers, revenue contribution) and independently sourced, auditable capital-flow data before model integration.
6. Only then build strict PIT backtests with costs, slippage, T+1, price limits, suspensions, delistings, capacity and untouched out-of-sample periods.

## Research conclusion
No new strategy backtest was run. No profitability claim is supported. The successful 8-issuer collection is a technical data-pipeline success only; the subsequent 7/8 run demonstrates a provider-access blocker.