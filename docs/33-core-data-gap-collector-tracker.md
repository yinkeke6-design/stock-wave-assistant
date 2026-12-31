# 33 core data gaps — collector progress tracker

Updated 2026-12-27 from the CONTRACT-v2 registry, current collector branches and verified Actions artifacts. This tracker maps every original `not_implemented` dataset ID to its implementation/evidence PR and tiered acceptance status; it is not a completion certificate.

| # | Ledger dataset ID | Collector PR | Current evidence | Remaining boundary |
|---:|---|---|---|---|
| 1 | `shareholders_institutions_funds` | PR #156; PR #158 | collector + sample | 机构持仓季度接口及单证券前十大股东样本；未全市场回补 |
| 2 | `company_products_technology_patents` | PR #162 | partial candidate acquisition + resumable collector verified | 173条候选/171 PDF；23/45任务有候选、22项empty_unverified；事实核验未完成 |
| 3 | `customers_suppliers_orders_capacity_yield` | PR #162 | partial candidate acquisition + resumable collector verified | 173条候选；需全文结构化核验，非已验证订单/产能事实 |
| 4 | `industry_supply_demand_profit_chain` | PR #165 | Run 52213753389 PASS：6 tests，单日真实源624行，artifact 18016803771；raw/normalized快照、checkpoint、版本保留通过 | 单日部分商品/仓单样本；全行业供需、产能利用率和利润池未覆盖，PIT未通过 |
| 5 | `historical_suspension_resumption` | PR #152; PR #180 | CONTRACT-v2 T2 limited pass: run 52212033743; 37 tests + live_smoke PASS; 8,793 trading-calendar dates enumerated; forced kill/resume passed with 0 duplicate primary keys; CNINFO original PDF archived for 000610 and one event-date candidate extracted; manifest collector_commit_sha equals Actions head_sha; artifact 18015828730 | Full event history and all-page CNINFO coverage remain unproven (not required as T2 full-history gate); event date remains candidate-only; source_public_at/known_at UNKNOWN; strict PIT false. See PR #180 evidence section. |
| 6 | `historical_price_limit_rules` | PR #167; PR #170 | run 51401870028 bounded source partial；PR #167 Run 52214354646：6 tests PASS，Tushare任务身份绑定page_size/endpoint/fields | 17交易日×3证券，ST状态51行、涨跌停0行；Tushare仍因缺TUSHARE_TOKEN阻断；完整历史与PIT未通过 |
| 7 | `historical_st_board_rules` | PR #167; PR #166; PR #170 | run 51401870028 bounded source partial；PR #167 Run 52214354646：6 tests PASS，ST任务checkpoint参数身份保留 | BaoStock返回51条日状态ST样本；不等于官方规则手册/有效区间历史；全市场与严格PIT未证明；Tushare涨跌停源仍blocked_credentials |
| 8 | `announcement_fulltext_pdf_archive` | PR #147; PR #142 | run 51401501289 completed partial | 2026-12-16~23沪深北三市场共180条记录；每市场2页、3项errors，coverage_complete=false；artifact 17691259773（327,563,253 bytes），ZIP SHA256 64d33822bf5808965dff9feced45dc82e56511cccbe115c0d31d179bc891ecd5 |
| 9 | `announcement_correction_version_history` | PR #163 | partial candidate acquisition + resumable collector verified | 209条候选/207 PDF；24任务中16项有候选、8项empty_unverified；原版本链未关联 |
| 10 | `shareholder_top10_and_control_changes` | PR #158; PR #166 | partial candidate | 单证券单季度前十大股东样本；控制权变更候选公告 |
| 11 | `institutional_fund_holdings` | PR #156 | collector + tests | 季度机构持仓接口；全市场季度历史真实采集待核验 |
| 12 | `research_visits_history` | PR #157 | Run 52213494358 PASS：5 tests；2026-12-23 AkShare真实源123条候选；artifact 18016997069；日期分区checkpoint/哈希恢复通过 | 单日样本，不是完整历史；first_public_at/known_at未确认，PIT未通过 |
| 13 | `pledge_reduction_unlocks_history` | PR #159; PR #171 | bounded live-source smoke passed (2,108 rows; 2 feeds pending) | run 51398401163：2026-12-01至23限量1页/feed，2,108行，empty_unverified=0、failed=0、partial_pages_pending=2；artifact 17691210588，513,103 bytes，ZIP SHA256 d20a6a3bb6d6e947968b257bff1af8af8edfc99f4c76185efab68d5f3d859424。两路分页未完成；raw/normalized、严格PIT、强杀续采仍未验收。 |
| 14 | `lhb_institutional_trading_history` | PR #151 | bounded live-source smoke passed: 75 rows | run 51398852720：2026-12-23单日真实接口75行；artifact 17691590059；全历史分页、席位身份、normalized、PIT及强杀续采未验收 |
| 15 | `company_product_patent_certification_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集50条公告候选；非专利登记数据，需事实核验 |
| 16 | `company_customer_supplier_order_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集92条公告候选；不等于完整订单台账 |
| 17 | `production_capacity_mass_production_yield_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集31条公告候选；尚未结构化量化产能、量产、良率 |
| 18 | `industry_price_inventory_capacity_history` | PR #165 | Run 52213753389 PASS：单日真实源624行，raw/normalized版本快照与checkpoint通过 | 现货价格/基差/仓单样本；产能利用率与行业全覆盖缺失 |
| 19 | `industry_supply_demand_profit_pool_history` | PR #165 | Run 52213753389 PASS：单日真实源624行，快照幂等与修订保留通过 | 部分价格和仓单样本；供需平衡与利润池尚未建立 |
| 20 | `policy_news_original_source_archive` | PR #154 | Run 52213138054 PASS：6 tests；URL+payload hash不可变快照、fsync、幂等恢复与失败重试通过 | 本轮为mock测试，尚无最新真实官方feed烟测；全政策来源覆盖未验收 |
| 21 | `financial_statement_restatement_versions` | PR #163 | partial candidate acquisition + resumable collector verified | 已采集15条重述候选；原报告、报告期、更正值和首次披露时点未关联 |
| 22 | `corporate_action_event_history` | PR #145 | Run 52214442930 PASS：6 tests；3证券×3年共9任务，3条记录、6条queried_empty_unverified、0失败；9个不可变gzip任务chunk与聚合重建通过；artifact 18018006103 | 有界样本，不是全市场/全历史；退市证券、公司行动语义归一和严格PIT仍未证明 |
| 23 | `issuer_legal_entity_control_asset_history` | PR #166 | bounded broad-window candidate run 51382200143; 799 rows | run 51382200143：该域799条候选；四域合计2,159条，最多3页/任务；artifact 17684638470（632,601,745 bytes）。候选不等于法律事实；全历史、normalized、PIT、强杀续采未验收。 |
| 24 | `security_listing_delisting_name_change_history` | PR #166 | bounded broad-window candidate run 51382200143; 633 rows | run 51382200143：该域633条候选；最多3页/任务；artifact 17684638470。上市/退市/更名有效日期仍需交易所对账；全历史、normalized、PIT、强杀续采未验收。 |
| 25 | `security_identifier_crosswalk_history` | PR #166 | bounded broad-window candidate run 51382200143; 362 rows | run 51382200143：该域362条候选；最多3页/任务；artifact 17684638470。代码映射和法律主体连续性未确认；全历史、normalized、PIT、强杀续采未验收。 |
| 26 | `security_board_st_risk_status_history` | PR #166; PR #167 | bounded broad-window candidate run 51382200143; 365 rows | run 51382200143：该域365条候选；最多3页/任务；artifact 17684638470。ST状态起止区间和板块规则仍需官方核验；全历史、normalized、PIT、强杀续采未验收。 |
| 27 | `macro_industry_market_time_series` | PR #164; PR #165 | Run 52213440467 PASS：6 tests；四个宏观feed真实采集788行；artifact 18017800660；raw/normalized版本快照通过 | 仅四个宏观feed；行业价格库存/产能/利润池、发布日历和修订首发PIT未覆盖 |
| 28 | `historical_index_constituents_weights` | PR #160 | retry run 51402523560 queued | 首次因代码文件换行转义错误失败（2个provider任务）；已修复输入并推送重跑 |
| 29 | `margin_financing_short_selling_history` | PR #149 | bounded live-source smoke passed: 12,354 rows | run 51399641239：4个近期交易日、沪深两市12,354行，2任务empty_unverified、0 failed；artifact 17691061375；全历史、证券出借、normalized、PIT及强杀续采未验收 |
| 30 | `block_trade_history` | PR #150 | bounded live-source smoke passed: 70 rows | run 51399166756：修正AkShare参数后，2026-12-23单日70行，artifact 17691300997；全历史、normalized、PIT及强杀续采未验收 |
| 31 | `share_capital_free_float_history` | PR #153 | bounded live-source smoke passed: 16 rows | run 51398904222：3证券、2026-01-01至2026-12-23返回16条；artifact 17690179197；全市场历史、字段/公司行动核对、normalized、PIT及强杀续采未验收 |
| 32 | `insider_management_share_trade_history` | PR #155 | bounded live-source smoke passed: 270 rows | run 51398916170：3证券两类接口共270条候选；artifact 17691052095；全证券历史、公告原文关联、normalized、PIT及强杀续采未验收 |
| 33 | `market_daily_breadth_turnover_sentiment_history` | PR #161 | partial / GATE_33=BLOCKED | 最新HEAD `78f55428c6341e523e80c09bd2f3ea35db99abb9`，run `51571932009` SUCCESS，9 tests passed；限量实时探针确认两个已知退市代码及1条日线，之前全证券主表查询5,569行（仅沪深，非历史无幸存者偏差宇宙）；BSE/历史退市证券及逐日expected/observed/suspended/missing对账未证明。强杀恢复：artifact总113行、恢复新增81行、0失败/0空/0重复主键、resumed=1。日线字段无官方发布时间，`known_at`只是首次观察时间，`strict_pit_ready=false`。artifact [17762670424](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51571932009/artifacts/17762670424)，ZIP SHA256 `5ed148dc485ecf26091ae47a1f7f71b06bfcde19f3bf3f152d050c7f07a253a7`。C2/C6仍否。 | 新增 BSE 历史边界防回归（2021-01-01 起、退市历史 false）；run 51585932156 16 tests passed; full run SUCCESS; artifact 17768287889; 113 raw/normalized; C2/C6 still fail.

## Global acceptance gate

- None of these draft PRs is counted as merged into `main`.
- A collector/test pass is not the same as successful source acquisition.
- Candidate announcement rows are not verified business facts.
- Missing responses are not interpreted as zero events.
- `report_period`, source publication time, `known_at` and `captured_at` remain separate.
- Full historical universe/date coverage, source reconciliation, corrections and PIT are still required.
- Live strategy approval remains false until every required data domain and strategy gate passes.



## CONTRACT-v1 audit — Wave A (2026-12-24, rechecked)

Boolean columns mean the contract requirement has implementation plus evidence; an implementation stub or unrelated candidate feed is not enough. None of the Wave A entries passes CONTRACT-v1.

| dataset_id / dependency | C1 | C2 | C3 | C4 | C5 | C6 | C7 | contract_status | last_run_id | artifact | blocker |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|
| `exchange_trading_calendar` (PR #137 dependency) | 是 | 否 | 否 | 否 | 否 | 否 | 否 | partial | UNKNOWN | 无合同artifact | 仅BaoStock单文件快照；无跨run checkpoint、状态化失败/空/部分、raw+normalized、合同manifest/PIT/恢复测。 |
| `security_listing_delisting_name_change_history` (#24, PR #166) | 是 | 否 | 是 | 是 | 否 | 否 | 否 | partial | UNKNOWN | 17680454639（有限窗口） | 仅2026-12-01至23候选窗口；无1990年至今完整覆盖证据；manifest逐文件哈希、PIT和合同级live恢复缺失。 |
| `security_identifier_crosswalk_history` (#25, PR #166) | 是 | 否 | 是 | 是 | 否 | 否 | 否 | partial | UNKNOWN | 17680454639（有限窗口） | 代码变更公告候选未形成经交易所/法律主体核验的连续crosswalk；全历史、PIT、manifest及恢复证据缺失。 |
| `issuer_legal_entity_control_asset_history` (#23, PR #166) | 是 | 否 | 是 | 是 | 否 | 否 | 否 | partial | UNKNOWN | 17680454639（有限窗口） | 控制权/资产公告候选不证明法律主体、控制权生效或资产交割；issuer_id保持UNRESOLVED；全历史/PIT/恢复证据缺失。 |
| `historical_suspension_resumption` (#5, PR #152) | 是 | 否 | 是 | 是 | 是 | 否 | 是 | partial | 51393465005 | suspension-resumption-contract-smoke-51393465005 / 17689055365 | C2：AkShare stock_tfp_em无page/cursor；仅4个离散日期（2018/2020/2023/2026）、2,792只证券样本，不证明1990年至今连续覆盖。C6：source_public_at/known_at=UNKNOWN，strict_pit_ready=false，故PIT门禁保持否。C7：run 51393465005首个任务checkpoint落盘后强制SIGKILL，再--resume成功，resumed=true、跳过1个已完成窗口；6,086 raw/6,086 normalized，0 empty、0 failed，raw/normalized重复主键均0；ZIP SHA256=b76bbe55af4d2199ec72602401abebf1c0a318a76a3288e062fe29c7534d1e05。 |
| `historical_price_limit_rules` (#6, PR #167/#170) | 是 | 否 | 是 | 否 | 否 | 否 | 否 | blocked | 51343134271 | 17667001600（价格源未采；PR #170 source-smoke未触发） | TUSHARE_TOKEN缺失，stk_limit未请求；PR #170仅新增BaoStock交易日历/期末可用宇宙发现和手动限量探测入口，尚无真实运行产物；退市覆盖、raw+normalized、合同manifest/PIT/恢复证据缺失。 |
| `historical_st_board_rules` (#7, PR #167/#170) | 是 | 否 | 是 | 否 | 否 | 否 | 否 | blocked | 51343134271 | 17667001600（仅3证券ST状态；PR #170 source-smoke未触发） | PR #170新增日历/可用证券宇宙发现入口但尚未运行；isST日状态样本不等于官方规则手册及有效区间；退市全宇宙、raw+normalized、合同manifest/PIT/强杀续采证据缺失。 |
| `security_board_st_risk_status_history` (#26, PR #166/#167) | 是 | 否 | 是 | 是 | 否 | 否 | 否 | partial | 51343134271 | 17667001600（3证券样本） | 仅3证券日ST样本及近期候选公告；全证券宇宙、有效起止区间、官方核验、合同manifest/PIT/live恢复均未通过。 |


## 并行审计复核 — 25条开放PR（2026-12-24）

- 22条代码PR（#149–#167共19条，另有#169/#171/#172）的采集器pytest job均有success run；#168/#173为文档PR；#170尚无Actions run。
- #152另有真实接口小样本及checkpoint续采run `51393465005`，但AkShare接口无连续分页能力，C2仍blocked。
- #149–#151、#153–#167、#169、#171、#172的PR workflow为pytest-only；#170的真实source-smoke仅手动dispatch；#152的PR workflow执行四个离散日期真实smoke，不是正式批量回补。
- #166宽窗口run `51382200143`已完成：四域候选行799/633/362/365，共2,159行，最多3页/任务；artifact `17684638470`，632,601,745 bytes，ZIP SHA-256 `fb0eefe194061c3006c7f71a705c452a9cf6c7dbdc1513d5e18556e923d71525`。它不证明全历史、法律事实、PIT或强杀恢复。
- #171旧run `51382066389`真实采集失败，日志明确为 `KeyError: 'partial_pages_pending'`；已在当前分支加入单页/每feed限量真实source-smoke push workflow，等待本轮Actions结果。
- #175共享validator测试run `51396530685`为8 passed，仅证明validator自身测试通过。严格验收仍为0/33。


### PR #161 — BaoStock live probe follow-up (2026-12-24)

- PR head: `b5a6c45ee624d98255dba040462eb877a37689c7`; PR remains open/draft, not merged.
- Actions run `51570155985`: SUCCESS; 9 tests passed; live BaoStock probe and forced-kill/resume completed.
- Source probe: `query_stock_basic` returned 5,569 rows (SH 2,469, SZ 3,100; status 0=345, status 1=5,224); known delisted samples `sh.600002` and `sz.000003` are present. This does not prove historical all-A universe completeness; BSE and historical delisted BSE coverage remain unverified.
- Historical daily endpoint `query_history_k_data_plus` returned fields `date, code, open, high, low, close, preclose, volume, amount, adjustflag, turn, tradestatus, pctChg, isST`; no official publication timestamp field was present. `known_at` remains first-observed retrieval time, not official publication time; `strict_pit_ready=false`.
- Recovery smoke: forced kill after durable checkpoint, resume succeeded; total rows 113, rows added after resume 81, failed 0, empty_unverified 0, duplicate primary keys 0, resumed 1.
- Artifact [17761547211](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51570155985/artifacts/17761547211), ZIP SHA256 `68d88db5a77b717461ab048ce498c7533cc83332529f9295c555395be17de13d`.
- Next: resolve C2 with authoritative historical SH/SZ/BSE listing-delisting universe and date-level reconciliation; resolve C6 with a source that exposes verifiable official publication time. Do not mark #33 PASS or start full-market backfill.


### PR #161 — transient BaoStock probe failure and retry hardening

- A second Actions invocation on the prior probe code, run `51570163987`, failed at the BaoStock security-master request after login with SDK error `10002007: 网络接收错误`; pytest had passed (9/9). This is a transient source/network failure, not evidence that the endpoint lacks data.
- The same probe completed successfully in run `51570155985` and produced artifact `17761547211`; the successful output is retained separately and does not erase the flaky failure.
- Current PR HEAD advanced to `9360b524bc2d6ad2e8c397368fe7d025531cc675`. Probe script now retries failed query/read attempts up to four times, re-logs in between attempts, and uses a 45-second socket timeout. Workflow path filters now include the probe script for both push and pull_request events.
- This retry hardening is not yet backed by a run on the new HEAD; C2/C6 remain false. Next action: execute/verify the workflow on current HEAD and continue C2/C6 source reconciliation.


- Follow-up retry hardening advanced PR #161 to HEAD `14ab8f1ae80c2197440c8158c8f4cd07c6d0d319`: BaoStock probe retries capped at 2 attempts with a 20-second socket timeout; the probe step is capped at 210 seconds and the job at 12 minutes. The prior run `51571175337` was still stuck at probe step when checked; no Actions result is available for the latest HEAD. Tracker JSON records this as UNKNOWN, not PASS.


### PR #161 — successful BaoStock retry and checkpoint evidence (run 51571175337)

- Run `51571175337` completed all steps successfully on prior retry HEAD `9360b524bc2d6ad2e8c397368fe7d025531cc675`; 9 tests passed.
- BaoStock probe: 5,569 security-master rows (SH 2,469, SZ 3,100; status 0=345, 1=5,224); both sampled delisted codes present; daily history fields still have no official publication timestamp; BSE/historical delisted-BSE completeness remains unverified.
- Forced-kill/resume smoke: 103 total rows, 81 added after resume, 0 failed, 0 empty-unverified, 0 duplicate primary keys, resumed=1; strict PIT false.
- Artifact [17762705216](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51571175337/artifacts/17762705216), ZIP SHA256 `a6a87a0845091eb01b04034044370b9f1e3fdb6cefcba6f6e1846043fb727376`.
- Latest bounded-runtime HEAD `14ab8f1ae80c2197440c8158c8f4cd07c6d0d319` has a separate run `51571510134` in progress; do not transfer the prior run's PASS to this HEAD. C2/C6 remain unpassed.


### PR #161 — latest bounded live probe PASS (2026-12-24)

- Latest PR HEAD `78f55428c6341e523e80c09bd2f3ea35db99abb9`; Actions run [51571932009](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51571932009) SUCCESS; 9 tests passed.
- Live BaoStock probe completed using filtered checks: known delisted samples `sh.600002` and `sz.000003` both present; one real `sh.600000` daily row returned; fields `date, code, open, high, low, close, preclose, volume, amount, adjustflag, turn, tradestatus, pctChg, isST`; no official publication timestamp field. Prior successful full security-master query returned 5,569 rows, but this is not proof of a survivorship-free historical all-A universe.
- Forced-kill/resume smoke: 113 total rows, 81 added after resume, 0 failed, 0 empty-unverified, 0 duplicate primary keys, resumed=1; strict PIT false.
- Artifact [17762670424](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51571932009/artifacts/17762670424), ZIP SHA256 `5ed148dc485ecf26091ae47a1f7f71b06bfcde19f3bf3f152d050c7f07a253a7`.
- C2 remains false: historical BSE and historical delisted-BSE universe plus date-level expected/observed/missing reconciliation not delivered. C6 remains false: no official publication timestamp for BaoStock daily records; `known_at` is retrieval time only. No full backfill authorized.


### PR #161 — final bounded probe recheck (2026-12-24)

- Confirmed workflow run `51571932009` on HEAD `78f55428c6341e523e80c09bd2f3ea35db99abb9`: SUCCESS, 9 tests; bounded BaoStock live probe returned two known delisted-code identity matches and one daily-history sample.
- Checkpoint recovery remained successful: 113 artifact rows, 81 newly added after resume, zero failed / empty_unverified / duplicate primary keys, `resumed=1`.
- This run does not close C2: historical SH/SZ/BSE identity universe, historical delisted securities, and per-session expected/observed/suspended/missing reconciliation remain absent. It does not close C6: no source publication timestamp exists in the sampled BaoStock daily response; retrieval `known_at` is not `source_public_at`.
- Artifact `17762670424`; ZIP SHA256 `5ed148dc485ecf26091ae47a1f7f71b06bfcde19f3bf3f152d050c7f07a253a7`. `strict_pit_ready=false`; no full-history backfill authorized.


## PR #175 — CONTRACT-v1 gate hardening follow-up (2026-12-24)

- Locked work item: PR #175, branch `feat/33-collector-contract-gate-20261224`; latest head `82fd35c2a08b2e5d7b635e7513a1aeb373616d89`. PR remains OPEN/DRAFT and unmerged.
- Regression red: [run 51573287018](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51573287018) — 24 passed, 1 failed. New test `test_coverage_claim_without_reconciliation_evidence_is_blocked` exposed a false PASS: a generic hashed evidence file plus `coverage.complete=true` was accepted.
- Corrected green: [run 51573997073](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51573997073) — 27 passed in 0.09s. SSE homepage probe HTTP 200, 65,780 sampled bytes; response SHA256 `b929d7f855af532c4f10ea66e01d3ba46fc702ca10ba730186234702c1ff16fa`.
- C2 now requires structured `longxing.coverage-reconciliation.v1` evidence with manifest-matching requested dates, hashed expected/observed JSONL unit ledgers, exact unit-ID/year/entity reconciliation, zero missing/unexpected/changed/duplicate units, at least two years and two entities, plus cursor multi-page/end-of-stream or full-dump completion proof.
- C7 now requires structured `longxing.forced-resume-evidence.v1`, numeric Actions run IDs, forced-kill and resume flags, valid pre/post checkpoint SHA-256, and integer zero duplicate primary keys. PIT evidence timestamp is passed explicitly; mutable function-attribute state was removed.
- Regression suite retains negative tests for missing hash, missing PIT, candidate-only/acquired-unverified tasks, path traversal, duplicate keys, and missing forced-resume evidence.
- Evidence boundary: the green run proves validator tests and SSE homepage reachability only. It does not fetch every record URL or independently authenticate record identity/publication-time semantics. Each domain must still prove authoritative expected-universe completeness and source-specific PIT. No dataset C1–C7 PASS is implied; global accepted domains remains 0/33. No merge, full-history collection, or deployment.


## PR #175 — S1 validator gate PASS (2026-12-24)

- PR remains OPEN/DRAFT and unmerged. Branch `feat/33-collector-contract-gate-20261224`, latest verified head `73543851e11f12aef42d465428e533c9c2b4346b`.
- Three independent negative tests were introduced and all failed against the vulnerable validator in run [51576904033](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51576904033): string-only collector entrypoint; PIT publication timestamp not tied to raw record field; coverage ledger without hashed universe snapshot.
- Fixed C1 entrypoint file/hash/syntax validation; C2 hashed official-universe snapshot and exact unit ledger reconciliation; C6 source_public_at-to-raw timestamp binding.
- C7 strict CLI now queries GitHub Actions API and checks run ID, repository, canonical URL, completed/success conclusion and head SHA. Missing `GITHUB_REPOSITORY` or `GITHUB_TOKEN` blocks strict validation.
- Final regression run [51577706035](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51577706035): SUCCESS, 34 passed in 0.11s. A prior green run [51577262893](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51577262893) had 30 passed before the C7 API-attestation tests were added.
- Run [51577601416](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51577601416) had 34 tests pass but the optional SSE homepage probe returned HTTP 403; that unrelated external probe was removed from blocking CI. This does not indicate validator-test failure or source acquisition.
- S1 `gate_status=PASS` means the shared validator's negative-test gate is closed. It does NOT mean any data domain passed CONTRACT-v1: `contract_v1_passed_domains=0`, `strict_pit_ready=false`, `full_history_verified=false`.
- Residual boundaries: per-record source URLs/redirects are not fetched by the validator; universe snapshot authenticity and timestamp-field semantics remain domain-owned; API run attestation does not independently review every workflow step or acquisition artifact.
- Next stage: S2 PR #161 market breadth. C2 historical all-A/BSE/delisted universe reconciliation and C6 official publication-time evidence remain unpassed. No merge to main, deployment or formal full-history collection.


## PR #161 — market breadth source audit expansion (2026-12-24)

- Tested branch `feat/market-daily-breadth-sentiment-collector-20261223`, tested SHA `4b54235d9eea4bfae6695e2c54b35bfdad345fbf`; Actions run [51579884315](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51579884315) SUCCESS, **10 tests passed**.
- Artifact [17765108335](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51579884315/artifacts/17765108335), ZIP SHA-256 `60746f09c97f01b0c71ea444fca79d488d46dc9a3df5a8981be88c2df7e99ba1`.
- Live BaoStock `query_stock_basic(code='', code_name='')` returned 9,086 total instruments; after filtering `type=1`, the stock-only universe is **5,569 unique SH/SZ codes**: 5,224 status=1 and 345 status=0, zero duplicate stock codes. The all-instrument and equity-only JSONL files have valid line delimiters and independently checked hashes.
- Equity universe SHA-256: `927f7961ec38a9117627ead0e6233e5b6d1e29d2d45a1f17531892eb96ba8147`; all-instrument snapshot SHA-256: `ce209d85fe2dff9806fe3694fa6537d8cc2e56573df8c2c8dd3f1aac4ab7d23e`.
- Four real SH/SZ identities were sampled across 2010, 2018 and 2024: active `sh.600000`, `sz.000001`; delisted `sh.600193`, `sz.000016`. 12 windows returned 60 daily rows; sample JSONL SHA-256 `b5616380f78c6dcab06b2fdcc4b19f4fe6ff8967dab8526f79256415fb66cd58`.
- The collector's separate bounded sentiment smoke returned 111 rows; forced-kill/resume confirmed `resumed=1`, `failed=0`, `empty_unverified=0`, `duplicate_primary_keys=0`; `strict_pit_ready=false`.
- **C2 remains false**: BaoStock snapshot does not include BSE; historical delisted-BSE coverage is unknown; no authoritative full SH/SZ/BSE historical issuer universe and no per-session expected/observed/suspended/missing reconciliation yet.
- **C6 remains false**: daily source has trade date but no official publication timestamp. `source_public_at=UNKNOWN`; retrieval-time `known_at` is not a publication time. No strict PIT claim.
- Current contract: C1/C3/C4/C5/C7 = true; C2/C6 = false; market breadth remains `partial`; global contract domains passed remains 0/33. Next lock stays PR #161; no main merge or deployment.

### PR #161 — fail-closed C2/C6 gate regression (2026-12-24)

- New PR branch head: `f37621421f1f89718bca5f01a6895357ce50bfe9`.
- Added `assess_contract_gate()` to the BaoStock source audit. C2 requires both verified historical delisted-BSE coverage and complete per-session expected/observed/suspended/missing reconciliation; C6 requires verified official `source_public_at`. `known_at` is explicitly not accepted as a substitute.
- Added two negative tests: current-only BSE plus missing session reconciliation remains C2 false; unknown official publication time remains C6 false.
- Actions run [51581196246](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246): focused test step SUCCESS, 12 tests passed, 0 failed. At this tracker update the live BaoStock probe step was still `in_progress`; no full workflow success or new artifact/hash is claimed.
- The existing BSE probe (`scripts/probe_bse_eastmoney.py`) obtains only the current BSE list and daily bars beginning 2021-01-01; its manifest explicitly sets `historical_delisted_bse_coverage=false`. It cannot satisfy historical BSE universe coverage.
- Domain status remains partial: C2=false, C6=false, contract_pass=false; global passed domains remains 0/33. No main merge, full-history batch collection, or deployment.

### PR #161 — bounded smoke artifact inspection (2026-12-24, run 51581196246)

- Workflow [51581196246](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246) completed with **failure**. The focused pytest step passed **12/12**, and the BaoStock source-audit step completed successfully; the live collector step failed and must not be reported as a full workflow pass.
- Downloaded and inspected artifact [17765159667](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246/artifacts/17765159667): 248,387 bytes; ZIP SHA-256 `2227477a4ed07f8b407449d851ac1b749841030fd9644715eb482d4fa601e823`.
- Manifest: raw=105 rows, normalized=105 rows; `failed=1`, `empty_unverified=0`, `resumed=1`, `duplicate_primary_keys=0`, `rows_new_this_process=73`. Four Eastmoney feeds acquired rows; SSE turnover failed after 3 attempts with `ConnectionError: [Errno 101] Network is unreachable`. This is a failed task, not an empty result or zero turnover.
- Forced-kill evidence is real: log contains `FORCED_KILL_CONFIRMED after durable checkpoint`; manifest records `forced_kill_resume_passed=true`, checkpoint SHA-256 `830e56c66965296245fb09251fc9ad7aa8291504b909745109e744239d4f3deb`. C7 bounded resume is therefore evidenced despite the separate SSE feed failure.
- Raw SHA-256 `58c14830c65dd88385931824a1ed35ad1f0834ccb5be3eaf0c518a3ce67bacbe`; normalized SHA-256 `c94729259ce865a2b18805cafdf04ceb14d8d8eb9bda05928a7d7f874eced5eb`.
- BaoStock audit in the same artifact: 9,086 total instruments; 5,569 unique SH/SZ equities (5,224 active + 345 delisted); no BSE, no verified historical delisted-BSE coverage, no per-session expected/observed/suspended/missing reconciliation. Daily source lacks official publication timestamp; `source_public_at` is absent on all 105 rows and strict PIT remains false.
- Domain remains partial: C1/C3/C4/C5/C7=true, C2/C6=false; global accepted domains remains 0/33. Next action remains S2/PR #161: address the transient/unreachable SSE feed separately, then continue authoritative historical BSE universe + session reconciliation research and official publication-time sourcing. No main merge, full-history collection, or deployment.


### PR #161 — SSE feed BLOCKED + C2/C6 evidence boundary (2026-12-24)

- SSE turnover subtask is marked **BLOCKED** after all 3 configured attempts in run [51581196246](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246) failed with artifact-manifest error `ConnectionError: [Errno 101] Network is unreachable`. Reproduction: `python scripts/collect_market_daily_breadth_sentiment_history.py --dates-file artifacts/market-breadth/dates.txt --output-dir artifacts/market-breadth --retries 3`.
- Job `159423393399`, step `Live-source forced-kill and checkpoint-resume smoke`, failed because `manifest["counts"]["failed"] == 0` was false; actual counts were rows=105, failed=1, empty_unverified=0, resumed=1, duplicate_primary_keys=0, rows_new_this_process=73. This is not an empty response or zero turnover.
- Reproduction, exact artifact exception, and the final 30 actual job-log lines are preserved in `docs/evidence/market-breadth-sse-blocker-51581196246.log`. Limitation is explicit: the job log itself did not print the socket exception; the precise ConnectionError comes from the downloaded artifact manifest. Do not claim the 30-line log excerpt independently contains the socket exception.
- A failed-job rerun was started through GitHub Actions; run ID remains `51581196246`, attempt 2 was still in progress at tracker update. No retry result is claimed until completed.
- C2 remains false: existing `scripts/probe_bse_eastmoney.py` only enumerates the current BSE list and requests daily bars from `20210101`; its manifest hard-codes `historical_delisted_bse_coverage=false`. No verified historical delisted-BSE issuer roster or official effective listing/delisting intervals are present in this repository; per-session expected/observed/suspended/missing reconciliation cannot be computed honestly without that source.
- C6 remains false: sampled BaoStock daily records expose trade date but no official publication timestamp; latest 105 raw/normalized sentiment records have no `source_public_at`. `known_at`/capture time are retrieval metadata and cannot be substituted. No official source with field-level publication-time evidence has been verified in this run.
- Current domain state remains C1/C3/C4/C5/C7=true, C2/C6=false; global accepted domains 0/33. This records a feed-level BLOCKED item, not completion of S2. Continue PR #161; no main merge, full-history collection, or deployment.


### PR #161 — attempt 2 rerun artifact inspected (2026-12-24)

- Workflow [51581196246](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246), latest attempt 2, job [159428399681](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246/attempts/2): **SUCCESS**. Focused tests remain 12/12 passing.
- Downloaded and inspected artifact [17767191622](https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/51581196246/artifacts/17767191622): 248,904 bytes; ZIP SHA-256 `9d74c76116169cf8268d73a3a7caea7aba02f729cff04b15b553607a34ddb6d5`.
- Live one-date smoke (2026-12-23) now acquired all five feeds, including SSE turnover: raw=113, normalized=113, failed=0, empty_unverified=0, resumed=1, duplicate_primary_keys=0, rows_new_this_process=81. The previous SSE network failure recovered on rerun; the feed-level failure is no longer current BLOCKED evidence.
- Raw SHA-256 `cb85b4c35fb735e283491f8679fce857cd24f0e845ec24087c3130d9fb819511`; normalized SHA-256 `b674d40b57f5e076caa82f839a7be2281bbbac3dad6e67636fd47e58bbf06c85`; checkpoint SHA-256 `7a44ed622d86030bb8e4272b814ef8dac7f5585b8ce33eb9f1d16b2963fc2798`.
- This is a bounded one-date smoke only: `coverage_complete=false`; Eastmoney pools are recent-only and not all-A breadth; SSE turnover is Shanghai-only. C2 remains false because BSE/historical delisted-BSE and per-session reconciliation are absent. C6 remains false because `source_public_at` is missing on all 113 rows; `known_at` is first-observed/persisted time, not official publication time. `strict_pit_ready=false`.
- Domain state remains C1/C3/C4/C5/C7=true, C2/C6=false; global accepted domains remains 0/33. The previous SSE transient is cleared, but S2 is not contract_pass. Continue PR #161; no main merge, formal full-history collection, or deployment.


## 2026-12-24 S2 源码审计补充

- 检查 main 的 `scripts/probe_bse_eastmoney.py`：证券列表过滤 `m:0+t:81+s:2048`，字段仅 `f12/f14/f26`；K 线请求 `beg=20210101`。这只能证明当前北交所列表及 2021-01-01 起的行情请求，不能证明更早历史或退市证券覆盖。
- 当前代码未提供历史 BSE 退市证券名录及有效上市/退市区间，也没有逐交易日 expected/observed/suspended/missing 对账。
- 对仓库执行的代码检索未找到已实现且可核验的官方 `source_public_at` 发布时间字段绑定。该结果仅描述当前仓库，不推断外部不存在数据源。
- 因此 C2、C6 继续为 false；不将当前名单、行情起始日期、抓取时间冒充历史覆盖或官方发布时间。


## 2026-12-24 逐交易日对账工具

- PR #161 新增 `scripts/reconcile_market_breadth_sessions.py`：以证券上市/退市有效区间和逐日 bars 为输入，逐交易日分别统计 expected、observed、traded、显式停牌、未解释缺失、意外出现证券，并检测重复 `(date, code)` 主键。
- 新增 `tests/test_reconcile_market_breadth_sessions.py`，覆盖正常成交、明确停牌、缺失不能冒充停牌、退市区间外意外记录及重复键。
- 工具输出会保存输入文件 SHA-256，但明确标记 `source_authenticity_verified=false`、`contract_c2_pass=false`。没有权威历史全市场证券快照/交易日历和真实全市场行情输入，不会因工具运行成功而宣称 C2 通过。
- CI run `51584302355`（head `56c231219982af55a66e9ed91d9f6173a927c838`）正在执行；结果未出前不报告测试通过。


## 2026-12-24 逐交易日对账 CI 进度

- run `51584302355` / job `159433763865`：依赖安装 SUCCESS，新旧 focused pytest step SUCCESS。
- BaoStock live source-audit step仍在运行；后续 forced-kill/resume smoke 尚未执行。当前不报告整条 workflow 通过。
- PR #161 已评论记录实现范围和证据边界（评论 ID `8032792906`）。


## 2026-12-24 对账 CI 最新状态

- run `51584302355`，PR #161 head `56c231219982af55a66e9ed91d9f6173a927c838`，job `159433763865`。
- 依赖安装与 focused pytest（`tests/test_collect_market_daily_breadth_sentiment_history.py` + `tests/test_reconcile_market_breadth_sessions.py`）均 SUCCESS。
- workflow 当前仍 `in_progress`：BaoStock full-universe/cross-year source audit 正在运行；forced-kill/resume smoke 与 artifact upload 尚未执行。
- 此证据只证明单测通过，不代表真实全市场覆盖；C2/C6 保持 false。


## S2 run 51584302355 完整结果

- Actions run：`51584302355`，PR #161，head SHA `56c231219982af55a66e9ed91d9f6173a927c838`，全流程 SUCCESS。
- focused pytest：`15 passed in 0.35s`，覆盖市场宽度采集器与逐交易日对账工具。
- BaoStock 源审计：全证券/指数等 9,086 条唯一代码；其中股票证券 5,569 只（在市 5,224、退市 345），无重复代码。抽样 4 个沪深证券，覆盖 2010/2018/2024 三个窗口，共 60 条真实日线。
- 该源审计不含北交所，不能证明历史退市北交所证券覆盖；尚未生成权威 universe + 交易日历驱动的全历史逐交易日 expected/observed/停牌/缺失对账，故 C2=false。
- 强杀恢复 smoke：确认持久 checkpoint 后 kill -9，再恢复成功；112 raw + 112 normalized，resumed=1，failed=0，empty_unverified=0，duplicate_primary_keys=0，恢复进程新增 81 行。
- Artifact：`17767881643`，248,721 bytes，ZIP SHA256 `d13b449625456fb6e4043d7b6f8e8e47877f59551c838e45fd69cc71066a56c0`。raw SHA256 `29574add2a2eee324040215876ecc2eb7a045aaf922e40132fdad65a12c182ab`；normalized SHA256 `89cfc3114b133fef74e952dedec640fd477ab29a26f287f83725764252423ec7`；checkpoint SHA256 `7a44ed622d86030bb8e4272b814ef8dac7f5585b8ce33eb9f1d16b2963fc2798`。
- 官方发布时间字段不存在于本次 BaoStock 日线字段；112 条情绪记录 source_public_at 均缺失，故 C6=false、strict_pit_ready=false。单日 smoke 不等于全历史覆盖，域合同仍 partial。

## 2026-12-27 CONTRACT-v2 batch audit refresh

### Fixed tier registry

| Tier | Domains | Required gate |
|---|---:|---|
| T1_CORE_FACTS | 12 | Complete historical coverage, original-source provenance, version history and strict PIT |
| T2_CORPORATE_CONTEXT | 15 | Real source, raw/normalized, stable keys/dedup, explicit status, manifest/hash and resume; incomplete coverage/time fields may be stated honestly |
| T3_MARKET_AUXILIARY | 6 | Reliable identifiable source, stable fields/units, raw/normalized, dedup, capture time, manifest/hash; no unnecessary strict PIT or full-history reconciliation |

### Latest domain-level result

- `historical_suspension_resumption` is registered as T2. Actions run **52097275418** passed unit tests, live smoke, forced-kill/cross-process resume and CONTRACT-v2 validation; artifact **17970897594**.
- This is a **T2 limited-scope pass**, not full event-history coverage. PDF text extraction yields candidates only; event-by-event confirmation remains incomplete. `source_public_at` and `known_at` remain UNKNOWN; strict PIT remains false.
- The shared fixed-registry validator in PR #177 passed collector contract tests (run **52097256319**) and the historical data audit (run **52097256210**).
- Current tiered pass count in this tracker: **T1 0/12, T2 1/15, T3 0/6**. Strict PIT passes: **0**. The main-branch source ledger remains unchanged; this audit refresh does not imply any merge, deployment, or authorization for formal full-market backfill.

### Batch execution order

1. T1 first: company products/technology/patents; customer/supplier/orders/capacity; CNINFO announcement originals and correction/version chains; financial restatements; issuer/legal-entity and security-identity histories.
2. T2 second: company/industry context, institutional/shareholder events, research visits, pledge/unlock and corporate actions; use declared coverage limitations rather than forcing irrelevant full-history or PIT gates.
3. T3 third: LHB, index weights, margin, block trades, share capital/free float and market breadth; use dependable third-party sources and keep them lightweight.

### Batch-level systemic blockers to clear

- Tracker snapshots must be refreshed from current PR artifacts; stale snapshots must not be treated as current acceptance state.
- A domain's T1/T2/T3 tier must come from the fixed registry, never from the collector manifest.
- The same validator version must be used by the shared contract tests and every domain branch; branch-local stale copies must be synchronized before acceptance.
- A green unit-test workflow is not a data-domain pass. Domain acceptance must cite the live source run and its artifact, plus the tier-specific required checks.
- Candidate announcements, PDF extraction hits and issuer-context matches must not be promoted to confirmed business facts without record-level evidence review.
- T2/T3 UNKNOWN publication/known-at timestamps are acceptable only when explicit; they never become strict PIT evidence.
## 2026-12-27 T1 CNINFO collector batch review

Two shared source-layer defects were found and corrected across the existing T1 collector branches:

- **Exchange routing:** the operating-evidence and security-lifecycle collectors had routed all three markets through the Shenzhen `column=szse` parameter and passed the market in `plate`. They now use the CNINFO exchange-specific columns `szse`, `sse`, and `bjse`, with an empty plate field.
- **False pagination completion:** the operating-evidence collector treated a short page as end-of-history and could mark a task complete while CNINFO still reported later pages. It now requires the declared last page or an actual empty terminal page; hitting the per-run page cap leaves `partial_pages_pending`.

Verification:
- PR #162 operating-evidence tests: Actions run **52099419522**, **8 passed**.
- PR #166 security-lifecycle tests: Actions run **52099425699**, **6 passed**.

These are code/test fixes only. They do not turn candidate announcements into verified company facts and do not pass any T1 domain. Full-history reconciliation, normalized fact extraction, issuer/entity resolution, first-public/known-at timestamps, strict PIT and forced-kill cross-run evidence remain outstanding.



## 2026-12-27 T1 checkpoint batch hardening

Two CNINFO collector families were found to persist task state only after the task ended. A runner interruption mid-task could therefore repeat earlier pages. Both families now persist an append-only page checkpoint with completed_pages after each page, flush and fsync candidate rows before the checkpoint, and resume from the first uncompleted page.

| PR | Domains covered | Verification | Remaining boundary |
|---|---|---|---|
| #162 | 产品/技术/专利；客户/供应商/订单；产能/量产/良率 | run 52100077713 PASS; simulated interruption after page 1, then restart without duplicate rows | Not literal OS SIGKILL; no full-history, fact verification, issuer resolution or strict PIT acceptance |
| #166 | 法律主体/控制权/资产；上市/退市/更名；证券身份映射；ST/风险警示 | run 52100167762 PASS; simulated interruption after page 1, then restart without duplicate rows | Page 1 is queried again only for total-page metadata; no full-history, legal-event verification or strict PIT acceptance |

This improves the shared collector reliability layer; it does not change any of the six T1 domains to contract PASS. No full-market backfill was started.


## 2026-12-27 CNINFO correction/restatement PDF extraction

- PR #163 now extracts page-separated text from original CNINFO PDFs and preserves the original PDF SHA-256, byte count, text SHA-256, page count, and extraction state (`extracted` / `no_text` / `failed`).
- Candidate records explicitly remain `unlinked_candidate`; `corrects_announcement_id` and `supersedes_announcement_id` remain null until source evidence links the versions. Similar titles are not treated as proof.
- Raw page payloads, candidate JSONL, PDF/text artifacts and task checkpoints are flushed and fsync'd before progress advances.
- Unit tests: run 52101487464 PASS. Bounded live CNINFO smoke: run 52101487468 PASS; Shanghai 更正公告, 2026-12-26, page size 1 returned one candidate.
- This does not pass either T1 domain. Original/corrected filing linkage, issuer/report-period resolution, full-text/value comparison, complete historical coverage and verified first_public_at/known_at remain outstanding; strict PIT remains false.


## 2026-12-27 Cross-collector retry, raw-page and coverage hardening

A second horizontal review found defects shared by the company-operating and security-lifecycle collectors:

- A PDF download or malformed candidate row could fail while its page was still checkpointed as completed. The failed page is now left pending and retried; already persisted candidates are deduplicated.
- Short pages are not terminal when CNINFO reports additional pages. The lifecycle collector now requires a declared page boundary or an actual empty terminal page; unknown totalpages cannot be inferred as a one-page result.
- CLI execution now returns nonzero for failed, running or partial_pages_pending tasks; a green command exit can no longer conceal an incomplete page window.
- Both collectors preserve each raw CNINFO page payload in a separate JSONL file, fsync each record, and publish a separate raw-page SHA-256 in the manifest. PDF/text artifacts and checkpoints are also durable.
- Query-window completion is explicitly separated from domain coverage. coverage_complete remains false for keyword-discovery collectors.

Latest verification:
- PR #162 run **52103300702 PASS** after the raw-page JSONL newline serialization defect was found in CI and fixed. The test suite covers raw-page snapshots, durable writes, PDF retry, pagination and fail-closed coverage.
- PR #166 run **52103308944 PASS**. The test suite covers raw-page snapshots, PDF failure retry, checkpoint resume and short-page/totalpages handling.
- PR #162 and #166 remain Draft and unmerged. These are mocked regression tests, not full-history acquisition or factual verification. No T1 domain passes; strict PIT remains false; no formal full-market batch collection is authorized.


## 2026-12-28 CNINFO完成任务产物完整性批量修复（续）

将PR #188发现的“完成checkpoint未绑定全部持久化产物”问题继续横向扩展：

- **PR #190（更正公告/财报重述候选）**：raw页快照新增page_size；完成任务必须逐页匹配raw快照，并确保每个公告ID对应JSONL记录；恢复时核验PDF SHA-256及已抽取文本SHA-256。无效记录原子剔除，失效完成任务从第一页重采。新增删除已完成JSONL行的恢复回归测试。
- **PR #191（法律主体/证券生命周期/控制权候选）**：raw页快照新增page_size；完成任务逐页核验raw快照和公告JSONL行；恢复时校验PDF SHA-256，失效记录原子剔除，失效完成任务从第一页重采。新增删除已完成JSONL行的恢复回归测试。

截至本次记录，PR #190 pytest与PR #191 pytest均处于GitHub Actions运行中；PR #190 bounded CNINFO live smoke已成功。测试未完成前不计入通过。PR #190/#191均为Draft、未合并。

此修复只覆盖CNINFO候选采集产物的可恢复性；更正版本链、主体法律事件事实、全历史覆盖、首次公开时间和严格PIT仍未证明。T1合同通过数不变，禁止以这两个PR的局部测试宣称域通过。

## 2026-12-29 批量可靠性修复刷新（非域验收）

本轮在既有采集器分支中修复并验证了两类共性问题，证据同步到配套 JSON tracker：

- PR #188（产品/技术/专利、客户/供应商/订单/产能等5个关联数据域）：修复损坏 PDF 对应行被清理后，JSONL 修复写入使用字面量 `\\n` 而非真实换行的问题。最新 HEAD `f54acd62dfecd3facadb5f5c45cd58cd3feb9d6d`，Actions Run `52447106264` PASS。
- PR #191（法律主体、上市退市更名、证券代码映射、ST风险状态4个关联数据域）：修复同类 JSONL 换行问题。最新 HEAD `04f6ae229aab184edf366e53a19dd354a04bcbf4`，Actions Run `52447112007` PASS。
- PR #190/#189（公告更正与财报重述2个数据域）：修复 page_size 变更回归测试错误地排除了用于证明分页结束的 terminal-page 查询。最新 HEAD `d635060c797772b8d2b4d41c1ee4242dc5295ed9`，Actions Run `52447187825` PASS；同提交 bounded CNINFO live smoke Run `52447187774` PASS。
- PR #186 前十大股东：Run `52445792068` PASS；PR #187 机构基金持仓：Run `52445799546` PASS。两者新增源记录哈希与任务输出哈希绑定，阻止同样本行数但内容损坏被 checkpoint 误判为完成。

上述均为采集器可靠性/回归测试修复，不提升任何数据域的合同状态；候选数据仍不是核实后的公司事实。全历史覆盖、事实核验、PIT、真实跨运行强制中断恢复及各域合同验收仍按原边界处理。PR 均保持未合并，main 与生产环境未改动。

## 2026-12-29 CNINFO 原始公告PDF归档完整性修复（PR #147）

复核发现：采集器启动时原先仅从manifest.records建立已下载announcementId集合，没有先检查对应PDF是否仍存在、是否保持原始SHA-256及PDF签名。因此，PDF文件丢失或内容损坏但manifest/checkpoint仍在时，采集器可能跳过该公告并错误信任旧归档记录。

修复：启动时逐条验证历史归档记录的announcementId、相对路径边界、文件可读性、`%PDF`签名和SHA-256。任何失效记录从可信记录集合中剔除；所有相关查询窗口回到第1页重扫；有效PDF继续去重跳过；失效公告建立可重试错误键，成功重新下载后清除。

回归测试覆盖：有效/缺失/损坏PDF、路径越界、缺少announcementId。Actions Run `52453515904` PASS，15 tests；功能代码提交 `75e08c93c7813fb8a43c7f9803b57e7e90f25a2e`。后续仅工作流注释有更新，不改变已测试功能代码。

验收边界：这是归档完整性和恢复可靠性修复，不代表公告全历史覆盖、T1严格PIT或该域合同通过。
