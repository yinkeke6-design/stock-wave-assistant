# 龙行天下统一实体与事件联通契约 v1

状态：实施契约；不是已完成数据声明。

## 目标

让行情、证券生命周期、公告、财报、政策、新闻、产业数据、产品技术、客户供应链和资金数据可在同一时间轴上关联。所有关联必须可追溯到原始证据，不能仅凭股票代码或文本相似度认定。

## 1. 核心实体

| 实体 | 主键 | 说明 |
|---|---|---|
| issuer | issuer_id | 法律发行人主体；优先使用统一社会信用代码/注册号并保留来源 |
| security | security_id | 证券实例；一个发行人可有多个证券 |
| security_observation | security_observation_id | 某来源在某时刻观察到的代码/简称/状态 |
| entity | entity_id | 子公司、客户、供应商、机构、政府部门等 |
| product | product_id | 产品、材料、设备、工艺 |
| technology | technology_id | 技术路线、专利、资质、认证 |
| event | event_id | 公告、订单、扩产、量产、政策、事故、并购等 |
| evidence | evidence_id | 原始公告、附件、网页、报告、招投标记录及哈希 |
| relationship | relationship_id | 有时间范围、有证据的实体关系 |

**重要：股票代码不是永久身份。** 代码/简称可能变更或被复用。采集阶段只生成 observation 和 exchange:code 观察键；只有完成生命周期和发行人解析后才能分配 security_id / issuer_id。不得把 unresolved observation 强行并入公司历史。

## 2. 所有事实的公共时间与来源字段

每条事实/关系至少包含：

- source_id、source_url、source_record_id
- evidence_id、raw_payload_hash、parser_version
- event_time：事情实际发生时间
- first_public_at：来源首次公开时间
- known_at：按当时可访问来源最早可能获知的时间
- captured_at：本系统抓取时间
- effective_from / effective_to：事实有效区间
- version_id / supersedes_version_id：版本与更正链
- confidence、quality_status、license_or_access_basis

未知字段保持 null，并写明 missing_reason。不能用抓取时间填补首次公开时间，也不能用报告期末代替财报披露日。

## 3. 关系类型

至少支持：

- issuer_issued_security
- issuer_owns_subsidiary
- issuer_operates_product
- product_uses_technology
- issuer_holds_patent_or_qualification
- issuer_supplies_customer
- issuer_buys_from_supplier
- issuer_announced_order
- issuer_builds_or_operates_capacity
- policy_affects_industry
- policy_benefits_or_constrains_issuer
- event_changes_fundamental
- event_precedes_market_repricing

关系必须包含 subject_id、predicate、object_id、valid_from/to、known_at、evidence_id、confidence、extraction_method。匿名客户不得猜测名称；“意向/签约/交付/验收/收入确认”必须分开建模。

## 4. 统一事件生命周期

公司事件不可只存一个关键词。建议事件状态：

1. rumor_or_unverified：传闻/未核实
2. announced：正式披露
3. signed：签约/订单确认
4. in_progress：建设/验证/执行中
5. commissioned：投产/送样/导入等阶段性完成
6. mass_production：量产
7. delivered_or_accepted：交付/验收
8. revenue_recognized：财务确认
9. cancelled_or_revised：取消/变更/撤回

状态变化形成追加版本，不覆盖旧记录。每一阶段要有自己的公开时间和证据。

## 5. 公司基本面重大变化判定

不能由单条新闻或大模型主观判定。建立可审计的变化类型：

- 业务结构变化：新业务收入/利润占比、毛利率、客户结构变化
- 产品/技术变化：新产品发布、专利/资质、客户认证、良率或性能突破
- 订单变化：订单金额、期限、客户身份可信度、交付和取消条款
- 产能变化：规划、开工、设备进场、试产、量产、利用率、达产
- 供应链变化：关键材料/设备国产替代、唯一/稀缺供应、客户导入
- 资本与治理变化：并购、资产注入、控制权、重大投资、股权激励
- 财务变化：收入、利润、现金流、负债、减值、审计意见、业绩预告
- 外部变化：政策、价格、库存、供需、标准、出口限制、突发事件

每项变化都要比较变化前基线、变化后事实、首次公开时点、可信证据和后续兑现情况。不能把“计划产能”当成“已量产”，也不能把签约额当成已确认收入。

## 6. 联通质量验收

- 证券代码/简称变更前后匹配准确率抽样审计
- issuer—subsidiary关系证据和有效期审计
- 公告/财报/政策实体链接精确率、召回率抽样
- 同一事件跨来源去重但保留原始版本
- 关系的 known_at 不晚于回测截面
- 事件状态不允许未来阶段倒灌到过去
- 退市、借壳、重组、代码复用和更名专项测试
- 无证据关系不得进入严格PIT研究

## 7. 分层使用

- Q0：原始数据，仅保存
- Q1：解析成功，字段未核验
- Q2：实体候选匹配，有证据但未审计
- Q3：时间、来源、版本、实体映射抽样通过
- Q4：覆盖率和PIT泄漏审计通过

严格历史回测只允许使用Q3/Q4；推断性关系必须与披露事实分开。
