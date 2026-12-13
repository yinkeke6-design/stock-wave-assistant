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
| `data/research/rigorous-wave-validation.json` / `.md` | 全市场五关验证的机器可读结果与简明报告 | 同时核对实验参数、运行/数据来源、行数勾稽和 `any_strategy_passed`；Actions 成功不代表策略过关 |
| `data/industry-history-summary.json` | 行业历史数据摘要 | 可按需读取 |
| `data/market-news-archive/latest.json` | 最新新闻归档索引 | 可优先读取 |
| `data/market-news-archive/*.json.gz` | 历史政策、新闻和市场快照 | 保留作事件背景证据；按单个日期/批次读取 |

## 3. 大型结果保存与清理原则
- 完整研究结果优先保存在 GitHub Actions Artifact；仓库只保留必要的轻量摘要。
- 不把逐笔交易、全量事件数组、原始行情数据复制进对话。
- 新回测先检查一个 Run 的状态和 Artifact 清单，再按需读取一个小文件或指定字段。
- 第98、99、100次回测（Run 48733368235、48751619938、48764491327）的研究方向和汇总结论保留在轻量报告中；对应的大型批量明细 Artifact 按用户要求清理，不删除全量行情底座或策略程序。
- 上述 Run ID 是 GitHub Actions 运行标识，不是可复用的策略实验编号；已检索当前受跟踪报告，未找到独立编号“103”的记录。不得用 Actions 序号补造实验编号。严格全市场验证从 2026-12-13 起以 `{workflow_run_id}-{strategy_id}` 记录实验。
- 新的历史回测报告 Artifact 保留90天；后续如需缩短保留期，先确认不会影响复核。
- 删除任何仓库数据前，必须确认它不是唯一研究证据，也不是工作流输入、网页接口或构建依赖。

## 4. 龙行天下统一研究主线
1. 政策新闻识别方向，行业强弱与市场宽度过滤。
2. 连续横盘约120个交易日自动进入观察池，不等于买入信号。
3. 识别假跌破、快速收复、量价收缩与突破回踩。
4. 评估主升浪启动条件，分阶段试探/加仓。
5. 用趋势破坏、波动和风险预算动态退出。

05策略作为对照组；07假跌破修复、08长期蓄势突破回踩及其他候选均须接受同一套样本外、成本、回撤、收益集中度和跨年份验证，不预设任何策略必胜。

## 5. 推荐读取顺序
1. 先读本索引。
2. 先读 `data/research/strategy-variant-audit.json` 等小型摘要。
3. 对 `backtest-summary.json` 和 `price-volume-discovery.json` 使用范围读取或在 Actions 中生成精简摘要。
4. 只有明确需要复核某笔交易/某个事件时，才从 Artifact 取对应明细。

## 6. 研究结论纪律

回测统计必须同时检查训练期、验证期、样本外、交易成本、收益集中度和回撤。单独样本外盈利、少量交易或少数大赢家贡献的结果，不得标记为稳定策略或实盘策略。

报告中的跨训练/验证/样本外边界交易不得计入任一阶段的 PF；须单独记录数量。日线原始行的无效键、重复、非法 OHLCV、证券主表/生命周期不匹配及有效行情分类必须互斥，分类合计等于原始行数，特征行数等于有效行情行数。

2024 年以来数据已被历史研究反复用于候选筛选，不再是未触碰的独立确认集。基于这些结果调整参数的实验只能作为探索；要声称发现稳健策略，必须预注册新假设并安排未被反复查看的未来/独立确认窗口。
