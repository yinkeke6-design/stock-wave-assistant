# 33域系统性根因审计与批量攻关基线

审计日期：2026-12-27  
审计对象：`docs/33-core-data-gap-collector-tracker.md` 与 `data/research/33-core-data-gap-collector-tracker.json`（分支 `docs/33-core-data-gap-collector-tracker-20261223`，tracker generated_at=2026-12-27）。  
性质：根因审计与修复顺序，不是验收证书；没有把候选数据、单日探针或单元测试计为域通过。

## 一、总判定

33域中只有1域达到 `pass_t2_limited`，仍有32域未完成其目标合同验收。按tracker逐域C1-C7布尔项统计：

| 检查项 | 通过 | 未通过 | 系统性结论 |
|---|---:|---:|---|
| C1 | 13 | 20 | 仍有20域缺少完整采集器/接口执行证据 |
| C2 | 0 | 33 | **全域共同阻塞：历史覆盖边界未被证明** |
| C3 | 13 | 20 | 仍有20域缺少可靠断点/分页基础证据 |
| C4 | 6 | 27 | **27域缺少合同化normalized层** |
| C5 | 2 | 31 | **31域缺少完整manifest/字段覆盖证据** |
| C6 | 0 | 33 | **全域共同阻塞：PIT可用时间证据不成立** |
| C7 | 2 | 31 | **31域缺少真实强制中断后的跨运行恢复证明** |

说明：这是tracker布尔项计数；`pass_t2_limited`是分级有限通过，不等于该域完整历史覆盖、严格PIT或T1事实通过。C2/C6全33未通过，说明不应把问题拆成32套互不相干的采集器重写。

## 二、跨域共性根因（按批量修复优先级）

### R1. 覆盖完成条件没有统一且可审计（C2，33/33未通过）

表现：
- 多数PR只跑有限日期、单日/单证券、每任务1-3页或离散年份抽样。
- 有些源本身不提供分页/历史游标（如停复牌按日期查询），不能把抽样日期当连续历史。
- 未统一证明证券宇宙、历史退市证券、交易日/报告期范围、分页终止、源端总数、缺失/停牌/无事件的区分。
- 空结果、短页、任务完成容易被误判为域覆盖完成。

批量修复：
1. 建立统一coverage contract：`universe_id`、`universe_as_of`、`date_range`、`period_granularity`、`source_query_scope`、`expected_count`（仅源确实提供时）、`observed_count`、`page_count`、`terminal_evidence`、`unresolved_gaps`、`coverage_status`。
2. 每个域声明覆盖策略：连续分页、逐日/逐期分区、全量快照，或源能力有限的明确降级；不得把不可分页源伪装成完整历史。
3. 统一状态：`complete`、`partial`、`empty_unverified`、`failed`、`source_limited`；只有可证明终止且缺口清零才能完成。
4. 对证券类域统一纳入已退市/更名/历史代码映射；对公告类域按市场、公告类型、时间窗口及分页分别记账。

### R2. PIT时间字段普遍被混用或无来源证据（C6，33/33未通过）

表现：
- 源发布时间、业务生效时间、报告期、首次被系统观察时间、抓取时间未分开。
- 采集时间/known_at不能替代源首次公开时间；公告页面日期、PDF落款日期也不能自动视作平台首次公开时间。
- 多个域对first_public_at/known_at只能UNKNOWN/null；这是正确的保守行为，但意味着严格PIT尚未通过。

批量修复：
1. 统一时间字段：`effective_at`、`report_period`、`source_public_at`、`known_at`、`captured_at`，全部保留原始来源与时区/精度。
2. 每个时间值必须携带 `time_evidence_type`、`time_evidence_ref`、`time_precision`；无法证明的时间保持null/UNKNOWN。
3. `known_at`只表示本系统可证明的最早获知时点；如果无历史采集记录，不得倒推。
4. T1公告事实优先使用CNINFO公告记录及其原文证据；其他来源只补充，不替代CNINFO主公告源。对没有官方发布时间字段的市场序列，不宣称严格PIT。

### R3. Raw到normalized的通用合同层缺失（C4，27/33未通过）

表现：
- 有原始JSON/PDF或样本，但缺统一主键、字段类型、issuer/security关联、单位、来源追溯、重复/冲突处理。
- 公告候选被当成业务事实的风险，尤其产品、专利、客户、供应商、订单、产能、量产、良率。

批量修复：
1. 先建设共享的`raw_record`、`normalized_record`、`evidence_link`三层数据结构和公共校验器。
2. 每条normalized记录必须保留source_record_id、source_hash、issuer_id/security_id（未知可空但必须标注）、event_type、value/unit/currency、effective_at、source_public_at、known_at、captured_at。
3. 公告事实拆成`fact_candidate`和`verified_fact`；候选默认`unverified_candidate`，必须有原文页码/段落/引文及人工或可复核规则验证记录才能升级。
4. 原公告/更正/重述关系无明确公告编号或正文证据时保持`unlinked_candidate`，不做猜测关联。

### R4. Manifest与字段级质量报告不完整（C5，31/33未通过）

批量修复：
- 每次采集生成不可覆盖manifest：dataset_id、run_id、source/provider、query参数、代码版本、开始/结束时间、raw/normalized文件路径、逐文件SHA256、行数、字段清单、空/失败/部分计数、分页终止证据、coverage_status、PIT状态、恢复来源run_id。
- manifest落盘必须flush/fsync；写入后回读并重新计算hash；artifact只作为传输包，不替代仓库可追溯manifest。
- 对每个字段输出缺失率、类型错误、唯一性、重复键、时间顺序、单位一致性及来源引用完整率。

### R5. 强制中断后的跨运行恢复没有形成统一证据（C7，31/33未通过）

批量修复：
1. checkpoint按dataset_id + partition/query fingerprint + page/cursor + raw hash持久化；完成页与失败页分开记录。
2. 设计统一故障注入：在raw写入、normalized写入、manifest写入、checkpoint提交前后分别强制终止进程。
3. 新run必须从上次checkpoint恢复；验证不漏页、不重复主键、不覆盖raw、失败页可重试。
4. 产出跨run对照报告：previous_run_id、resume_run_id、resumed_pages、skipped_completed_pages、retried_failed_pages、duplicate_keys、missing_pages、hash_match。
5. 仅mock测试不算C7；必须有真实运行artifact和强杀/恢复日志。

### R6. T1公司事实域缺少事实级核验，不是单纯“再多下载PDF”

涉及：产品/技术/专利认证、客户供应商订单、产能/量产/良率、财报更正重述、法律主体/控制权/资产、上市退市及证券身份。
批量修复：
- 统一公告下载/文本抽取/页码定位/哈希/失败重试组件，避免各域重复造轮子。
- CNINFO公告元数据作为公告主索引；原始PDF及逐页文本作为证据。
- 建立事实候选抽取层，但关键词命中只产生候选；必须核对主体、时间、单位、数量、合同状态、客户是否具名、是否框架协议/意向、是否已交付/量产。
- 负面证据、风险提示、终止/变更公告同等采集，避免只采正向关键词。
- 客户名称未公开时不得推断客户；专利候选必须关联专利登记号/官方登记数据，不能用公司公告提及“专利”替代专利登记库。

### R7. Actions成功记录未绑定采集器代码提交（C7证据真实性）

复核共享验收器时发现：旧逻辑只核对GitHub Actions run ID、成功状态和仓库归属，并检查head_sha格式；没有要求该run的head_sha与生成采集artifact的代码提交一致。因此，同仓库其他旧提交的成功run ID可能被复制到manifest，冒充当前采集器的单测、真实接口或强制恢复证据。

批量修复：
1. manifest增加必填的`collector_commit_sha`，记录生成该artifact的精确40位Git提交SHA。
2. validator对每个引用的Actions run核对仓库、run ID、completed/success，并要求API返回的`head_sha == collector_commit_sha`。
3. 增加跨提交成功run冒用的回归测试；同仓库、同成功状态但提交不同也必须BLOCKED。
4. 33域所有manifest生产器统一写入collector_commit_sha；旧run不能拿来证明新提交上的采集器。
5. 共享实现已在Draft PR #184承接，run 52106152336对最新提交通过45项测试；PR未合并，仍需逐域接入并验证真实manifest。

## 三、32个未完成域的分批映射

| 批次 | 涉及域 | 首要共性修复 |
|---|---|---|
| A：公告与公司核心事实 | announcement_fulltext_pdf_archive；announcement_correction_version_history；company_products_technology_patents；customers_suppliers_orders_capacity_yield；company_product_patent_certification_history；company_customer_supplier_order_history；production_capacity_mass_production_yield_history；financial_statement_restatement_versions；policy_news_original_source_archive | R2/R3/R4/R6；公告主索引统一CNINFO |
| B：法律主体与证券身份 | issuer_legal_entity_control_asset_history；security_listing_delisting_name_change_history；security_identifier_crosswalk_history；shareholder_top10_and_control_changes；shareholders_institutions_funds；institutional_fund_holdings | R1/R2/R3/R4/R5；先建issuer/security历史身份主键 |
| C：公司行为与股东事件 | corporate_action_event_history；pledge_reduction_unlocks_history；insider_management_share_trade_history；share_capital_free_float_history；research_visits_history | R1/R2/R3/R4/R5 |
| D：行业、宏观与政策链 | industry_supply_demand_profit_chain；industry_price_inventory_capacity_history；industry_supply_demand_profit_pool_history；macro_industry_market_time_series | R1/R2/R3/R4/R5；明确第三方源能力和历史起点 |
| E：交易制度与市场辅助 | historical_suspension_resumption；historical_price_limit_rules；historical_st_board_rules；security_board_st_risk_status_history；lhb_institutional_trading_history；historical_index_constituents_weights；margin_financing_short_selling_history；block_trade_history；market_daily_breadth_turnover_sentiment_history | R1/R2/R4/R5；市场辅助域不得阻塞T1公司事实采集，但不得冒充完整 |

注：批次映射按域主题归类；同一域可能同时依赖多个R项。停复牌域的T2有限范围通过仅保留原等级，不提升为全历史通过。

## 四、批量实施顺序（禁止32域各自重复修补）

1. **先修共享基础组件**：合同schema/validator、coverage ledger、manifest writer+hash、PIT evidence validator、checkpoint/resume harness、PDF/text extractor。
2. **先拿两个已有强杀证据域做回归基准**：复用已通过的C7运行模式，扩展到分页、raw、normalized、manifest全链路故障注入；不复制业务数据。
3. **再按数据源族批量接入**：CNINFO公告族、AkShare/第三方分页族、季度/报告期族、官方/行业时间序列族；每族只实现provider adapter，业务域声明配置和字段映射。
4. **优先完成T1**：公司事实、公告版本、法律主体/证券身份；T2补上下文；T3市场辅助最后。
5. 每批输出独立测试与真实源artifact；先小范围真实源验证，再按分区扩展历史。全域未通过前保持正式全市场批量开关关闭。

## 五、不可放宽的验收规则

- 代码存在、workflow成功、单元测试通过、单日探针成功、下载了PDF，均不等于域通过。
- 不把空响应解释成零事件；不把短页解释成末页；不把任务完成解释成历史覆盖完成。
- 不以captured_at/known_at伪造source_public_at；无证据时间保持UNKNOWN/null。
- 不以候选公告代替已核实公司事实；不猜客户、订单、量产或更正关系。
- 不以第三方行情/公告替代CNINFO主公告源；其他来源只能作为补充/交叉验证。
- 本审计不授权合并main、生产部署或开启全市场全历史正式采集。


## 六、按 CONTRACT-v2 校正验收口径（2026-12-27追加，优先于本审计前文旧C2/C6总计）

本节依据 Draft PR #184 中的 `docs/33-COLLECTOR-ACCEPTANCE-CONTRACT.md` 固定分级表校正。前文tracker的C2=0/33、C6=0/33只是旧版统一布尔字段统计，**不得再解释为33个域都必须全历史、都必须严格PIT**；那会错误地把T2/T3要求抬高，拖慢公司核心数据建设。

固定分级数量：
- T1_CORE_FACTS：12域。只有这12域要求完整覆盖证据、严格PIT及原始披露时间证据。
- T2_CORPORATE_CONTEXT：15域。允许明确声明覆盖边界；source_public_at/known_at可为UNKNOWN，但必须说明原因；长周期任务需跨运行恢复。
- T3_MARKET_AUXILIARY：6域。允许可靠第三方源和明确更新范围；不要求严格首次公开PIT或全市场全历史；轻量feed可免强制kill，但仍需来源、raw/normalized、主键、状态、manifest/hash和真实接口验证。

因此，原统计中的C2/C6数字仅保留为历史tracker字段，不作为CONTRACT-v2验收分母。后续域级看板必须按固定tier展示：
1. T1：coverage、PIT、事实证据、恢复逐项严格验收。
2. T2：覆盖限制、时间戳限制、来源可追溯、raw/normalized、状态、manifest、长任务恢复逐项验收。
3. T3：来源、字段/单位、raw/normalized、去重、采集时间、状态、manifest/hash、轻量真实接口验证逐项验收。
4. 不得将T2/T3的UNKNOWN标记为缺陷；只有伪造时间、未声明限制、把有限样本说成全历史才是缺陷。

## 七、首轮批量攻关优先级校正

- **第一批（T1，12域）**：先打通CNINFO公告主索引、原文/PDF归档与版本链、事实候选/证据链接、issuer/security历史身份。产品、客户、订单、产能、专利等只生成候选，证据充分才升级事实。
- **第二批（T2，15域）**：按数据源族共享分页/分区、raw-normalized映射、manifest和恢复组件；允许供应商历史起点有限，但必须如实标注。
- **第三批（T3，6域）**：采用稳定第三方数据源，重点做字段口径、更新范围、异常/缺失状态和幂等，不做无价值的逐日官方对账。

本次校正不代表32个域已修复或通过。它修正的是“错误验收口径”这一系统性项目管理缺陷：以后只修真实阻塞项，不再要求所有域完成其合同等级不要求的工作。main仍未改动；PR保持Draft。


## 八、分级注册表回归保护（2026-12-27）

在共享验收器PR #184新增两项自动化回归测试，锁定CONTRACT-v2注册表的域数量与分级数量，防止后续变更把T2/T3错误提升为T1门槛：
- 注册表必须恰好33个唯一、非空dataset_id；
- 分级必须精确为T1=12、T2=15、T3=6，且仅允许三个固定tier值。
- Actions run `52111014038`：`47 passed`，测试运行绑定PR #184当前HEAD `4fa07910215ea65654d040e29a3f355d4d7aee15`。

该修复只关闭“分级注册表漂移”这一共享门禁缺陷，不代表任何具体数据域已通过采集验收。


## 九、最新CI复核与证据边界（2026-12-27 23:05 +08:00）

- PR #184 最新HEAD：`991f03f9a17cbe74ca24c68041c2a8acbad40b48`。
- Collector artifact contract tests run `52114647759`：成功；日志明确为 `49 passed in 0.17s`。此前3项夹具问题已在该提交后的测试中消除。
- Historical A-share data audit run `52114647799`：workflow显示success，但本次PR事件只执行了 `BaoStock shard 0`，其日志是20个合成shard的合并器测试（`PASS: 20 synthetic shards merged`），并提示 `baostock-output/` 没有文件、没有上传artifact；`assemble`与通知步骤均skipped。因此该run不能作为任何真实历史采集、33域扫描或数据验收证据。
- 这暴露一个新的证据展示问题：不能把历史行情审计workflow的PR单元测试成功误读为33域审计成功。后续看板必须把`workflow_test_pass`、`live_source_smoke`、`artifact_created`、`domain_contract_pass`分开显示；缺artifact时不得显示“采集成功”。
- 本轮未改变main、未合并PR、未部署、未开启正式全市场采集。32个未完成域仍未获得逐域真实产物验收；49项共享测试通过只证明共享验收器回归，不替代域级验收。


## 十、跨运行分页检查点的同类缺陷批量修复（2026-12-27）

本轮从真实采集器代码中发现一个可复用的共性缺陷：checkpoint身份只包含数据域/关键词/市场/日期窗口（或仅feed+页码），没有绑定分页参数。修改page_size后，旧页码可能被错误复用到新的结果分页顺序，导致漏页或覆盖。该问题不是理论审计，已落到以下4个采集器分支修复：

1. PR #162 产品/客户/订单/产能CNINFO采集器：任务身份加入page_size，旧版无page_size checkpoint不会被复用。代码提交 `c68d22e86cbcf1f9facd326ab22155004a8d988a`；新增回归测试提交 `f5750ead9a9b75afddbae6b68e51cdb5f4a198f1`，对应测试Actions仍在运行。
2. PR #163 公告更正/重述CNINFO采集器：同样把page_size纳入任务身份。代码提交 `724d52578701f62904fbfd4099b824d5e6a74c68`；新增回归测试提交 `39c288ee2090708bcaa5de80041ad1bd363fef3c`，新提交CI待确认。旧提交测试与bounded live smoke曾成功，但不能替代新提交CI。
3. PR #166 法律主体/证券生命周期CNINFO采集器：同样把page_size纳入任务身份。代码提交 `04671ce6ae4c2b35a6ba0dc0ee0f906a2a4cdcde`；新增回归测试提交 `edcd4248027b17ed9c2a010c3849277784bdd827`，新提交CI待确认。
4. PR #171 股东质押/减持/解禁分页采集器：checkpoint加入feed、endpoint、完整查询参数的确定性fingerprint；旧版无指纹页安全忽略并重采；每页checkpoint、规范JSONL和manifest写入增加flush/fsync与manifest回读验证。新增page_size变更及fsync测试。最新HEAD `67d987d03587f2d97d98a699a94c95193e39bd42` 的collector tests Actions `52128831539` 已成功；该run未执行live source smoke（PR事件下按设计跳过）。

这批修复只解决“分页参数变化时错误复用旧checkpoint”这一类恢复完整性缺陷，不代表上述域已完成全历史覆盖、事实核验或PIT验收。T1仍须原始公告证据和严格PIT；T2仍须明确覆盖限制与跨运行恢复证据。未合并main、未部署、未开启正式全市场采集。


## 十一、季度股东持仓任务的断点与幂等性批量修复（2026-12-27）

继续审查T2季度持仓域，发现两个采集器此前缺少真正的跨运行任务状态：

- PR #158 `shareholder_top10_and_control_changes`：旧代码每次用`w`重建JSONL，重跑会覆盖既有采集结果；没有按证券×报告期×feed断点，且重跑会重复请求。现改为append-only、稳定source-record去重、成功任务checkpoint、empty/failed重试、数据先flush/fsync后提交checkpoint、checkpoint/manifest原子写入和回读验证；增加部分normalized holder字段并明确单位未核验。最新HEAD `ba6bd2dee3a06247f0a2ae0d76d09b3fbbbf28c3`，Actions `52129591792`测试成功。
- PR #156 `institutional_fund_holdings`：旧代码虽append，但没有任务checkpoint或去重，重跑会重复追加；现在按报告期×持有人类别checkpoint，幂等去重，成功任务跳过，empty/failed重试，原始数据fsync后原子提交checkpoint，并增加部分normalized证券身份。早期CI发现checkpoint/JSONL写入换行符夹具缺陷，已修正；最新HEAD `52e10f9ee294e1789c8a11b008d6a2afdf059cab`测试正在运行，尚未计为通过。

同时，PR #163新增page_size变更回归测试的bounded live smoke已在run `52129173088`成功；对应pytest run `52129173074`仍在运行，不能提前计为通过。

这些修复让季度持仓任务具备可恢复、可去重的采集基础，但仍不等于完整报告期覆盖、股东控制关系核验或公告披露PIT通过。


## 十二、2026-12-28批量攻关增量：C2/C7证据绑定与可恢复快照

本节只记录已由最新提交对应Actions验证的增量，不将局部测试提升为域完整通过。

### 已完成的共性修复

1. **域#5 historical_suspension_resumption（PR #180）**
   - 最新HEAD 90f565ca4e82cff38a7b90f80426a6c5895f7b12，Run 52212033743：37 tests PASS、live_smoke PASS、统一validator PASS。
   - 真实交易日历枚举8,793个日期；两日期样本强制kill/resume通过，duplicate_primary_keys=0；CNINFO真实查询归档1份原始PDF并抽取1条事件日期候选。
   - manifest.collector_commit_sha与Actions run.head_sha精确一致。T2适用项C1/C3/C4/C5/C7通过；完整事件历史、全页公告覆盖、事件日期核实和严格PIT仍未证明。

2. **R7共享Actions证据真实性（PR #184，PR #180实接）**
   - 共享validator原先只允许completed/success，导致当前workflow不能核验自己的run。现在仅当run_id等于GITHUB_RUN_ID时允许API返回in_progress；其他运行仍必须completed/success。
   - 仍强制核对仓库、run ID、run URL、head_sha与collector_commit_sha。PR #184最新Run 52212378960：51 tests PASS；PR #180真实workflow Run 52212033743已证明该路径可用。
   - 共享validator通过不等于33域已接入；各域仍须在自己的真实artifact中提供并验证collector_commit_sha。

3. **CNINFO公告归档分页checkpoint（PR #147）**
   - 原窗口checkpoint未绑定page_size，修改分页大小后可能从错误页继续。现记录page_size，变化或旧checkpoint缺字段时从第一页安全重扫，保留已见公告ID去重。
   - Run 52212668429：12 tests PASS；Run 52212668409 bounded live smoke PASS。该次零结果按CNINFO精确零结果形态记录，不推断无事件。

4. **官方政策RSS/Atom快照（PR #154）**
   - 新增URL+原始payload hash快照身份；raw与每快照JSONL原子落盘/fsync后才提交checkpoint；相同快照跳过，内容变化保留版本，失败feed可重试。
   - 最新Run 52213138054：6 tests PASS。只覆盖运营方配置feed，不代表完整政策语料。

5. **调研活动日期分区（PR #157）**
   - 新增闭区间日期查询、每日期分区、原子checkpoint、哈希校验、聚合重建；空/失败日期保持可重试。
   - 最新Run 52213494358：5 tests PASS；AkShare有界真实查询返回123条候选，artifact 18016997069。不代表完整历史。

6. **宏观序列快照（PR #164）**
   - CPI/PPI/GDP/M2改为raw provider-record与normalized双层快照，内容hash版本化，checkpoint在两层持久化后提交；相同快照幂等，修订保留新版本。
   - 最新Run 52213440467：6 tests PASS；真实四feed采集788行，empty=0、failed=0；artifact 18017800660。仅四个宏观feed，不代表完整宏观/行业序列。

### 继续完成的批量修复

7. **公司行动历史（PR #145）**
   - 原gzip总文件在每次运行时被覆盖写；中断可能截断旧总文件而checkpoint仍认为任务完成。
   - 现每个code×year任务独立写不可变gzip chunk，fsync后提交原子checkpoint；启动时校验chunk hash，损坏/缺失任务重新查询；总gzip从验证通过的chunks确定性重建。兼容旧checkpoint/旧gzip迁移。
   - Run 52214442930：6 tests PASS；3证券×3年共9任务，3条记录、6条queried_empty_unverified、0失败；artifact 18018006103。

8. **涨跌停/ST规则（PR #167）**
   - Tushare stk_limit分页原先只按日期checkpoint；现任务身份绑定endpoint、date、page_size和字段，checkpoint原子写入/fsync。
   - Run 52214354646：6 tests PASS。没有TUSHARE_TOKEN，本轮未做真实Tushare查询；仍保留blocked_credentials，不计来源通过。

9. **行业商品价格/仓单（PR #165）**
   - 按交易日+feed版本化raw/normalized快照，fsync、checkpoint、幂等恢复与修订保留。
   - Run 52213753389：6 tests PASS；单日真实采集624行，empty=0、failed=0；artifact 18016803771。

以上仍是各域局部组件和有限源样本证据，不代表对应T2/T1域合同完整通过。

### 下一轮共性扫描

优先扫描剩余T1/T2长周期采集器是否存在“无checkpoint、覆盖写、空结果被永久跳过、manifest未回读/哈希未绑定”的共性缺陷；T3轻量feed不强制套用长周期kill门槛。不得把以上局部修复当成32域整体通过，仍按固定T1=12/T2=15/T3=6分级逐域验收。


## 十三、2026-12-28季度持仓采集器的同类数据完整性缺陷修复

本轮将“checkpoint显示完成但输出文件被截断后仍跳过任务”的故障注入测试扩展到两个季度持仓域：

- PR #186（shareholder_top10_and_control_changes）：旧逻辑只信任completed_tasks，不验证JSONL是否仍包含对应记录。新增completed_task_row_counts；恢复时重数实际持久化记录，缺失即撤销完成状态并重新请求；没有row-count的旧checkpoint安全重查。Run 52223985348：8 tests PASS。
- PR #187（institutional_fund_holdings）：发现同类问题并按同一机制修复。首轮测试暴露故障注入夹具把换行写成字面反斜杠+n，导致测试本身制造非法JSONL；已修正夹具。最新Run 52224670671：9 tests PASS。

两个修复均为独立Draft PR，未合并。它们只证明模拟截断后的恢复路径，不代表供应商真实历史覆盖、股东事实、公告披露时间或严格PIT通过。

### 新增扫描发现（待修复，不计通过）

- PR #162（产品/客户/订单/产能候选公告）、PR #163（更正/重述公告）、PR #166（法律主体/证券生命周期）都存在相似风险模式：任务被标记candidate_rows_acquired后，重跑可直接跳过；目前可见逻辑主要依赖任务checkpoint，不对每个已完成任务的raw页、公告JSONL行、PDF文件及SHA逐项做完整性复核。
- 这三个域已具备raw页持久化、参数化任务身份、失败页重试等保护，但“完成任务的所有持久化产物被截断/删除后能否自动发现并修复”尚无对应故障注入证据。应作为下一批共性修复：建立page→公告ID→JSONL记录→PDF路径/hash的可验证映射；恢复时核对缺项并只重取缺失公告，不能因已有某条数据就跳过缺失PDF。
- 本轮仅完成代码审查定位，未修改PR #162/#163/#166，也未把风险审查计为修复完成。

当前批量状态仍按T1=12、T2=15、T3=6合同分级；两个季度持仓采集器的恢复测试通过不改变33域验收总数，也不授权全市场正式采集、main合并或部署。


## 十四、T1 CNINFO公司经营事实采集器的产物完整性恢复（PR #188）

对PR #162产品/专利/客户/订单/产能候选采集器进一步做故障注入：删除一个已完成任务的公告JSONL行，但保留raw查询页与PDF。旧逻辑仅凭candidate_rows_acquired跳过任务，会漏掉该公告行。

PR #188现增加：
- 每个完成任务的page_size绑定raw页快照身份；
- 恢复时逐页检查raw页是否存在，并核对页内每个announcementId是否有有效输出行；
- 检查PDF文件存在性及SHA-256；缺失/损坏记录不再计入seen；
- 对已完成但产物不完整的任务从第一页重新查询，保留仍有效的行并只补缺失公告；
- 对因完整性失败而撤销完成状态的任务，不复用旧completed_pages。

最新测试Run 52225028547：14 passed。PR #188仍为Draft，未合并。该测试验证的是单个模拟缺失行恢复；并未证明全量公告覆盖、业务事实核验、实体关系或PIT。Cloudflare Pages在该PR预览检查中显示build failure；这是预览检查状态，不代表生产部署，需后续查明原因。

下一步将同样的“任务完成状态必须由raw页→公告记录→PDF/文本hash链验证”应用于更正重述公告与法律主体/证券生命周期采集器，避免三个CNINFO长任务族各自保留不一致的恢复语义。




## 十五、2026-12-28 CNINFO候选采集器完成产物完整性横向扩展（PR #190/#191）

PR #188之后继续扫描两个同构长任务采集器，确认它们同样存在“candidate_rows_acquired完成标记可脱离raw页/JSONL/PDF产物存在性”的风险。

1. PR #190（更正公告与财报重述）：新增raw页page_size身份、完成任务raw页完整性核验、逐公告输出行核验、PDF SHA-256及抽取文本SHA-256核验；无效记录原子剔除，失效完成任务从第一页重取。新增删除完成任务JSONL行的故障注入回归测试。当前HEAD e27b5deba6aa62cda00c2ba096ccec88615fc98f；pytest run 52230860800仍在运行；bounded CNINFO live smoke run 52230860858成功。尚未计测试通过。
2. PR #191（法律主体/证券生命周期/控制权候选）：新增raw页page_size身份、raw页→公告JSONL行完整性核验、PDF SHA-256校验、无效记录原子剔除及失效完成任务第一页重取；新增删除已完成JSONL行的故障注入测试。当前HEAD c21fdaab7a37574f409e741fdf928566697bea85；pytest run 52230864775仍在运行。尚未计测试通过。

这两项仍为Draft PR。PR #190/#191测试未完成，不计入任何域合同通过数。修复不证明公告版本关系、法律事件事实、全历史覆盖或严格PIT。此前PR #188的Cloudflare Pages预览build failure仍未查明，不能视为通过；无生产部署。


## 2026-12-30 新发现：CNINFO公告时间字段被错误提升为严格PIT证据
- 在 PR #190（`announcement_correction_version_history` / `financial_statement_restatement_versions`）复核实际采集代码时发现：`announcementTime` / `announcementTimeStr` 曾被直接转换为 `source_public_at` 和 `first_public_at`，并用同一字段生成 `source_public_at_evidence`。这只能证明接口返回了一个公告时间字段，不能证明它等于首次公开时间。
- 该逻辑还允许有候选行时把域 manifest 的 `strict_pit_ready` 计算为 true，即使 `coverage.complete=false`、版本关系未核实。此处属于时间语义误判，不是缺少更多历史逐条核对。
- PR #190 已修复：保留 `source_published_at_raw` 原始值；`source_public_at=UNKNOWN`、`first_public_at=null`；不生成source-public证据；`strict_pit_ready=false`。新增回归测试。
- 修复提交：`49e79ac1f402b41ab9059b03f1c39d10699ceae7`；测试提交：`81d97ec7f7cd2cf9ab1b862df60d52ee85d2a793`。
- 当前 HEAD `81d97ec7f7cd2cf9ab1b862df60d52ee85d2a793` 的测试 Run 52551707394 SUCCESS（14 passed）；真实 CNINFO 有界烟测 Run 52551707367 SUCCESS，返回1条记录、totalRecord=4、totalpages=4（只查询第1页，不证明全页/全历史覆盖）。因此本次不提升任何域的合同通过数。
