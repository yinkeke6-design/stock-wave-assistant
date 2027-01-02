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


## S2 B(BLOCKED) stop record — 2026-12-24 (PR #161 only)

**Decision: B(BLOCKED). Stop further live pagination retries for this source in this task.** This is a reproducible upstream/source-access blocker, not a PASS and not permission to switch domains. Do not increase page-size fallbacks, retry counts, or pagination depth again until a materially different authenticated/official source path is available. Keep PR #161 open and unmerged; no production deployment.

### Reproduction evidence

- Run `51593735870`, job `159465152752`: terminal FAILURE. Page 2 and page 3 of the BSE current-universe query returned 100 rows each; page 4 failed after 10 attempts with HTTP 502. The probe then exited nonzero after its fallback request also failed after 8 attempts with HTTP 502.
- Run `51593746141`, job `159465187626`: same terminal FAILURE and same page-4 HTTP 502 pattern; page 2 and page 3 returned 100 rows each. This independently reproduces the failure on the same PR head.
- Both runs used head `0543bee7dc33e2425426dcc51c477998b3900388`. Unit tests: 23 passed; BaoStock audit and forced-kill/checkpoint-resume smoke passed. The BSE/C2/C6 acquisition step failed.
- CNINFO candidate collector wrote `bse_delisted_candidates.jsonl`: 2 candidates, SHA-256 `fc65ab83a2bad5517e4568322c9e8b73b15aad3028612c88ae488b4e578be504`. Manifest records multiple pages but `reported_total=null`; collector emitted `CNINFO candidate probe incomplete`. These are discovery candidates only, not a complete official historical roster or effective delisting-date source.
- Artifact run 51593735870: ID `17772190445`, 269897 bytes, ZIP SHA-256 `fefd6f6230d685890c2016f12930b3bc7abd52b9e75e710b34a7791c8dddd7a7` (downloaded and locally verified).
- Artifact run 51593746141: ID `17771539279`, 269903 bytes, ZIP SHA-256 `82bb89045494648bd326a7664c0ad116012ba35cefbaa02ab8b65440a112ad05` (downloaded and locally verified).
- The repeated 502 and CNINFO incomplete pagination are classified **B(BLOCKED)** for this S2 evidence path. No more pagination/retry expansion is authorized by this stop record.

### Tail log excerpt (30 lines; exact Actions output)

```text
2026-12-24T13:24:40.4537818Z {"list_page": 2, "pages": 4, "page_size": 100, "rows_received": 100}
2026-12-24T13:24:44.6268810Z {"list_page": 3, "pages": 4, "page_size": 100, "rows_received": 100}
2026-12-24T13:27:03.4314711Z [BSE LIST PAGE ERROR] page=4 page_size=100: request failed after 10 attempts: HTTP Error 502: Bad Gateway
2026-12-24T13:28:36.2916555Z Traceback (most recent call last):
2026-12-24T13:28:36.2926408Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 268, in <module>
2026-12-24T13:28:36.2932941Z     sys.exit(main())
2026-12-24T13:28:36.2933884Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 164, in main
2026-12-24T13:28:36.2934390Z     securities, list_report = fetch_universe()
2026-12-24T13:28:36.2935121Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 110, in fetch_universe
2026-12-24T13:28:36.2935644Z     securities, report = fetch_universe_page_size(page_size)
2026-12-24T13:28:36.3026028Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 63, in fetch_universe_page_size
2026-12-24T13:28:36.3026609Z     payload = get_json(BASE_FALLBACKS, params)
2026-12-24T13:28:36.3027875Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 46, in get_json
2026-12-24T13:28:36.3028276Z RuntimeError: request failed after 8 attempts: HTTP Error 502: Bad Gateway
2026-12-24T13:28:36.3036430Z ##[error]Process completed with exit code 1.
2026-12-24T13:28:37.0442990Z SHA256 digest of uploaded artifact zip is fefd6f6230d685890c2016f12930b3bc7abd52b9e75e710b34a7791c8dddd7a7
2026-12-24T13:28:37.3756562Z Artifact market-breadth-contract-smoke.zip successfully finalized. Artifact ID 17772190445
2026-12-24T13:25:04.0594786Z {"list_page": 3, "pages": 4, "page_size": 100, "rows_received": 100}
2026-12-24T13:27:24.0556089Z [BSE LIST PAGE ERROR] page=4 page_size=100: request failed after 10 attempts: HTTP Error 502: Bad Gateway
2026-12-24T13:28:58.6677275Z Traceback (most recent call last):
2026-12-24T13:28:58.6684928Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 268, in <module>
2026-12-24T13:28:58.6685639Z     sys.exit(main())
2026-12-24T13:28:58.6686006Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 164, in main
2026-12-24T13:28:58.6688086Z     securities, list_report = fetch_universe()
2026-12-24T13:28:58.6689844Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 110, in fetch_universe
2026-12-24T13:28:58.6691351Z     securities, report = fetch_universe_page_size(page_size)
2026-12-24T13:28:58.6693234Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 63, in fetch_universe_page_size
2026-12-24T13:28:58.6693933Z     payload = get_json(BASE_FALLBACKS, params)
2026-12-24T13:28:58.6695655Z   File "/home/runner/work/stock-wave-assistant/stock-wave-assistant/scripts/probe_bse_eastmoney.py", line 46, in get_json
2026-12-24T13:28:58.6696215Z RuntimeError: request failed after 8 attempts: HTTP Error 502: Bad Gateway
2026-12-24T13:28:58.6824314Z ##[error]Process completed with exit code 1.
2026-12-24T13:28:59.2100519Z SHA256 digest of uploaded artifact zip is 82bb89045494648bd326a7664c0ad116012ba35cefbaa02ab8b65440a112ad05
2026-12-24T13:28:59.5383414Z Artifact market-breadth-contract-smoke.zip successfully finalized. Artifact ID 17771539279
```

### Gate state and resumption condition

- C2 remains FAIL: no verified complete historical BSE identity roster with effective IPO/delisting intervals and per-session expected/observed/suspended/missing reconciliation.
- C6 remains FAIL: official first-public timestamps and verified source payload evidence remain absent for the 113 market records.
- C1/C3/C4/C5/C7 remain as last audited; no claim of overall domain contract completion. `coverage_complete=false`, `strict_pit_ready=false`.
- Resume only after a materially different, documented source-access route or official historical dataset is available; then rerun the gate once with bounded pagination. Until then status remains **B(BLOCKED)**.


### Subsequent automatic PR validation run (2026-12-24; evidence only, no retry initiated)

After the stop record commit, GitHub automatically ran the PR workflow on the same head. This was not a manually requested retry. Run `51595267008` reached terminal FAILURE; job `159470289108` passed unit tests, BaoStock universe audit and forced-kill/checkpoint-resume smoke, then the BSE/C2/C6 acquisition step timed out. The log shows page 2 returned 100 rows, then page 3 failed after 10 attempts with HTTP 502; the action timed out at its 5-minute limit. CNINFO still returned `reported_total=null` across candidate pages and retained only 2 candidates, so it remains incomplete. This independently reinforces B(BLOCKED); do not initiate further same-source runs, pagination expansion or retries.

- Artifact ID `17772702609`, 269838 bytes; GitHub digest `sha256:515e22cc9cd343199684f1b1426d0aac8847b676eeb2cbd484dff546ab0d0832`; downloaded and locally verified with the same SHA-256.
- Exact 30-line tail from job `159470289108`:

```text
2026-12-24T13:39:11.8909522Z (Use `node --trace-deprecation ...` to show where the warning was created)
2026-12-24T13:39:11.9009958Z With the provided path, there will be 21 files uploaded
2026-12-24T13:39:11.9011034Z Artifact name is valid!
2026-12-24T13:39:11.9011380Z Root directory input is valid!
2026-12-24T13:39:12.1425927Z Beginning upload of artifact content to blob storage
2026-12-24T13:39:12.1872284Z (node:2390) [DEP0169] DeprecationWarning: `url.parse()` behavior is not standardized and prone to errors that have security implications. Use the WHATWG URL API instead. CVEs are not issued for `url.parse()` vulnerabilities.
2026-12-24T13:39:12.3014052Z Uploaded bytes 269838
2026-12-24T13:39:12.3122187Z Finished uploading artifact content to blob storage!
2026-12-24T13:39:12.3122843Z SHA256 digest of uploaded artifact zip is 515e22cc9cd343199684f1b1426d0aac8847b676eeb2cbd484dff546ab0d0832
2026-12-24T13:39:12.3123395Z Finalizing artifact upload
2026-12-24T13:39:12.6304203Z Artifact market-breadth-contract-smoke.zip successfully finalized. Artifact ID 17772702609
2026-12-24T13:39:12.6305721Z Artifact market-breadth-contract-smoke has been successfully uploaded! Final size is 269838 bytes. Artifact ID is 17772702609
2026-12-24T13:39:12.6306928Z Artifact download URL: https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51595267008/artifacts/17772702609
2026-12-24T13:39:12.6508638Z Post job cleanup.
2026-12-24T13:39:12.7164787Z [command]/usr/bin/git version
2026-12-24T13:39:12.7204134Z git version 2.56.1
2026-12-24T13:39:12.7232154Z Temporarily overriding HOME='/home/runner/work/_temp/a9bdb64d-fed6-4734-ab57-fb1683957a71' before making global git config changes
2026-12-24T13:39:12.7232888Z Adding repository directory to the temporary git global config as a safe directory
2026-12-24T13:39:12.7236139Z [command]/usr/bin/git config --global --add safe.directory /home/runner/work/stock-wave-assistant/stock-wave-assistant
2026-12-24T13:39:12.7278821Z [command]/usr/bin/git config --local --name-only --get-regexp core\.sshCommand
2026-12-24T13:39:12.7315931Z [command]/usr/bin/git submodule foreach --recursive sh -c "git config --local --name-only --get-regexp 'core\.sshCommand' && git config --local --unset-all 'core.sshCommand' || :"
2026-12-24T13:39:12.7618156Z [command]/usr/bin/git config --local --name-only --get-regexp http\.https\:\/\/github\.com\/\.extraheader
2026-12-24T13:39:12.7648899Z http.https://github.com/.extraheader
2026-12-24T13:39:12.7677425Z [command]/usr/bin/git config --local --unset-all http.https://github.com/.extraheader
2026-12-24T13:39:12.7697382Z [command]/usr/bin/git submodule foreach --recursive sh -c "git config --local --name-only --get-regexp 'http\.https\:\/\/github\.com\/\.extraheader' && git config --local --unset-all 'http.https://github.com/.extraheader' || :"
2026-12-24T13:39:12.7991581Z [command]/usr/bin/git config --local --name-only --get-regexp ^includeIf\.gitdir:
2026-12-24T13:39:12.8023344Z [command]/usr/bin/git submodule foreach --recursive git config --local --show-origin --name-only --get-regexp remote.origin.url
2026-12-24T13:39:12.8400700Z Cleaning up orphan processes
2026-12-24T13:39:12.8629378Z Terminate orphan process: pid (2230) (python)
2026-12-24T13:39:12.8683376Z ##[warning]Node.js 20 is deprecated. The following actions target Node.js 20 but are being forced to run on Node.js 24: actions/checkout@v4, actions/setup-python@v5, actions/upload-artifact@v4. For more information see: https://github.blog/changelog/2025-09-19-deprecation-of-node-20-on-github-actions-runners/
```

The canonical `data/core-data-coverage-ledger.json` is present on PR #128's head, not on PR #161's tree; PR #161 is deliberately kept isolated and PR #128 was not modified. This S2 domain ledger record is maintained in this PR's collector documentation until the canonical ledger change can be made within its owning PR/authorized stack. No merge or deployment.


### S2 supplemental domain ledger and exact BSE failure reproduction (2026-12-24)

The machine-readable S2 domain ledger is `data/market_daily_breadth_turnover_sentiment_history.contract-ledger.json`. It records `gate_status=BLOCKED`, C1-C7, explicit counts, all three run IDs, artifact hashes, the exact reproduction command, and three separate exact 30-line failure-log excerpts. The BSE list command used by the workflow is:

```bash
python scripts/probe_bse_eastmoney.py --universe-only --output artifacts/market-breadth/bse-current
```

The workflow invokes it in step `Acquire current BSE universe and run fail-closed C2/C6 audit`, with a 5-minute step timeout. The same-source BSE route is stopped; no pagination expansion or additional retry is authorized. The canonical cross-domain `data/core-data-coverage-ledger.json` is owned by stacked PR #128 and is not present in PR #161's base tree; this PR therefore adds a scoped S2 domain ledger without modifying PR #128 or PR #168. No merge or deployment.

### BSE lifecycle and C2/C6 re-audit (2026-12-25)

New official-source probes were run after the earlier Eastmoney HTTP 502 blocker; this is a different source path, not a retry against the failed Eastmoney listing endpoint.

- BSE current roster: official endpoint returned 18/18 pages and 360/360 unique current issuers.
- CNINFO official delisting search returned two BSE issuer candidates: 920305 (云创退) and 920680 (广道退). The two official delisting PDFs and IPO-anchor PDFs were downloaded and hashed. Explicit PDF text verifies both BSE listing dates (2021-11-15) and effective delisting dates (2026-07-30 and 2026-01-05); CNINFO announcement metadata verifies each notice's timezone-aware first-public timestamp. The enriched JSONL has 2 rows and SHA-256 `4449c1af76016c16f63235ffe22a9c6f61cb63526d72ec16a368f95af9739661`.
- BSE issuer-specific company-notice endpoint returned zero rows for those two candidates. This is recorded as a source/filter limitation, not evidence that no delistings exist.
- A separate BSE official K-line reconciliation artifact covers 1,242 sessions from 2021-11-15; 1,241 sessions had official daily reports and exact turnover matches, with zero turnover mismatches and zero unexplained missing rows. One session had no daily report. It contains 293 zero-volume rows, but those are not official suspension notices; suspension classification remains UNKNOWN. Expected membership is derived from observed K-line lifecycle intervals, not a complete independently verified historical issuer roster.
- The latest C2/C6 cross-audit remains fail-closed: historical candidate master 362 rows (360 current + 2 delisted); all 360 current issuers lack verified BSE admission/IPO dates; 113 normalized market observations have zero row-matched official `source_public_at` provenance. The two verified CNINFO notice timestamps do not satisfy the 113-row market-data PIT requirement.

Latest evidence:
- BSE lifecycle probe run `51732015529`, artifact `17828975794`, ZIP SHA-256 `0bbd3e2367c725a58f0e9cac94c69dccaca908640cfdfae421adb96d4092a797`.
- Market breadth smoke run `51733731704`, artifact `17827967962`, ZIP SHA-256 `c58c54fcd2430f27bb700a293ff6362a5d9686372a8fa5d6d57f1a7fd4180e30`.
- Machine-readable detail is recorded in `data/market_daily_breadth_turnover_sentiment_history.contract-ledger.json`.

**Decision remains PARTIAL_NOT_ACCEPTED. C2=false, C6=false, contract_pass=false.** No merge or deployment.

### Current BSE issuer lifecycle audit and full-history IPO probe (2026-12-25)

Run `51770227996` completed successfully at workflow level. Artifact `17843680502` (53,228,802 bytes) was downloaded and SHA-256 verified:
`25d219c4286c73b073e60cdc7507a2f903d11e8be0fca1a3af63a560dea564df`.

The official current BSE roster is complete at 360/360 (18/18 pages). The full-history CNINFO issuer collector attempted 360 current issuers, persisted 3,609 page payloads and a per-issuer checkpoint; 319 issuers completed. Only 55 issuers have both an explicit IPO/admission date extracted from an official PDF and a matching CNINFO announcement publication timestamp. 305 current issuers remain without verified admission dates; 41 issuer queries ended in CNINFO 502/504/read-timeout errors. The JSONL SHA-256 is `4bb767e8c3dc42f5e506efc54a6f5a735ed96684e48771aeb2a12d7659f9d9b2`; checkpoint SHA-256 is `9b18f2c847175a1540346beb8ab8ee2e7a4d339a588799e093f8ab8ddd9213a4`.

The 55 verified current IPO dates were cross-checked against the official BSE K-line history: 50/55 first-bar dates match the PDF-verified BSE admission date, while 5/55 have earlier K-line history. This proves that first-bar date cannot be promoted universally to BSE admission date; the five mismatches include prior NEEQ trading history. Unknown rows remain UNKNOWN.

The prior complete pagination of BSE status variants `xxfcbj=0/1` yielded 5,665 unique legacy NEEQ codes (83/87/43 prefixes), not the 92xxx BSE issuer namespace. Those variants are excluded from the BSE historical roster.

A new official BSE `920000–920999` K-line namespace enumeration with per-code checkpointing and candidate issuer-notice verification has been added to the BSE probe workflow. It is still pending live artifact evidence; its output must be treated as candidates, not automatic delistings.

Latest cross-audit remains fail-closed:
- C2=false: 362 candidate identities (360 current + 2 delisted), only 57 rows with verified lifecycle dates, 305 current issuer admission dates missing, no complete historical master, and no hash-backed per-session expected/observed/suspended/missing reconciliation.
- C6=false: 113/113 normalized market observations still lack row-matched official `source_public_at`, publisher URL, document ID and payload-hash provenance.
- Contract decision: `PARTIAL_NOT_ACCEPTED`; no merge or deployment.


## Corrected C6 semantics — data-class-aware provenance (2026-12-26)

The previous rule requiring every market-sentiment row to carry an official first-public timestamp was incorrect for indicators calculated by this research system. A derived statistic such as advancing/declining counts, limit-up breadth, broken-board rate, consecutive-limit height, or prior-limit-up return is not an official publication event. It must never be assigned a fabricated exchange publication timestamp.

C6 is now evaluated by record class:

- `official_source_event`: require timezone-aware `source_public_at`, publisher, official URL, document ID, source field, and a locally retained payload whose SHA-256 matches.
- `market_observation`: require the observation/trade date, named source/provider, timezone-aware `captured_at` and `known_at`, and retained source-payload path plus matching SHA-256. An official publication timestamp is optional and must remain null when the source does not publish one.
- `derived_metric`: require observation date, formula ID/version, non-empty input dataset IDs, a retained input snapshot with matching SHA-256, and timezone-aware `computed_at`, `available_at`, and `known_at`. `source_public_at` is not applicable.

C6 provenance PASS is not a blanket historical-PIT PASS. A derived row is eligible for a particular historical decision only when its evidenced `available_at` is no later than that decision's `pit_decision_at`. Backfilled calculations whose first availability is today cannot be represented as historically available years ago. If no defensible decision-time availability evidence exists, strict PIT remains false and the row must be excluded from historical strategy inputs.

This correction changes the meaning of C6, not the truth of the current evidence. Existing Eastmoney/AkShare and SSE rows are not automatically reclassified as system-derived metrics; they remain source observations until actual input lineage and calculation are implemented. Existing C2 blockers are unchanged. Do not claim C6 or the domain contract passes until the live normalized rows satisfy their respective class rules.


## C2 suspension evidence versus publication time (2026-12-26)

A suspension/resumption status is evidenced by the exchange/issuer announcement itself. For C2 event-state coverage, accept an official CNINFO notice when the retained official PDF has a verifiable source URL and SHA-256 and its text states an unambiguous effective suspension/resumption date. The CNINFO `announcementTime` field is optional metadata: if absent, record `publication_time_status=UNKNOWN`; do not reject otherwise valid C2 event evidence solely for that reason. Keep the effective date distinct from the first-public timestamp.

This does not permit inferring suspension from zero volume. A zero-volume row without a matching official notice interval remains unclassified. Nor does a C2-accepted notice automatically pass C6: missing first-public/availability evidence remains unavailable for historical PIT decisions. C2 coverage and C6 point-in-time availability are separate gates. The suspension probe implements this distinction and its regression fixture omits `announcementTime` while retaining the official PDF effective-date evidence.


### BSE suspension evidence extraction defects and corrections (2026-12-26)

A review of the completed live CNINFO artifact from run `51902710614` found three independent defects that had kept C2 suspension classification at zero:

1. The reconciliation validator still required `source_public_at_verified=true` and a timezone-aware `source_public_at` for each notice. That was an invalid C2 requirement. The validator now checks the official CNINFO document ID/URL, retained raw-page payload and SHA-256, retained PDF and SHA-256, PDF metadata, and an unambiguous effective date. It no longer requires publication time. Publication time remains optional metadata and C6 remains a separate PIT gate.
2. CNINFO search results wrap highlighted title characters in inline HTML. Some resumption titles arrive as `<em>复</em><em>牌</em>`, so literal title matching silently discarded them. The collector now strips inline markup and unescapes titles before filtering, for both archived and live results.
3. The previous date parser searched a broad text window around “停牌/复牌”. A suspension notice saying “自 2023 年 3 月 1 日起停牌，预计将于 2023 年 3 月 15 日前复牌” was incorrectly treated as two conflicting suspension dates. The parser now accepts only dates directly attached to the corresponding effective event phrase and ignores estimated “前复牌” deadlines.

The retained raw-page archive from run `51902710614` contained 19 additional resumption-title matches that the old HTML-sensitive filter had not downloaded as PDFs. These are discovery findings only; their PDFs and effective dates must be verified by the next live run. Regression tests now cover HTML-highlighted resumption titles, effective-date extraction versus estimated deadlines, and C2 classification when publication time is UNKNOWN.

**Gate status is unchanged until the corrected collector and reconciler run against live sources and their new artifact is checked:** C2=false, C6=false, no merge or deployment.
