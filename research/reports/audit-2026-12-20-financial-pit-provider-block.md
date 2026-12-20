# Financial PIT collection audit — 2026-12-20

Branch: research/rigorous-wave-v4
Audited branch HEAD before this note: 39115c45fc9bf385c2c5cc2c8382ced79d50400b

## Verified runs

- Run 50480117140, commit 5ac1156d: success. All 8 collector shards and merge completed. Artifact 17307290522 (98,052 bytes).
- Merge log reports 2007–2026, 8 shard jobs, 3,200 expected requests, 2,330 success, 870 successful-empty, 0 failed, 2,330 rows, 8 codes with rows. Status explicitly remains COLLECTED_PIT_FINANCIAL_DATA_NOT_YET_COVERAGE_VALIDATED.
- Run 50480136091, commit 4051f6bf: failure. 7/8 shards succeeded; shard 2 failed at BaoStock login with error 10001011: “黑名单用户，请与管理员联系”. Merge was skipped. Seven shard artifacts exist, but this run is not a complete merged dataset.
- Run 50480129068 was cancelled.

## Interpretation and blockers

1. The successful 50480117140 dataset covers only the 8 candidate issuers present in the linked input, not the full A-share market. It is a small candidate-universe PIT collection, not full-market historical coverage.
2. 870 empty responses are API-successful empty results, not evidence that no filing existed. Coverage by issuer × table × reporting period and publication-date availability remains unverified.
3. BaoStock imposed a blacklist on one runner in the later run. Re-running the same vendor job is not a reliable remedy until provider access is restored or an independent source is added.
4. SQLite checkpoints are uploaded with shard artifacts, but the workflow does not yet restore checkpoints across independent GitHub runners/runs.
5. Company-beneficiary evidence and reliable institutional/capital-flow data remain unconnected. No strict strategy backtest or profitability claim is supported.

## Next gates

- Add a provider health/preflight gate and stop all shards early when BaoStock login is denied.
- Implement cross-run checkpoint download/restore, keyed by linkage artifact digest, universe, years, shard count, and collector schema version.
- Add coverage audit by code/table/statDate/pubDate; distinguish missing, empty, and observed records.
- Evaluate a separately licensed/accessible PIT financial source before expanding beyond the 8 linked issuers.
- Only after data gates pass, connect PIT features to a backtest with costs, slippage, T+1, price limits, suspensions, delistings, and out-of-sample splits.

No source code changed in this audit. No main-branch or Cloudflare changes.
