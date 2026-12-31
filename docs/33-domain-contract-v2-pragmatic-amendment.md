# 33域统一数据合同务实修订（CONTRACT-v2.1）

**状态：提议修订，随 PR #195 提交；未合并、未生效于 main。**

## 1. 修订目的

CONTRACT-v2 的目标是保证数据真实、可追溯、可恢复、可用于研究，而不是要求所有数据域使用同一种分页证明、同一种时间字段或同一种“全历史”计算方法。本修订取消形式主义的统一模板，改为“共同底线 + 按数据源类型选择证据”。

## 2. 所有数据域必须满足的共同底线

1. **来源真实**：记录实际数据源、接口/文件、采集参数、采集时间和采集器版本；不能用模拟数据或测试样本冒充正式数据。
2. **范围说清楚**：声明数据域适用的证券/实体/事件范围、起止时间、来源可提供的最早时间，以及已知限制。不能把接口本身不提供的年代写成已覆盖。
3. **采集结果可核对**：保留原始响应或可复核的原始文件、标准化结果、记录数、主键去重结果和文件 SHA-256。
4. **分页/分片可证明**：记录实际使用的分页方式和结束状态。只有接口确实分页时才要求页码/游标结束证明；按日期、证券或任务分片的接口，使用分片清单及任务完成状态，不强行伪装成 cursor/full_dump。
5. **可恢复**：保存检查点；对至少一个真实任务执行中断后恢复测试，核对恢复前后主键集合和重复数。无需每个证券、每个日期重复做强杀测试。
6. **状态诚实**：区分 acquired、empty_confirmed、empty_unverified、partial、failed、blocked。空结果不能自动解释为“历史上没有事件”。
7. **PIT 防穿越**：保留来源实际提供的时间字段和字段含义，明确区分事件/报告期间、首次公开时间（若来源提供）、系统获知时间（若可证明）、本次采集时间。不得把报告期、签署日、网页更新时间或采集时间伪装成首次公开时间。

## 3. 取消的机械要求

以下要求不再作为所有数据域一刀切的 PASS 条件：

- 不要求每条记录都单独生成一份 source_public_at / known_at 证据文件。来源字段可直接追溯到原始响应时，允许按文件、批次或接口响应级别留存证据；只有关键记录、时间冲突或来源缺字段时才做逐条补证。
- 不要求每个数据域的 expected-units 样本必须跨至少两个年份、至少两个实体。这两个数字不能证明全历史；应由真实数据源的完整性机制决定覆盖证明。
- 不要求所有接口都必须提供官方 universe snapshot。事件型数据、公告归档、交易所日历等，应使用适合其数据模型的权威目录、源端总数/分页终止、日期区间、证券清单、分片任务对账或可复核的交叉核验。
- 不要求 cursor 接口必须抓取至少两页。只有单页结果时，必须保存 page count=1 和源端终止/总数证据；不能为满足形式而制造第二页。
- 不要求对每个空日期、空证券单独制造证明。按源端接口语义和批次记录空结果；对可能表示接口异常的空响应标记 empty_unverified。
- 不因某一时间字段缺失就反复“考古”全部历史记录。先利用巨潮资讯等主数据源已有字段；自动校验发现异常时，才对异常范围定点修复。

## 4. PIT 分级规则

### T1 核心事实
适用于公告、财报版本、公司产品/客户/订单等直接影响基本面判断的数据。

- 必须保留来源可验证的公开时间/可知时间；若来源没有可证明字段，记录 UNKNOWN 和限制，不得编造。
- 对回测中会决定某日是否可用的字段，必须有足以证明“当时已可知”的证据。可采用原始接口字段、官方公告页面/文件元数据、带时间戳的历史快照或可信归档。
- 逐条证据仅用于关键时点或冲突记录；允许批次级证据覆盖同一接口响应中的同类记录。

### T2 公司/产业背景
- 记录来源提供的公开时间和采集时间；known_at 若无法从历史证据证明，标记 UNKNOWN。
- 未证明的时间不得进入严格 PIT 回测特征，但不应因此阻止该数据域完成“数据采集层”验收。
- T2 可以取得采集验收 PASS，同时标记 strict_pit_ready=false；不能被误标为可直接用于无前视回测。

### T3 市场辅助
- 保留来源时间、交易日期/事件日期和采集时间；按来源语义记录。
- 对数据本身不涉及公告可知时点的，不强制虚构 source_public_at/known_at。

## 5. “全历史”的正确判定

全历史不是统一要求从某个固定年份开始，也不是单纯要求请求日期覆盖很长。

每个域应在 manifest 中声明：
- source_available_from：来源可提供的最早范围（有证据时）；
- requested_range：本次目标范围；
- covered_range：实际完整覆盖范围；
- coverage_method：源端总数/分页结束/完整文件/证券×日期分片/版本目录/其他适用方式；
- exclusions_and_limitations：来源缺失、退市前数据不可得、历史接口改版等真实限制；
- reconciliation：预期与实际记录/分片的对账结果。

只有目标范围与来源能力范围的关系说清楚、所有适用分片完成、缺失项得到解释，才能标记 coverage_complete。来源客观不提供的区间应标记 bounded_by_source，并明确可用范围；不得伪称全市场全历史，也不应因不可能取得的年代而无限阻塞已明确范围内的数据采集。

## 6. 统一验收结果改为双维度

每个数据域分别输出：

- **collection_status**：PASS / PARTIAL / BLOCKED。判断真实采集、范围、原始/标准化、对账、断点恢复是否满足该域适用要求。
- **pit_status**：STRICT_READY / LIMITED / NOT_APPLICABLE。判断时间证据是否足以进入严格 PIT 回测。

这样，T2/T3 不会因为没有不适用的公告时间字段而被判采集失败；同时，任何 LIMITED 数据都不能被误用于严格 PIT 回测。

33域汇总应分别展示：
- 采集合同通过数；
- 严格 PIT 可用数；
- 有明确来源边界的部分覆盖数；
- 真正缺采/失败数。

禁止把 PARTIAL 说成 PASS，也禁止把 LIMITED 说成 STRICT_READY。

## 7. 禁止的降级

本修订不允许：
- 用 bounded smoke、少量样本或单次请求成功冒充完整范围；
- 用空响应冒充零事件；
- 用采集时间冒充首次公开时间；
- 省略原始数据、主键去重、哈希或断点恢复；
- 把来源限制隐藏起来；
- 为了让数字变成 33/33 而降低真实覆盖标准。

## 8. 执行顺序

1. 先按本修订调整 validator：删除固定“至少两年/两个实体”等无意义门槛，支持源端适配的覆盖证据和单页终止证明。
2. 再批量适配33域 manifest：按接口类型生成证据，不再要求统一伪造字段。
3. 重新运行测试和完整验收；历史数据采集仍在隔离 Actions 中进行。
4. 只有实际证据满足对应数据域规则时才计入 PASS。

本修订是验收标准的合理化，不是放水。

## Implementation status (2026-12-31)

The validator implementation on this PR branch now:
- accepts source-specific durable task pagination for T1 as well as T2/T3;
- accepts a truthful one-page cursor result when the source supplies end-of-stream proof;
- no longer imposes the artificial two-year/two-entity sampling rule;
- no longer requires a separate official-universe snapshot when source-appropriate reconciliation is supplied;
- permits expected/observed unit ledgers to be omitted together when source-native totals, complete dumps, or terminal cursors are the reconciliation evidence;
- still checks source trust, requested range, counts, missing units, hashes for any supplied evidence files, cursor/dump termination, checkpoint/resume, raw/normalized outputs, and duplicate keys.

Regression tests have been added for single-page cursor completion and durable per-security/per-quarter pagination. The workflow must pass against the latest PR head before these changes are considered validated.

Still pending: batch-level PIT evidence support for T1 and explicit dual-axis collection/PIT reporting. Until those are implemented and tested, this amendment is only partially implemented.