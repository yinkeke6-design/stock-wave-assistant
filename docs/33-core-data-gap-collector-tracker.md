# 33 core data gaps — collector progress tracker

Updated 2026-12-24 from the core-data ledger, inspected real artifacts and latest collector changes. This tracker maps every original `not_implemented` dataset ID to an implementation/evidence PR; it is not a completion certificate. This tracker maps every original `not_implemented` dataset ID to an implementation/evidence PR. It is not a completion certificate.

| # | Ledger dataset ID | Collector PR | Current evidence | Remaining boundary |
|---:|---|---|---|---|
| 1 | `shareholders_institutions_funds` | PR #156; PR #158 | collector + sample | 机构持仓季度接口及单证券前十大股东样本；未全市场回补 |
| 2 | `company_products_technology_patents` | PR #162 | partial candidate acquisition + resumable collector verified | 173条候选/171 PDF；23/45任务有候选、22项empty_unverified；事实核验未完成 |
| 3 | `customers_suppliers_orders_capacity_yield` | PR #162 | partial candidate acquisition + resumable collector verified | 173条候选；需全文结构化核验，非已验证订单/产能事实 |
| 4 | `industry_supply_demand_profit_chain` | PR #165 | partial real data | 624条现货基差/仓单/商品现货样本；利润池与完整供需未覆盖 |
| 5 | `historical_suspension_resumption` | PR #152 | collector + tests | AkShare停复牌事件候选；全历史及交易所核验未完成 |
| 6 | `historical_price_limit_rules` | PR #167 | credential blocked | Tushare stk_limit因缺TUSHARE_TOKEN未请求；规则手册/全历史未验收 |
| 7 | `historical_st_board_rules` | PR #167; PR #166 | partial real sample | BaoStock 已采集3只样本证券的日ST状态；完整证券宇宙及规则有效期未验收 |
| 8 | `announcement_fulltext_pdf_archive` | PR #147; PR #142 | partial implementation | CNINFO PDF归档路径与分页；完整历史归档未验收 |
| 9 | `announcement_correction_version_history` | PR #163 | partial candidate acquisition + resumable collector verified | 209条候选/207 PDF；24任务中16项有候选、8项empty_unverified；原版本链未关联 |
| 10 | `shareholder_top10_and_control_changes` | PR #158; PR #166 | partial candidate | 单证券单季度前十大股东样本；控制权变更候选公告 |
| 11 | `institutional_fund_holdings` | PR #156 | collector + tests | 季度机构持仓接口；全市场季度历史真实采集待核验 |
| 12 | `research_visits_history` | PR #157 | real sample | 21,173条/4,718证券；实际仅约一年覆盖 |
| 13 | `pledge_reduction_unlocks_history` | PR #159; PR #171 | bounded resumable collector implemented; regression tests passed; live collection pending | 旧运行51373857119取消；artifact保留183页质押checkpoint但最终JSONL为空。PR #171已加每feed每轮20页上限、Actions缓存续采、追加去重和部分页落盘；最新测试51382066389通过，真实产物待核验；旧解禁样本29,122条，质押快照非PIT历史 |
| 14 | `lhb_institutional_trading_history` | PR #151 | collector + tests | 龙虎榜机构交易采集器；完整历史真实覆盖未验收 |
| 15 | `company_product_patent_certification_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集50条公告候选；非专利登记数据，需事实核验 |
| 16 | `company_customer_supplier_order_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集92条公告候选；不等于完整订单台账 |
| 17 | `production_capacity_mass_production_yield_history` | PR #162 | partial candidate acquisition + resumable collector verified | 已采集31条公告候选；尚未结构化量化产能、量产、良率 |
| 18 | `industry_price_inventory_capacity_history` | PR #165 | partial real data | 现货价格/基差/上期所仓单；产能利用率与行业全覆盖缺失 |
| 19 | `industry_supply_demand_profit_pool_history` | PR #165 | partial real data | 部分价格和仓单样本；供需平衡与利润池尚未建立 |
| 20 | `policy_news_original_source_archive` | PR #154 | collector + tests | 官方RSS/Atom来源归档；全政策来源覆盖未验收 |
| 21 | `financial_statement_restatement_versions` | PR #163 | partial candidate acquisition + resumable collector verified | 已采集15条重述候选；原报告、报告期、更正值和首次披露时点未关联 |
| 22 | `corporate_action_event_history` | PR #145 | small sample | 3证券/2024–2026样本；不是全市场全历史 |
| 23 | `issuer_legal_entity_control_asset_history` | PR #166 | cross-run checkpoint cache added; broad-history run queued; historical artifact not yet accepted | 旧artifact 2026-12-01至23窗口，54任务、33有候选/21 empty_unverified、740条按任务候选统计、685 PDF；仅4任务多页。已加Actions跨运行checkpoint缓存，宽历史运行待验，法律主体/控制权有效区间未核验。 |
| 24 | `security_listing_delisting_name_change_history` | PR #166 | cross-run checkpoint cache added; broad-history run queued; historical artifact not yet accepted | 旧artifact仅2026-12-01至23，54任务的同一采集结果；跨运行缓存已加，宽历史运行待验，上市/退市/更名有效日期需交易所对账。 |
| 25 | `security_identifier_crosswalk_history` | PR #166 | cross-run checkpoint cache added; broad-history run queued; historical artifact not yet accepted | 旧artifact仅近期窗口候选；跨运行缓存已加，宽历史运行待验，代码映射和法律主体连续性未确认。 |
| 26 | `security_board_st_risk_status_history` | PR #166; PR #167 | cross-run checkpoint cache added; broad-history run queued; historical artifact not yet accepted | 旧artifact仅近期窗口候选；跨运行缓存已加，宽历史运行待验，ST状态起止区间和板块规则仍需官方核验。 |
| 27 | `macro_industry_market_time_series` | PR #164; PR #165 | partial real data | 宏观788条 + 商品624条；行业/市场序列和修订时点未齐 |
| 28 | `historical_index_constituents_weights` | PR #160 | real sample | 4指数3,700条快照；历史生效日与全指数覆盖缺失 |
| 29 | `margin_financing_short_selling_history` | PR #149 | collector + tests | 融资融券采集器；全历史、北交所和证券出借范围未验收 |
| 30 | `block_trade_history` | PR #150 | collector + tests | 大宗交易采集器；完整历史覆盖未验收 |
| 31 | `share_capital_free_float_history` | PR #153 | collector + tests | 股本流通股历史采集器；字段映射与全市场覆盖待验收 |
| 32 | `insider_management_share_trade_history` | PR #155 | collector + tests | 高管/股东增减持两类接口；公告原文及首次披露时点待验收 |
| 33 | `market_daily_breadth_turnover_sentiment_history` | PR #161 | real sample | 113条单日情绪代理记录；不等于全市场涨跌家数和总成交额历史 |

## Global acceptance gate

- None of these draft PRs is counted as merged into `main`.
- A collector/test pass is not the same as successful source acquisition.
- Candidate announcement rows are not verified business facts.
- Missing responses are not interpreted as zero events.
- `report_period`, source publication time, `known_at` and `captured_at` remain separate.
- Full historical universe/date coverage, source reconciliation, corrections and PIT are still required.
- Live strategy approval remains false until every required data domain and strategy gate passes.


## CONTRACT-v1 audit — Wave A (2026-12-24)

Boolean columns mean implementation/evidence is present for the stated contract item; a `false` is a hard failure, not a soft warning. None of these rows is CONTRACT-v1 complete.

| dataset_id / dependency | C1 | C2 | C3 | C4 | C5 | C6 | C7 | contract_status | last_run_id | artifact | blocker |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|
| `exchange_trading_calendar` (PR #137 dependency) | 是 | 否 | 否 | 否 | 否 | 否 | 否 | partial | UNKNOWN | UNKNOWN | BaoStock单文件快照；无续采/状态化失败/双层落盘/合同manifest/PIT/恢复测试。 |
| `historical_suspension_resumption` (#5, PR #152) | 是 | 否 | 是 | 是 | 是 | 是 | 否 | partial | 51390609759 | 无 | C2 blocked:source_capability（stock_tfp_em无page/cursor；多年份抽样代码已加但无真实样本证据，不能证明全历史）；C7 blocked:live_execution_evidence（该run 5 tests passed，但live_smoke skipped；无raw live artifact、无真实resume manifest；新push workflow无run记录）。PIT公开时间/known_at=UNKNOWN。 |
| `historical_price_limit_rules` (#6, PR #167) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | blocked | 51343134271 (仅ST支路样本) | historical-price-limit-st-rules / 17667001600 | TUSHARE_TOKEN缺失，价格限制源未请求；合同级manifest/PIT/恢复证据缺失。 |
| `historical_st_board_rules` (#7, PR #167/#166) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | partial | 51343134271 | historical-price-limit-st-rules / 17667001600 | 仅3证券ST样本；历史证券宇宙、规则有效区间、PIT和恢复实测缺失。 |
| `issuer_legal_entity_control_asset_history` (#23, PR #166) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | partial | 51376059378 (旧窗口) | 17680454639 (旧窗口) | 54任务中21 empty_unverified；仅2026-12-01至23窗口；法律主体/控制权/资产交割未核实；issuer_id保持UNRESOLVED。 |
| `security_listing_delisting_name_change_history` (#24, PR #166/#148) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | partial | 51376059378 (旧窗口) | 17680454639 (旧窗口) | 旧artifact仅近期窗口；跨run续采已编码但无合同级完整raw/normalized哈希、PIT与恢复验收。 |
| `security_identifier_crosswalk_history` (#25, PR #166) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | partial | 51376059378 (旧窗口) | 17680454639 (旧窗口) | 公告候选不构成已验证crosswalk；无交易所/法律主体证据链，PIT和恢复验收缺失。 |
| `security_board_st_risk_status_history` (#26, PR #166/#167) | 是 | 是 | 是 | 是 | 否 | 否 | 否 | partial | 51376059378 (旧窗口) | 17680454639 (旧窗口) | 候选公告+3证券ST样本；ST状态区间/规则版本/完整证券历史宇宙未验证，PIT和恢复验收缺失。 |

**Wave A decision:** #5 is selected as the single implementation target because its current collector lacks cross-run checkpointing and the raw/normalized + contract-manifest layers. Calendar PR #137 is only a provider snapshot and is not CONTRACT-v1 complete; it remains a dependency blocker for authoritative trade-date enumeration. No formal batch acquisition is authorized.

## CONTRACT-v1 columns for all 33 domains

The JSON tracker now carries `contract.C1..C7`, `contract.contract_status`, `contract.last_run_id`, `contract.artifact`, and `contract.blocker` for every domain. Unreviewed domains are explicitly all-false / `not_started`; no inherited PR/test claim is promoted to a contract pass.
