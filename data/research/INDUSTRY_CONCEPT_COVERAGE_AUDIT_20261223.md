# Historical industry and concept coverage: evidence audit

Audit date: 2026-12-23

## Existing committed monthly industry dataset

The repository's `data/industry-history-summary.json` reports:

- Requested monthly snapshots: 241
- Non-empty monthly snapshots: 241
- Failed months: 0
- Snapshot range: 2006-12-29 through 2026-12-10
- Rows written: 820,309
- Unique security codes seen: 5,567
- Four gzip shard files
- Classification source: CSRC industry classification

This is meaningful historical industry coverage, but it is not a complete all-history A-share industry master. The summary does not carry raw-shard SHA-256 values or exact originating Actions run lineage, so the ledger remains `partial`, not `verified`.

## Independently downloaded BaoStock probe artifact

Workflow run: `51230257528`  
Artifact: `baostock-classification-probe`  
Artifact size: 336,617 bytes  
Artifact digest: `sha256:527d518decbdc2e208c7e129a9210793dbbf9e28f82e84a08c8b92c6d4b43b82`

Observed probe results:

| Probe date | Returned industry rows |
|---|---:|
| 1991-12-31 | 0 |
| 1995-12-29 | 0 |
| 2000-12-29 | 0 |
| 2005-12-30 | 0 |
| 2006-12-29 | 1,455 |
| 2007-12-31 | 1,585 |
| 2008-12-31 | 1,662 |
| 2009-12-31 | 1,758 |
| 2010-12-31 | 2,101 |
| 2015-12-31 | 2,889 |
| 2020-12-31 | 2,000 |
| 2024-12-31 | 5,407 |
| 2026-12-09 | 5,564 |

The 2020 point is not monotonic and must not be interpolated or treated as a full universe. The 2026 probe includes 340 blank industry values. These counts are probe observations, not complete annual universe coverage.

## Concept classification blocker

The same probe found that the BaoStock SDK does not expose `query_stock_concept`. Therefore, the probe did not acquire historical concept membership. A separate source/adapter is required; industry membership must not be relabelled as concept membership.

## Required next work

1. Preserve and hash each original monthly gzip shard; record the exact Actions run ID and source query date.
2. Reconcile each snapshot against a point-in-time historical security universe, including delisted securities and code changes.
3. Backfill pre-2006 industry classification from an independent source; do not fill missing years by forward/backward copying.
4. Find and test a distinct historical concept-membership source, preserving effective dates and capture provenance.
5. Keep monthly snapshot staleness and `updateDate` semantics visible to PIT consumers.
