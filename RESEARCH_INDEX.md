# 龙行天下研究文件索引

本仓库按“核心程序 / 轻量结论 / 大型研究明细”分层。目标是让网页保持轻量、研究可复现、历史结论可追溯。不要一次性读取整个 `data/` 目录或大型 JSON。

## 1. 核心程序（保留）
- `app.js`、`index.html`、`style.css`：网页界面。
- `scripts/backtest_historical.py`：全市场历史策略回测主程序。
- `scripts/research_strategy_variants.py`：策略变体、成本和收益集中度审计。
- `scripts/prelaunch_event_study.py`：启动前事件研究。
- `scripts/discover_price_volume_patterns.py`：价量形态事件发现。
- `scripts/audit_adjustment_factor_continuity.py`：复权因子连续性审计。
- `.github/workflows/historical-strategy-backtest.yml`：全量历史回测。
- `.github/workflows/price-volume-discovery.yml`：价量事件发现。
- `.github/workflows/industry-leadership-research.yml`、`.github/workflows/stock-selection-research.yml`：行业与选股研究。
- 其他数据采集、分片合并和验证脚本仍属于数据管线，不因“精简”而删除。

## 2. 研究结果（按需、小范围读取）
| 文件 | 用途 | 读取规则 |
|---|---|---|
| `data/backtest-summary.json` | 历史策略汇总、样本外统计 | 先读顶层字段和单个策略，不读全文件 |
| `data/price-volume-discovery.json` | 全市场价量事件研究 | 禁止整份读取；只读指定信号、周期和样本外统计 |
| `data/research/industry-leadership.json` | 行业强弱研究 | 先读取摘要，不读取全量明细 |
| `data/research/strategy-variant-audit.json` | 策略变体审计 | 可优先完整读取 |
| `data/research/stock-selection.json` | 选股研究摘要 | 可按需读取 |
| `data/industry-history-summary.json` | 行业历史数据摘要 | 可按需读取 |
| `data/market-news-archive/latest.json` | 最新新闻归档索引 | 可优先读取 |
| `data/market-news-archive/*.json.gz` | 历史政策、新闻和市场快照 | 保留作事件背景证据；按单个日期/批次读取 |

## 3. 大型结果保存与清理原则
- 完整研究结果优先保存在 GitHub Actions Artifact；仓库只保留必要的轻量摘要。
- 不把逐笔交易、全量事件数组、原始行情数据复制进对话。
- 新回测先检查一个 Run 的状态和 Artifact 清单，再按需读取一个小文件或指定字段。
- 第98、99、100次回测（Run 48733368235、48751619938、48764491327）的研究方向和汇总结论保留在轻量报告中；对应的大型批量明细 Artifact 按用户要求清理，不删除全量行情底座或策略程序。
- 新的历史回测报告 Artifact 保留90天；后续如需缩短保留期，先确认不会影响复核。
- 删除任何仓库数据前，必须确认它不是唯一研究证据，也不是工作流输入、网页接口或构建依赖。

## 4. 龙行天下统一研究主线（事件驱动基本面联动）
1. **事件发现**：持续识别政策、新闻、公告、行业供需、技术突破、订单/招投标及突发变化；先核对原文、首次公开时间和事实等级。
2. **公司映射**：沿公司/子公司/产品/客户/供应链/业务分部验证真实敞口，区分主题沾边与直接受益。
3. **基本面传导**：追踪订单、价格、销量、成本、产能、交付、收入、利润和现金流，保留兑现条件与负面反证。
4. **预期差判断**：判断变化是否超出市场原有预期、是否已被股价和估值提前反映；未知则明确标记。
5. **资金与技术确认**：结合行业扩散、市场环境、成交/换手、相对强度、120/250日蓄势、假跌破修复和突破回踩，识别预启动与启动阶段。
6. **观察池与风险退出**：按证据阶段分层，不把入池当买入；用基本面证伪、事件反转、结构破坏、流动性和风险预算降级/退出。
7. **历史研究验证**：事件研究、匹配对照、单域基线、联动增量、消融、安慰剂及严格五关回测；未通过不得称为有效策略。

05策略作为对照组；07假跌破修复、08长期蓄势突破回踩及其他候选均须接受同一套样本外、成本、回撤、收益集中度和跨年份验证，不预设任何策略必胜。

## 5. 推荐读取顺序
1. 先读本索引。
2. 先读 `data/research/strategy-variant-audit.json` 等小型摘要。
3. 对 `backtest-summary.json` 和 `price-volume-discovery.json` 使用范围读取或在 Actions 中生成精简摘要。
4. 只有明确需要复核某笔交易/某个事件时，才从 Artifact 取对应明细。

## 6. 研究结论纪律
回测统计必须同时检查训练期、验证期、样本外、交易成本、收益集中度和回撤。单独样本外盈利、少量交易或少数大赢家贡献的结果，不得标记为稳定策略或实盘策略。

## 7. 政策—消息—基本面—资金—技术联动框架（新增主线）
按以下顺序阅读，禁止把页面展示、近期快照或技术标签误认为历史联动模型已经验证：

1. `data/research/LINKAGE-MODEL-FRAMEWORK-001.md`：联动研究总框架、路径假设、单域基线、交互项、消融、反证和严格验收。
2. `data/research/LINKAGE-DATA-DICTIONARY-001.md`：证券、事件、公司关联、点时财报、产业、行情、观察池和实验表字段规范。
3. `data/research/LINKAGE-EVENT-MAPPING-RULES-001.md`：事件关联公司L0-L4证据等级、业务传导、正负面和PIT规则。
4. `data/research/LINKAGE-SOURCE-COVERAGE-AUDIT-001.md`：现有仓库数据源静态盘点、可用边界和缺口。

当前可确认：有BaoStock历史行情采集/审计流程、月频行业历史采集脚本、近期新闻/政策/公告接口及多批新闻归档、当前资金流/龙虎榜等接口。当前不能确认：多年完整点时公告/政策/新闻/财报版本库、历史资金流全覆盖、公司—子公司—业务—产业链历史映射库。具体以覆盖审计报告为准。

数据状态和证据规则：
- 关键词命中最多是主题线索（L1），不是公司受益结论。
- 只有来源、首次公开时间、公司实体、业务传导和历史版本均可核验，才能进入相应严格PIT分析。
- 缺失、未覆盖、抓取失败、时间不确定必须分开标记。
- 失败实验和数据缺口保留，不降低既定严格五关。

机器可读结构约束：
- `schemas/linkage-event.schema.json`：规范化事件记录JSON Schema。
- `schemas/security-event-link.schema.json`：事件—证券关联JSON Schema；主题线索不得直接标记为已核验正面关联，模型建议必须人工复核。


## 8. 点时事件索引与来源登记
- `data/research/source-registry.json`：来源、字段、覆盖期、更新频率、发布时间证据、可靠性与未接入状态；同时给出六维数据覆盖状态。
- `scripts/build_pit_linkage.py`：从已保存快照生成标准事件记录；系统可知时间以真实 `captured_at_utc` 为准，未知/日期级发布时间不会伪装成精确时点。
- `.github/workflows/research-linkage-pit-audit.yml`：研究分支专用只读检查与90天 Artifact，不部署、不写入 main。
- 输出是历史可得证据索引，不是公司受益判定、完整PIT财务库或经验证的主升浪策略。

## 9. 运行时六维入口
- 首页日报将公告源的逐源成功状态和新闻、政策、题材、技术、资金、龙虎榜数据一并传入 `/api/report`。
- `/api/report` 通过证券代码归并候选，输出同股六维证据/缺失/冲突，不做六分数相加；候选最多8只按需调用 `/api/financial`。
- 财务读取要求 `REPORT_DATE <= asOf`、`NOTICE_DATE < asOf`，排除同日日期级发布并隔离分析日后 `UPDATE_DATE`。GitHub Actions 已对 002594 的2012Q1真实样本验证接口连通及后续更新隔离；其余表/年份/证券覆盖仍未知，缺失/部分/PIT_UNVERIFIED 均阻断启动确认。
- `.github/workflows/research-financial-pit-probe.yml` 是手动单样本真实接口探测，Artifact 明确把财务验证与完整历史链路验收分开。
- `/api/scan` 现在能读取250交易日底部窗口；浏览器自选代码最多15只补充逐日跟踪上下文。量价/换手是代理指标，不等于机构资金。
- 生命周期阶段迁移由六维结果与自选日线驱动，代码改为 Cloudflare D1 append-only 历史（`RESEARCH_LIFECYCLE_DB`）；必须配置研究/预览绑定并应用迁移，未配置或读写错误会在响应中明确返回，不作已持久化声明。缺少最新扫描会转为状态不确定，不推断退出。经过核实的公司主营业务/订单/供应链受益映射仍未接入，启动确认保持阻断。

机器可读结构约束：
- `schemas/linkage-event.schema.json`：规范化事件记录JSON Schema。
- `schemas/security-event-link.schema.json`：事件—证券关联JSON Schema；主题线索不得直接标记为已核验正面关联，模型建议必须人工复核。
