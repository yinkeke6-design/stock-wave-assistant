# LINKAGE-DATA-DICTIONARY-001：联动研究数据字典

版本：v1.0  
状态：规范草案，供后续数据接入与代码实现  
原则：原始记录不可覆盖；时间、来源、版本可追溯；缺失有原因码；所有衍生字段可回溯。

## 1. 全局约定

### 1.1 命名与格式

- 字段名使用 snake_case；日期时间统一 ISO-8601，存储UTC时间，同时保留 source_timezone；展示时转换为北京时间。
- 日期与时间不得混用。只有日期的来源，精度标记为 DATE_ONLY，不伪造具体时刻。
- 金额保存原始数值、原始币种/单位和标准化数值/单位；百分比统一保存数值比例，并保留原始文本。
- 证券代码保存交易所前缀或独立 exchange 字段，不能仅凭六位代码跨市场匹配。
- 所有表含 record_id、created_at、updated_at、ingest_batch_id、source_id（适用时）、schema_version。
- 原始文本/原始响应保留 content_hash；重复判断不得仅依赖标题。

### 1.2 时间语义

| 字段 | 含义 | 使用规则 |
|---|---|---|
| occurred_at | 事实发生时间 | 可能早于公开时间；不能据此提前使用 |
| first_public_at | 首次公开可得时间 | PIT主时间门槛 |
| source_published_at | 当前来源页面发布时间 | 不必然等于首次公开时间 |
| captured_at | 系统抓取时间 | 证明系统何时实际取得 |
| revised_at | 更正/修订时间 | 新版本另存，不覆盖旧版本 |
| known_at | 研究系统可用时间 | 严格回测不得早于 first_public_at 与 captured_at 中较晚者 |
| valid_from/to | 事实/关系适用区间 | 描述业务、行业、身份关系有效期 |

若 first_public_at 缺失或不可靠，标记 TIME_UNCERTAIN；不得进入严格PIT主样本。只有日期无时分秒时，按来源所在时区的保守可得时点处理；盘后/非交易时段发布的信息最早进入下一可交易时点。

### 1.3 数据状态码

- AVAILABLE：字段/记录完整且可用于当前研究目的。
- PARTIAL：部分字段缺失，但可用于明确标注的有限分析。
- NOT_COVERED：来源或历史期间没有覆盖。
- FETCH_FAILED：应有数据但抓取失败。
- TIME_UNCERTAIN：首次公开时间无法可靠确认。
- VERSION_UNAVAILABLE：历史版本/更正记录不可得。
- DATA_INSUFFICIENT：证据或字段不足以支持当前判断。
- NOT_APPLICABLE：该字段对该记录不适用。

不得把缺失值填0后当成真实观测；缺失原因与数值分开存储。

## 2. 核心实体表

### 2.1 security_master（证券主表）

| 字段 | 类型 | 必需 | 说明 |
|---|---|---:|---|
| security_id | string | 是 | 内部稳定ID，不随简称变化 |
| exchange | enum | 是 | SSE/SZSE/BSE/OTHER |
| ticker | string | 是 | 交易所证券代码 |
| security_type | enum | 是 | 普通股、ETF等 |
| name | string | 是 | 当前/该版本证券简称 |
| name_valid_from/to | datetime | 否 | 名称有效期 |
| list_date | date | 是 | 上市日期 |
| delist_date | date | 否 | 退市日期 |
| status | enum | 是 | LISTED/SUSPENDED/DELISTED等 |
| status_as_of | datetime | 是 | 状态观测时点 |
| is_st | boolean/null | 否 | 历史ST状态，必须带有效期 |
| source_id | string | 是 | 来源 |

历史名称、ST状态、上市状态应以区间或版本保存，不能用当前状态覆盖历史。

### 2.2 source_registry（来源注册表）

字段：source_id、publisher_name、publisher_type、source_tier、canonical_domain、source_url、access_method、license_note、coverage_start/end、published_timezone、timestamp_precision、reliability_note、active_status。

来源等级：
- A：交易所、政府部门、上市公司法定披露、监管机构原文。
- B：政府/行业权威机构原始资料、可核验的正式产业数据。
- C：可信财经媒体、研究机构二次整理。
- D：论坛、自媒体、无法核验转载。

主分析以A/B为核心；C仅做辅助/敏感性分析；D不得作为主预测特征。来源等级是来源属性，不代表每条内容天然正确。

## 3. 事件与关联表

### 3.1 raw_event（原始事件）

字段：
- event_id：稳定事件ID。
- event_type：POLICY、REGULATION、TENDER、ORDER、PRODUCT、PRICE_CHANGE、EARNINGS、FINANCIAL_REPORT、BUYBACK、INSIDER_SELL、MNA、LITIGATION、PENALTY、INDUSTRY_SUPPLY_DEMAND、OTHER。
- event_title、event_summary、raw_text、content_hash。
- occurred_at、first_public_at、source_published_at、captured_at、revised_at。
- time_precision、source_timezone、known_at。
- sentiment_label：POSITIVE/NEGATIVE/NEUTRAL/MIXED/UNKNOWN；必须允许UNKNOWN。
- materiality：仅在有预定义客观规则时填写，不能凭模型情绪打分。
- evidence_tier、source_id、source_url。
- version_id、supersedes_event_version_id。
- data_status、missing_reason。

同一事件的转载/更新不得被误算成多个独立催化。原始来源记录可多条，规范化事件可关联多个来源。

### 3.2 event_source（事件来源关联）

字段：event_id、source_id、source_url、source_published_at、captured_at、content_hash、is_original_source、source_tier、verification_status。

用于保留同一事件多个来源及原文链路。

### 3.3 event_entity（事件涉及实体）

字段：event_id、entity_id、entity_type（SECURITY/COMPANY/GOVERNMENT/INDUSTRY/PRODUCT/PROJECT）、entity_role（ISSUER/BUYER/SUPPLIER/BENEFICIARY/REGULATOR/MENTIONED等）、evidence_quote、mapping_method、confidence_band、valid_from/to。

### 3.4 security_event_link（事件—证券关联）

字段：
- link_id、event_id、security_id。
- relation_type：DIRECT_ISSUER、CONTRACT_PARTY、SUBSIDIARY、PRODUCT_EXPOSURE、SUPPLY_CHAIN、INDUSTRY_EXPOSURE、THEME_ONLY、NEGATIVE_EXPOSURE、UNCLEAR。
- relation_evidence：原文片段/公告依据/业务依据。
- business_segment：涉及公司业务或分部。
- transmission_channel：订单、收入、成本、价格、产能、资本开支、政策资格、融资、风险等。
- exposure_direction：POSITIVE/NEGATIVE/MIXED/UNKNOWN。
- exposure_quantification：金额/比例/数量（可核验时）。
- link_method：EXPLICIT_CODE、EXPLICIT_NAME、SUBSIDIARY_MAPPING、MANUAL_REVIEW、ENTITY_RESOLUTION、KEYWORD_CANDIDATE。
- review_status：VERIFIED/NEEDS_REVIEW/REJECTED。
- first_known_at、valid_from/to、evidence_tier、data_status。

仅有行业关键词命中时，relation_type最多为THEME_ONLY，review_status不得为VERIFIED。

## 4. 基本面与产业表

### 4.1 financial_pit（点时财务指标）

主键建议：security_id + metric_code + period_end + version_id。

字段：security_id、metric_code、metric_value、unit、currency、period_start/end、report_type、first_public_at、captured_at、known_at、version_id、revision_flag、source_id、source_url、consolidation_scope、accounting_basis、data_status。

metric_code标准词典至少包括：
REVENUE、NET_PROFIT、NET_PROFIT_EXCL_NONRECURRING、GROSS_MARGIN、NET_MARGIN、OPERATING_CASH_FLOW、ACCOUNTS_RECEIVABLE、INVENTORY、CONTRACT_LIABILITIES、CAPEX、ASSET_LIABILITY_RATIO、ROE、EPS、OPERATING_REVENUE_BY_SEGMENT。

同比/环比增长率应作为衍生字段，保存计算代码版本、分母和可用历史数据。不得将报告期末日期当成公开日期。

### 4.2 industry_observation（产业观测）

字段：industry_id、indicator_code、value、unit、observation_period_start/end、published_at、first_public_at、captured_at、known_at、source_id、source_url、revision_id、coverage_note、data_status。

指标可包括价格、库存、产量、开工率、产能、招标量、出口量、供需差等。必须记录统计口径、样本范围和频率。

### 4.3 security_industry_pit（历史行业归属）

字段：security_id、industry_standard、industry_code、industry_name、valid_from/to、known_at、source_id、mapping_version。不得将当前行业分类回填到全部历史年份。

## 5. 行情、市场与观察池表

### 5.1 security_daily

字段：security_id、trade_date、open/high/low/close/preclose、volume、amount、turnover_rate、adjustment_factor、tradestatus、is_st、limit_up/down_price（可得时）、suspension_flag、source_id、data_status。

同时保存原始未复权行情和复权因子版本。价格信号、成交模拟必须声明复权口径；交易可成交性使用实际交易价格和状态。

### 5.2 market_daily

字段：trade_date、index_id、index_return、advance_count、decline_count、limit_up_count、limit_down_count、market_amount、volatility_regime、breadth_metrics、source_id、data_status。

### 5.3 watchlist_snapshot

字段：snapshot_date、security_id、first_entry_date、watch_reason_codes、stage、stage_since、priority_tier、rule_version、feature_snapshot_id、positive_evidence_count、negative_evidence_count、missing_domain_codes、exit_date、exit_reason、data_status。

120/250日阈值是观察池准入/优先级规则，不是买入条件；保存有效交易日计数规则和停牌处理口径。

### 5.4 feature_snapshot

字段：feature_snapshot_id、security_id、decision_at、feature_name、feature_value、feature_unit、lookback_start/end、source_record_ids、calculation_version、known_at_max、data_status。

每个决策时点的所有特征必须能证明 known_at_max 不晚于 decision_at。

## 6. 事件标签、对照和实验表

### 6.1 wave_event_label

字段：label_id、security_id、candidate_at、confirmation_at、label_definition_version、horizon_trading_days、max_forward_return、max_adverse_excursion、time_to_threshold、path_completeness、tradability_flags、label_known_after、label_status。

未来标签与预测特征分表保存，禁止标签字段进入训练特征表。

### 6.2 matched_control

字段：case_id、control_security_id、risk_set_date、matching_variables、distance_metric、match_version、eligible_at_decision、exclusion_reason。

只能用决策日已知变量匹配，不能用未来收益或未来存活状态。

### 6.3 experiment_registry

字段：experiment_id、hypothesis、preregistered_at、code_commit、data_version、universe_definition、train/validation/OOS dates、feature_set_version、label_version、control_method、cost_model、parameters、metrics_summary_uri、status（PRE-REGISTERED/RUNNING/COMPLETED/REJECTED/INSUFFICIENT_DATA）、review_notes。

失败实验必须保留并登记原因。

## 7. 证据完整度与缺失原因

missing_reason枚举：
NOT_PUBLISHED、NOT_COVERED、FETCH_FAILED、TIME_UNKNOWN、HISTORICAL_VERSION_MISSING、ENTITY_UNRESOLVED、SOURCE_UNVERIFIED、NOT_APPLICABLE、DATA_CORRUPTED、LICENSE_RESTRICTED。

“未发现利好”只能在来源覆盖、检索窗口、实体映射和抓取状态均可核验时谨慎使用；否则显示“未检索到/未覆盖/关联未确认”。

## 8. 主键、去重和版本规则

- 原始来源记录以 source_id + source_native_id（可得时）+ version_id 标识。
- content_hash用于辅助重复检测，不单独决定事件同一性。
- 事件合并必须保留全部原始source记录和合并依据。
- 更正/补充建立新版本，旧版本只读。
- 证券代码变更、简称变更、行业变化均通过有效期映射，不覆盖历史。
- 每次批处理记录输入文件哈希、抓取批次、代码提交、运行时间和行数摘要。

## 9. 最小接入验收

任何数据源接入前必须提交：
1. 来源和授权/使用限制；
2. 覆盖起止日期、证券/行业范围、频率；
3. 时间字段语义和时区；
4. 历史修订/版本能力；
5. 字段映射与单位；
6. 缺失、重复、失败统计；
7. 至少20条人工抽检记录；
8. PIT泄漏测试；
9. 可复现导入脚本和小体积摘要。

不满足时间和版本要求的数据可以用于当下展示或探索性分析，但不得混入严格历史PIT主样本。
