# 龙行天下研究文件索引

本仓库按“程序代码 / 轻量摘要 / 大型研究明细”分层。不要一次性读取整个 `data/` 目录或大型 JSON。

## 1. 核心程序（优先读取）
- `app.js`、`index.html`、`style.css`：网页界面。
- `scripts/backtest_historical.py`：历史策略回测主程序。
- `scripts/research_strategy_variants.py`：策略变体与收益集中度审计。
- `scripts/prelaunch_event_study.py`：启动前事件研究。
- `scripts/discover_price_volume_patterns.py`：价量形态事件发现。
- `.github/workflows/historical-strategy-backtest.yml`：历史策略回测工作流。
- `.github/workflows/price-volume-discovery.yml`：价量事件发现工作流。

## 2. 研究结果（按需、小范围读取）
| 文件 | 当前约大小 | 用途 | 读取规则 |
|---|---:|---|---|
| `data/backtest-summary.json` | 1.1 MB | 历史回测汇总及样本明细 | 先读顶层字段和单个策略，不读全文件 |
| `data/price-volume-discovery.json` | 6.3 MB | 全市场价量事件研究 | 禁止整份读取；只读指定信号、周期和样本外统计 |
| `data/research/industry-leadership.json` | 789 KB | 行业强弱研究 | 先读取摘要，不读取全量明细 |
| `data/research/strategy-variant-audit.json` | 15 KB | 策略变体审计 | 可优先完整读取 |
| `data/research/stock-selection.json` | 30 KB | 选股研究摘要 | 可按需读取 |
| `data/industry-history-summary.json` | 64 KB | 行业历史数据摘要 | 可按需读取 |
| `data/market-news-archive/latest.json` | 2 KB | 最新新闻归档索引 | 可优先读取 |
| `data/market-news-archive/*.json.gz` | 多个压缩文件 | 历史新闻批次 | 不要批量解压或一次性读取 |

## 3. 大型结果的保存原则
- 完整研究结果优先保存在 GitHub Actions Artifact（当前工作流保留期按各工作流配置），仓库只保留必要的轻量摘要。
- 不把逐笔交易、全量事件数组、原始行情数据复制进对话。
- 新回测先检查一个 Run 的状态和 Artifact 清单，再按需读取一个小文件或指定字段。
- 历史 Run 98、99、100（48733368235、48751619938、48764491327）已完成；不为整理文件而重跑，也不删除其 Artifact。
- 删除任何历史文件或 Artifact 前，必须先核实具体路径/Artifact ID，并确认它不是唯一研究证据。

## 4. 推荐的读取顺序
1. 先读本索引。
2. 先读 `data/research/strategy-variant-audit.json` 等小型摘要。
3. 对 `backtest-summary.json` 和 `price-volume-discovery.json` 使用范围读取或在 Actions 中生成精简摘要。
4. 只有明确需要复核某笔交易/某个事件时，才从 Artifact 取对应明细。

## 5. 当前研究结论提醒
回测统计必须同时检查训练期、验证期、样本外、交易成本、收益集中度和回撤。单独样本外盈利、少量交易或少数大赢家贡献的结果，不得标记为稳定策略或实盘策略。
