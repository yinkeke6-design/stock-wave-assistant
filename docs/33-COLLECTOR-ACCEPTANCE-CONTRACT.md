# 33项数据域分级验收契约（CONTRACT-v2）

## 原则

龙行天下是上市公司研究系统。公司经营、成长、公告和财务事实是主线；行情、资金、宽度和情绪是辅助信息。33个数据域不再一刀切使用同一套“全历史 + 严格PIT + 官方逐日对账”门槛。

每个数据域按固定注册表归入T1/T2/T3。采集器仍必须真实运行、保留原始响应、规范化、去重、记录来源和采集时间；不同层级只在覆盖深度、PIT精度和恢复证明上采用与研究价值相匹配的要求。validator根据dataset_id查固定注册表，manifest不能自行降低等级。

## 固定33域分级

### T1_CORE_FACTS — 核心公司事实（严格）

以下12域必须有可追溯的原始证据、版本历史、可靠披露时间和严格PIT；不能以抓取时间代替首次公开时间。

- company_products_technology_patents
- customers_suppliers_orders_capacity_yield
- announcement_fulltext_pdf_archive
- announcement_correction_version_history
- company_product_patent_certification_history
- company_customer_supplier_order_history
- production_capacity_mass_production_yield_history
- policy_news_original_source_archive
- financial_statement_restatement_versions
- issuer_legal_entity_control_asset_history
- security_listing_delisting_name_change_history
- security_identifier_crosswalk_history

T1要求：真实来源及授权依赖；完整证券/日期覆盖证据；分页或完整dump证明；跨运行checkpoint和强制中断恢复；raw+normalized；稳定主键与零重复；report_period、source_public_at、known_at、captured_at分离；source_public_at/known_at须能绑定原始来源证据；更正、重述和历史版本不得覆盖旧记录。无法证明披露时间或历史版本的记录不得进入严格PIT事实层。

### T2_CORPORATE_CONTEXT — 公司与产业上下文（适度）

以下15域要求来源可追溯、数据可复核、采集状态诚实、原始和规范化分层、去重及断点恢复；对第三方源不强制虚构首次公开时间，也不强制逐日交易所交叉对账。

- shareholders_institutions_funds
- industry_supply_demand_profit_chain
- historical_suspension_resumption
- historical_price_limit_rules
- historical_st_board_rules
- shareholder_top10_and_control_changes
- institutional_fund_holdings
- research_visits_history
- pledge_reduction_unlocks_history
- industry_price_inventory_capacity_history
- industry_supply_demand_profit_pool_history
- corporate_action_event_history
- security_board_st_risk_status_history
- macro_industry_market_time_series
- insider_management_share_trade_history

T2要求：明确真实数据源；原始响应和规范化数据分开保存；有稳定业务主键和跨窗口去重；日期字段只能来自来源明确字段，不能用查询日期代替事件日期；记录observed_at/captured_at；checkpoint、重试、空响应/失败区分；manifest包含来源、查询范围、数量、哈希和限制。source_public_at/known_at可为UNKNOWN，但必须显式写明原因和timestamp_limitations。覆盖不完整可以作为辅助数据使用，但必须在coverage.limitations说明，不能宣称全历史通过。

例如historical_suspension_resumption：第三方停复牌候选表可作为市场状态辅助信息；公告仍以巨潮资讯为主源。没有可靠首次披露时间时不强求严格PIT，不要求逐日行情对账；不完整历史窗口不得包装成完整停复牌台账。

### T3_MARKET_AUXILIARY — 行情与市场辅助（宽松）

以下6域用于辅助观察和统计，不得取代公司经营事实，也不得拖慢核心公司数据建设。

- lhb_institutional_trading_history
- historical_index_constituents_weights
- margin_financing_short_selling_history
- block_trade_history
- share_capital_free_float_history
- market_daily_breadth_turnover_sentiment_history

T3要求：来源可识别；字段和单位稳定；原始/规范化数据分层；主键去重；采集时间、更新频率、数据范围、异常值和缺失状态可见；manifest和哈希可复核。可采用可靠第三方数据源，不要求严格首次公开PIT、完整全市场全历史或逐日官方多源对账。衍生指标必须记录计算时间和输入数据范围，不得伪造官方发布时间。对于长周期批量任务仍应提供checkpoint；短周期轻量feed可用运行级恢复方式。

## 各层共用底线

| 条款 | T1 | T2 | T3 |
|---|---|---|---|
| C1真实采集器与真实来源 | 必须 | 必须 | 必须 |
| C2全历史与证券宇宙完整证明 | 必须 | 不强制；明确覆盖限制 | 不强制；明确更新范围 |
| C3成功/空/失败/部分状态区分 | 必须 | 必须 | 必须 |
| C4原始与规范化分层、稳定主键、去重 | 必须 | 必须 | 必须 |
| C5manifest、来源、参数、哈希 | 必须 | 必须 | 必须 |
| C6严格PIT与原始披露时间证据 | 必须 | 不强制；UNKNOWN必须说明 | 不强制；保留observed_at/captured_at |
| C7单测与真实接口验证 | 必须 | 必须 | 必须 |
| 强制kill跨运行恢复证明 | 必须 | 必须 | 视任务周期；轻量feed可免强杀证明 |

## Manifest通用字段

- dataset_id、acceptance_tier、run_id、collector_entrypoint、created_at、collector_commit_sha（生成该artifact的精确40位Git提交SHA）。
- source、parameters、time_window、tasks、counts。
- files.raw、files.normalized及SHA-256；primary_key_fields。
- coverage：T1须complete=true并提供逐证券/日期单元对账证据；T2/T3允许complete=false，但必须提供非空limitations，不能误报覆盖完整。
- pagination/checkpoint：T1/T2须提供跨运行恢复证明；T3按任务周期设置。
- strict_pit_ready：仅T1在证据完整时可为true；T2/T3必须为false。
- T2的timestamp_limitations说明来源缺失的披露时间字段；UNKNOWN不得被静默填充。
- 衍生指标需记录计算时间、输入数据范围和计算版本。

## 验收器行为

只读本地artifact，不发起数据采集。对dataset_id查固定等级，不允许manifest降级：
- T1：全历史覆盖、严格PIT、原始披露证据和强制恢复全部阻断式检查；每个引用的GitHub Actions run还必须与collector_commit_sha完全同提交，不能拿同仓库其他提交的成功run充数。
- T2：检查真实来源、原始/规范化、主键去重、状态、哈希、checkpoint/恢复；允许已声明的覆盖与时间戳限制。T2/T3引用的Actions run也必须绑定collector_commit_sha。
- T3：检查来源、规范化、主键去重、采集时间、状态、哈希；不要求严格PIT和全历史覆盖。

验收器PASS只代表对应层级的采集器证据达到该层要求，不代表33域全部完成，不代表数据可以用于实盘，不代表允许合并main或部署生产。

## 项目安全门禁

- 33域必须逐项标记所属层级及验收状态，不能用一个域的样本替代其他域。
- T1核心事实优先攻关，T2按研究价值补齐，T3采用可维护的实用数据源。
- 未经用户明确授权，不合并main、不生产部署。
- 未经用户明确调整采集阶段门禁，不启动正式全市场全历史批量回补。
- 策略实盘批准仍由独立回测、PIT、成本、滑点、退市、涨跌停和样本外门禁决定；任何采集器PASS都不能替代策略审批。

## 33域统一汇总器与产物目录约定

统一汇总器入口：`python scripts/aggregate_collector_acceptance.py <artifact-root>`。

每个域的真实采集运行应将自己的验收产物放在独立目录，目录内包含 `manifest.json` 及manifest引用的raw、normalized和证据文件；推荐目录结构为：

```text
<artifact-root>/
  <dataset_id>/
    manifest.json
    raw.jsonl
    normalized.jsonl
    evidence/
```

汇总器按manifest中的dataset_id归入固定33域注册表，并逐域调用现有只读validator。规则为：
- 找不到manifest：`NOT_RUN`，绝不视为PASS。
- 单个manifest校验失败：`BLOCKED`。
- 同一dataset_id出现多个manifest：`BLOCKED`，不擅自挑选“最好”的一次运行。
- 未注册或无法读取的manifest：额外列为`BLOCKED`。
- 只有33个注册域全部各有唯一manifest且逐个validator PASS，汇总结果才允许`all_registered_domains_pass=true`。

本汇总器只汇总传入目录中的产物，不会自动下载其他Actions运行的artifact，也不会触发采集。生产验收必须先由采集工作流将完整artifact bundle下载/汇集到同一目录，再运行汇总器；使用`--skip-github-run-verification`仅限离线开发诊断，不能作为正式验收依据。

## historical_suspension_resumption 实测证据（2026-12-28）

- 采集提交：`79168a94490ac16052b666fe035bc6ca09fcc079`；GitHub Actions run `52282906832`（push，SUCCESS）。
- 实际接口：Eastmoney `RPT_CUSTOM_SUSPEND_DATA_INTERFACE`；窗口 `2024-01-01` 至 `2024-01-31`，31/31日完成，原始行 30,190，规范化新增 978，失败 0，重复主键 0。
- artifact：`suspension-resumption-checkpoint`（ID `18045410998`）；ZIP SHA-256 `99f02c1e18e8a6b0bd52c2bf9e949171330937f9a64c059993a58aaaa6121c0b`。manifest SHA-256 `038f9a696103b40c3616ddcbb3b0ff7bc73f91fe93d7b62014adb52d67584e7e`；raw `872a7983225b6fe4eb26287c728d77ea4390e6d78ce38339a1dfb7058083cb24`；normalized `6893dd7d0ca13d413a483c7cde3c97c043e3e4bcac5e1477fa1ac9b4782409c3`；checkpoint `f1aad9442098d02434e3a6596a098a100eed56066e576ee7a392af9412833e0b`。
- C7：PASS（真实接口已执行并成功返回数据；同一 run/commit 绑定，4项采集单测通过）。
- C2：BLOCKED（本次恢复步骤未找到此前run的checkpoint，采集摘要明确 `resumed_from_checkpoint=false`；仅证明生成checkpoint，尚未证明跨运行恢复或强制中断恢复）。不得把本次31日首轮采集当作恢复验收。
- 覆盖与PIT：`coverage.complete=false`；来源不是交易所公告档案，首次披露时间/known_at为UNKNOWN，`strict_pit_ready=false`。仅限第三方市场状态辅助数据，不得宣称全历史完整或严格PIT通过。
- 当前结论：该域真实采集及artifact可复核；C2未通过，域验收未PASS，继续锁定本域。
