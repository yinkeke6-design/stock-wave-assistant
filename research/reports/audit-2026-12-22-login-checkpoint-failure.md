# v4 execution audit — 2026-12-22

## Scope
Only `research/rigorous-wave-v4` was inspected. No source code, main branch, or Cloudflare deployment was changed in this audit.

## Branch and run state
- v4 HEAD: `f4751c1d7064ade4171578b3ccdb8854ce7f4764` (2026-12-21).
- Latest v4 Actions runs remain from 2026-12-19; no newer v4 run is present in the latest 10 runs.
- Main HEAD observed separately: `f5caba6de8e3fb8bb12c5c842a5c4c17a7e39b8c`; untouched.

## Verified financial PIT experiments
- Run `50480117140`, SHA `5ac1156d9ba00297c645c2d9aace3c2188e6a9a1`: all 8 collect jobs and merge succeeded. Merged artifact `17307290522`, 98,052 bytes. Prior merged summary: 3,200 expected requests, 2,330 success, 870 empty, 0 failed, 2,330 rows, 8 issuers with rows, 2007–2026. This is an 8-issuer candidate sample, not a market-wide universe.
- Run `50480136091`, SHA `4051f6bf294de923f46dde4ad89459b95218c1a6`: shard 2 failed, other 7 collect jobs succeeded, merge skipped. Job `155761896819` log confirms BaoStock login error `10001011 黑名单用户`. Seven shard artifacts exist; no merged full-run artifact.
- Earlier run `50287211790` failed at merge due summary-schema mismatch; later addressed by `5ac1156d`.

## Additional source-level defects confirmed
1. In `collect_baostock_financial_pit.py`, `db=init_checkpoint(cp); ...; login()` occurs before the surrounding `try/finally`. A login failure therefore exits before exporting a summary or uploading the SQLite checkpoint. This is directly relevant to the blacklist failure observed in shard 2.
2. SQLite checkpoints are uploaded only after a shard reaches its upload step. The workflow does not download checkpoints from prior runs, so there is no cross-run resume.
3. The workflow matrix starts eight independent BaoStock logins; there is no provider preflight job to detect a blacklist before launching all shards.
4. Workflow dispatch pins linkage run `49253368874`; the workflow has no manifest/digest assertion tying the linkage artifact to a versioned issuer universe.
5. `load_codes` obtains only `linked_code` values from event-linkage edges. This cannot be treated as the full A-share security master.
6. Current tests cover code deduplication, local checkpoint state persistence, atomic export, merger schema and duplicate PIT keys; they do not test login failure checkpoint retention, cross-run restore, coverage by issuer/table/statDate, or provider preflight.

## Next engineering gate
Before another expensive BaoStock matrix run:
- Move provider login/preflight to a single job and stop matrix fan-out if code 10001011 is returned.
- Ensure collector catches login failures after opening the checkpoint and always emits a compact failure summary/checkpoint artifact.
- Add a manifest key containing linkage artifact digest, issuer-universe digest, year range, shard count, table schema and collector version; reject checkpoint restore on mismatch.
- Add mocked tests for blacklist login failure, retry classification, checkpoint artifact restore, and coverage grouping.
- Do not claim full-market PIT until the input is a versioned full-market security master and issuer × table × reporting-period coverage is measured.

## Research status
No new historical coverage acceptance, beneficiary evidence, audited institutional capital-flow source, or strategy backtest was produced in this run. No profitability claim is supported. Strict backtest remains blocked pending validated PIT and security-master coverage.
