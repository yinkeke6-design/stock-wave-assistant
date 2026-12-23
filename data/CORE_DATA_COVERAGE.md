# Core data coverage ledger

This ledger is an evidence-oriented inventory, not a claim that all datasets have been collected.

## Rules
- A dataset is complete only after its artifacts, hashes, requested/actual ranges, universe counts and record counts have been checked.
- Null means unknown/not measured; it must never be interpreted as zero.
- `verified` requires independent coverage checks. A green CI job or a successful probe alone is insufficient.
- `first_public_at`, `known_at`, and `captured_at` are separate timestamps. Reporting period and query date are not substitutes.
- Current listed securities do not represent the historical A-share universe.
- Strategy live approval remains false until the strict research gate independently passes.

## Current snapshot
The JSON records the observed run IDs and known limitations as of 2026-12-23. Update it only from actual run artifacts and source-backed measurements. Do not fill unknown counts with estimates.

## Status meanings
- `not_implemented`: no verified collector/data pipeline exists.
- `blocked_credentials`: a required credential or permission prevents collection.
- `running`: a real collection run is executing.
- `partial`: a probe or partial dataset exists, but required coverage is incomplete.
- `verified`: artifact and coverage checks passed.
- `not_pit_ready`: data exists but historical knowledge-time admission is not satisfied.
- `not_verified`: evidence is insufficient to make a coverage claim.
- `failed`: a real collection or validation attempt failed.

## Evidence update — 2026-12-23 (downloaded artifact audit)

- Market history run `51230066373`: four completed shards (0–3) were downloaded and parsed. They contain 1,116 distinct securities and 3,746,457 daily rows across 1990-12-19..2026-12-22. At the latest job check, four additional shards were in progress and twelve were queued. The 20-shard merge is not complete.
- The same four market artifacts contain 12,706 adjustment-factor rows. This is partial evidence only; continuity and corporate-action reconciliation are not proven.
- BSE probe inside market shard 0: reported universe 369, retrieved 169 (only two of four list pages); six security checkpoints existed, but the generated BSE daily file contained only a header. Root cause: the parser rejected 11-column K-lines when optional market-cap was absent. PR #132 fixes this and adds resumable page caching plus an isolated BSE backfill workflow; it is not yet validated by a completed acquisition.
- Financial run `51238638812`: all eight shard jobs failed. Downloaded shard 0 had 696 assigned securities, 696 failures, zero records, and an empty JSONL because the collector used unsupported `stock=` instead of `symbol=` and did not select the three statement types. PR #130 fixes the adapter call and adds fail-closed coverage tests; no corrected data artifact exists yet.
- Announcement run `51230193028`: validation succeeded, eight collection shards were in progress and twelve queued at the latest check; no data artifacts were available at audit time.

These are observed partial results, not completion claims. The JSON ledger carries the per-domain status and limitations.

- Corrected financial acquisition run `51251829471` and its regression-test run `51251853731` are pending; no corrected financial data is counted yet.
- BSE parser/resume rerun and validation run `51252113526` are pending; no new BSE daily rows are counted yet.


## Correction — completed announcement-index run found in artifact audit (2026-12-23)

- A broader Actions/artifact reconciliation found that announcement run `51007495901` completed all 20/20 shard jobs and produced 20 shard artifacts. The earlier snapshot incorrectly focused only on the newer run `51230193028` and omitted this completed run.
- Artifacts from shard 0 and shard 19 were downloaded and inspected. Their manifests report 404,402 and 424,369 deduplicated records respectively. These are sample shard counts, not a whole-run total; the total remains unknown until all 20 manifests are aggregated.
- The sampled manifests report 518/658 and 513/657 successful calendar days, and 140/658 and 144/657 `empty_unverified_days`. Those empty dates are not proof that no announcements existed.
- The source is the Eastmoney public announcement-index API, not a complete CNINFO/exchange original full-text/PDF archive. Both inspected manifests explicitly set `strict_pit_ready=false`; exact `first_public_at` and `known_at` remain unavailable.
- Newer run `51230193028` is separate and remains active: latest check showed 6 shards in progress, 14 queued, and no artifacts. Do not conflate its state with the completed older run.
- This correction improves the inventory but does not upgrade the announcement dataset beyond `partial`. The complete 20-manifest aggregation, index-to-original-document reconciliation, PDF/full-text coverage, issuer lifecycle coverage, correction-version links and PIT timestamps remain outstanding.


## Additional omitted artifacts found — D4-D8 event candidates and prior financial attempts

- Announcement reconciliation found a second completed 20/20 run: `50982078204`, in addition to `51007495901`. Each run has 20 shard artifacts. This confirms two complete *workflow executions*, not a complete verified announcement corpus. Whole-run record totals have not been calculated because artifacts contain checkpoint/retry generations and must be de-duplicated by final manifest plus data hash.
- D4-D8 domain-event candidate run `50982078212` was also missing from the 13-domain inventory. It produced eight artifacts but the workflow failed: five shard jobs failed and three were cancelled. Downloaded manifests for shards 0, 4, 5, 6 and 7 report 320,267–327,292 keyword-candidate rows each, but 358–377 failed dates per shard. Three checkpoint-only shards end between 2026-01-13 and 2026-05-15, before the requested 2026-12-21 end. These are keyword candidates, not confirmed events; the manifests explicitly say `strict_pit_ready=false`.
- Earlier financial D2 runs `50982219544` and `51006880921` were additional failed attempts (8/8 collection shards failed). Downloaded artifacts from `51006880921` show shard 0: 725 assigned, 0 completed, 725 failed, 0 rows; sampled other shards show the same zero-row outcome. They are not data coverage.
- The inventory now includes a separate `company_domain_event_candidates` dataset instead of hiding those candidate rows under the broad company-evidence domain. It remains partial and cannot be used as verified event truth or strict PIT evidence.


## Explicit component inventory expansion (2026-12-23)

The ledger has been expanded from 14 to 31 explicit dataset rows so that broad labels cannot conceal missing collection work. Newly separated, currently unimplemented components include:

- Market mechanics: exchange trading calendars; suspension/resumption history; historical price-limit rules; point-in-time ST and board rules.
- Disclosure evidence: original full-text/PDF archive; announcement correction/supplement/withdrawal version history.
- Ownership and capital flow: top shareholders/control changes; institutional and fund holdings; research visits; pledge/reduction/unlock events; 龙虎榜 institutional trading history.
- Company moat and commercialization evidence: proprietary products/technology/patents/certifications; customer/supplier/order history; capacity, commissioning, mass production and yield history.
- Industry cycle: product prices, inventory and capacity; supply-demand and value-chain profit-pool history.
- Policy/news: original government/regulator source archive and publication/correction timeline.

These rows are explicitly `not_implemented`, not implied to exist. The existing 13 required domains remain, with the D4-D8 event-candidate domain added as a separate partial dataset. The validator's required ID set and its ledger were synchronized to the same 31 IDs.


## Live announcement rerun update — shard 3 (2026-12-23)

- Current run `51230193028` now has a shard-3 artifact: 433,250 deduplicated records, 517 successful dates, 141 failed dates. The data file SHA-256 is `979f781cd213f13dcf32958396e5dd471a0304818575a4c767f9e8bf95660ff9`. The artifact's files were uploaded and verified on Hugging Face under `company-announcements/runs/51230193028/shard-03-of-20`, but the shard job correctly ended as failed because the 141 dates were not collected.
- Latest job audit: validation success; shard 3 failure; 7 shards in progress; 12 queued. Do not count this as a completed 20-shard rerun.
- Root cause verified against AkShare 1.20.88 source: when Eastmoney returns `total_hits=0`, AkShare constructs an empty DataFrame and then accesses `big_df['代码']`, raising `KeyError('代码')`. PR #135 adds a narrow fallback: query the Eastmoney API directly, treat only explicit zero-hit responses as empty-unverified, and reject malformed or incomplete pagination.
- Targeted checkpoint-resume workflow `51256578367` has been queued to restore the shard-3 artifact from run `51230193028` and retry only failed dates. It has not yet produced a repaired result.


## Second failed announcement shard discovered — shard 0 (2026-12-23)

- Run `51230193028` now has two failed shards, not one: shard 0 and shard 3. Latest job state: validation success, 2 failed, 7 in progress, 11 queued.
- Shard 0 artifact: 404,402 deduplicated records, 518 successful dates, 140 failed dates; data SHA-256 `3361cdd8dbf1f2295cf85735c564ce50244d87e697ecd0656623848256753962`. Its Hugging Face upload was verified, but the shard job failed because the 140 dates were not collected.
- Shard 3 remains 433,250 records, 517 successful dates, 141 failed dates; SHA-256 `979f781cd213f13dcf32958396e5dd471a0304818575a4c767f9e8bf95660ff9`.
- Targeted recovery is running for shard 3 (`51256578367`) and queued for shard 0 (`51257098920`). Both use the saved shard checkpoints and retry only failed dates.


## D4-D8 collector repair linked to inventory

- The D4-D8 candidate collector used the same AkShare 1.20.88 empty-DataFrame path that caused `KeyError('代码')` in the announcement index collector.
- PR #136 applies the narrow explicit-zero-hit Eastmoney fallback to D4-D8, preserves raw source rows, and keeps unrelated schema errors fatal. Its PR test workflow is queued; the 8-shard historical rerun has not started and no repaired candidate artifact is claimed.


## Shard 3 recovery completed — 2026-12-23

- Recovery workflow `51256578367` completed successfully after restoring the original shard-3 checkpoint from run `51230193028` and retrying only its 141 failed dates.
- Final manifest: 658 queried calendar dates; 517 successful; 141 `empty_unverified`; 0 failed; 433,250 raw and deduplicated records; 0 duplicate conflicts.
- Recovered data SHA-256: `1c0f40b9f65a1fdff2619b7fa6fa1d17e9adb1bd732162959b85173069a39796`.
- Important: the technical KeyError failures are cleared for shard 3, but the 141 zero-hit dates are still unverified absence, not proof of no disclosures. This shard is not PIT-ready. Shard 0 recovery and the remaining 18 shards are still outstanding.


## Cross-collector audit update — 2026-12-23

- Announcement shard 3 recovery `51256578367`: completed, 0 failed dates; 141 dates explicitly remain `empty_unverified`.
- Announcement shard 0 recovery `51257098920`: still running; no final artifact yet.
- D4-D8 repaired 8-shard backfill `51258197484`: started after adding push trigger; validator passed; 4 shards active and 4 queued at last audit. No complete artifact set yet.
- Financial collector: found and corrected a literal-newline syntax defect in commit `053d7b92`; latest push acquisition `51258239150` is pending and has not started a job. Do not count prior failed run `51258119260` as validation of the correction.
- CNINFO collector: corrected invalid newline in test fixture; latest test run `51258130500` passed. This proves the test suite, not full archive completeness.


## Full eight-shard announcement failure audit — 2026-12-23

A complete artifact audit of run `51230193028` found eight failed shards (0–7), not two. The failed calendar-date counts were shard 0=140, 1=151, 2=154, 3=141, 4=152, 5=150, 6=142, 7=149: 1,179 failed dates total. Shards 1 and 2 also showed AkShare's missing `公告类型` column error in addition to the zero-hit `代码` error.

PR #135 has now been hardened further: it bypasses AkShare's DataFrame reshaping entirely and queries the raw Eastmoney endpoint, preserving source rows even when classification fields are absent. Explicit zero-hit responses remain `empty_unverified`, not verified no-announcement days. Shard 3 recovery succeeded; shard 0 was still running at last check. A matrix workflow has been added to recover shards 1,2,4,5,6,7 from their original checkpoints. No six-shard recovery result is claimed until artifacts and final manifests are inspected.


## Shard 0 recovery completed — 2026-12-23

- Recovery workflow `51257098920` completed successfully. It restored the source checkpoint from run `51230193028` and retried only the 140 failed dates.
- Final manifest: 658 queried dates; 518 successful; 140 `empty_unverified`; 0 failed; 404,402 raw/deduplicated records; 0 duplicate conflicts.
- Recovered data SHA-256: `12e2032bfe3b82acc0ee1c02097060aa0c509265152eb737da41ead3588d7032`.
- Technical KeyError failures are cleared for shard 0. The 140 zero-hit dates remain unverified, not proof of no announcements. Remaining failed shards 1,2,4,5,6,7 are queued for matrix recovery; shard 3 has also recovered.


## Trading calendar collector added

PR #137 adds a BaoStock `query_trade_dates` collector covering the requested historical range, with raw provider fields, capture metadata, SHA-256, and fail-closed checks for duplicates, sorting, date bounds and invalid flags. Push acquisition run `51260084863` is queued; no calendar data artifact has been verified yet. Even after acquisition, official SSE/SZSE/BSE calendar reconciliation and per-security suspension history remain separate requirements.


## Financial acquisition and original announcement run state refresh

- Financial coverage now points at corrected acquisition run `51258239150` (rather than the obsolete failed run). PR validation for corrected commit `053d7b92` passed; at the latest job audit 3/8 shard jobs were active, 5 queued, and no artifacts had yet been published.
- Original announcement run `51230193028` had 8 failed shards (0–7), 8 active shards (8–15), and 4 queued shards (16–19). The 8 failed shard retries are tracked separately; the original 20-shard run is not complete.


## Coverage ledger expanded from 31 to 38 explicit subdomains

The inventory audit found that several distinct historical evidence classes were still hidden inside broad labels. Seven mandatory subdomains were added to the ledger and exact validator set:

- Financial statement restatement/version history.
- Full corporate-action event history beyond adjustment factors.
- Issuer legal-entity, controller and major-asset history.
- Listing, delisting, name/code and board-transfer event history.
- Effective-dated crosswalk among exchange code, BaoStock, Eastmoney, CNINFO orgId and legal entity.
- Per-security ST/*ST, risk-warning and board-status history (separate from the rulebook itself).
- Macro/industry market time series: rates, FX, commodity/futures, product prices, inventory and utilization.

These seven are explicitly marked not implemented until source-backed records exist. PR #128's validator and regression tests now require all 38 IDs; validation is queued for the latest commit.


## Coverage ledger expanded to 44 mandatory datasets

A second omission audit split out six market-structure/flow inputs that must not be hidden inside generic market data:

- Historical index constituents and weights.
- Margin financing and securities lending/short-selling history.
- Exchange block-trade history.
- Point-in-time share capital and free-float history.
- Director, supervisor, executive and controller share-trading history.
- Daily market breadth, turnover and sentiment series (advancers/decliners, limit-up/down, broken boards and limit-up ladder).

All six are explicitly marked not implemented pending source-backed records. PR #128's exact required-ID set and regression test are being expanded accordingly; this is a completeness-control change, not a claim that these data have been collected.


## Current 44-domain status snapshot

At the latest ledger snapshot: 44 mandatory datasets total; 6 partial, 4 running, 33 not implemented, 1 not PIT-ready, 0 verified complete. This is deliberately fail-closed. The validator's required-ID set and ledger each contain exactly 44 unique IDs, with no missing or extra IDs at the last comparison. No strategy is approved for live use.
