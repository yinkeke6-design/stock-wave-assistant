# 严格波段策略全市场验证报告

- 生成时间：2026-12-16T04:51:05.662969+00:00
- 研究分支：research/vcp-stage2-mainwave-v1
- 代码版本：`9b606d472eea4f8abc118eadfc18397c12da531a`
- Actions Run：`49720896679`
- 行情数据 Run：`48123450347`；行业数据 Run：`48382524277`

## 数据与审计

- 5,568 只证券，18,767,273 条有效日线，范围 1990-12-19 至 2026-12-09；证券主表含 344 只退市或非活跃证券。
- 原始行 18,767,277；互斥分类总数 18,767,277（勾稽：通过）；特征行 18,767,273，有效行情行 18,767,273。
- 清洗分类：无效键 0；重复日线 0；非法 OHLCV 4；证券主表/生命周期不匹配 0。
- 默认 1x 复权因子行 15,848；点时行业特征行 11,549,150。

## 五关与样本外结果

每格依次为 PF / 成交数 / 剔除 Top 5 交易 PF / 剔除 Top 5 信号日 PF；跨样本边界交易不计入该阶段 PF，并单独列出。

| 策略 / 实验 | 状态 | 训练集 | 验证集 | 样本外 | 收盘/盘中 MDD | 正收益年份 |
|---|---|---:|---:|---:|---:|---:|
| `VCP_STAGE2_BASE_V1` (`EXP-VCP-001`) | REJECTED | 1.195 / 594 / 1.08 / 1.071 | 0.896 / 242 / 0.698 / 0.698 | 1.305 / 214 / 0.991 / 0.976 | -17.8% / -17.05% | 12/25 |
| `VCP_STAGE2_LEADER_TOP10` (`EXP-VCP-001-LEADER`) | REJECTED | 1.522 / 249 / 1.26 / 1.213 | 0.812 / 122 / 0.515 / 0.492 | 0.651 / 136 / 0.37 / 0.361 | -21.95% / -21.65% | 9/18 |
| `VCP_STAGE2_TIGHT_H25` (`EXP-VCP-001-H25`) | REJECTED | 1.615 / 290 / 1.402 / 1.379 | 0.754 / 140 / 0.546 / 0.531 | 1.344 / 136 / 1.016 / 0.935 | -21.99% / -21.28% | 11/21 |

## 预注册实验的事件级轻筛

以下固定持有期事件筛选仅用于决定是否值得进行组合回测；正式结论以含仓位、止损、滑点、T+1、涨跌停及停牌处理的组合回测为准。

### `VCP_STAGE2_BASE_V1` / `EXP-VCP-001`

- 5,617 个候选信号、1,129 个信号日；次日开盘可执行筛选 5,583 个，跳过 34 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.083 / 2929 | 1.539 / 2925 | 1.799 / 2900 |
| 验证 | 0.671 / 995 | 1.018 / 995 | 0.848 / 983 |
| 样本外（已反复查看） | 1.061 / 1629 | 1.26 / 1628 | 1.475 / 1628 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `VCP_STAGE2_LEADER_TOP10` / `EXP-VCP-001-LEADER`

- 1,090 个候选信号、487 个信号日；次日开盘可执行筛选 1,081 个，跳过 9 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.113 / 463 | 1.557 / 465 | 1.616 / 463 |
| 验证 | 0.528 / 221 | 0.931 / 221 | 0.791 / 218 |
| 样本外（已反复查看） | 0.995 / 387 | 1.183 / 387 | 1.119 / 386 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `VCP_STAGE2_TIGHT_H25` / `EXP-VCP-001-H25`

- 2,041 个候选信号、661 个信号日；次日开盘可执行筛选 2,033 个，跳过 8 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.005 / 983 | 1.537 / 981 | 1.69 / 976 |
| 验证 | 0.798 / 387 | 1.414 / 387 | 1.011 / 380 |
| 样本外（已反复查看） | 1.027 / 651 | 1.306 / 651 | 1.668 / 650 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

## 淘汰原因与年度分布

- **VCP_STAGE2_BASE_V1**：validation_2021_2023 PF 不达标 (0.896 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.698 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.698 < 1.05)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.991 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.976 < 1.05)；正收益年份占比不足 (48.0% < 70%)
  年度收益最佳/最差：2014 22.76% / 2022 -10.73%。
- **VCP_STAGE2_LEADER_TOP10**：validation_2021_2023 PF 不达标 (0.812 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.515 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.492 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.651 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.37 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.361 < 1.05)；正收益年份占比不足 (50.0% < 70%)
  年度收益最佳/最差：2014 14.55% / 2022 -7.4%。
- **VCP_STAGE2_TIGHT_H25**：validation_2021_2023 PF 不达标 (0.754 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.546 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.531 < 1.05)；out_of_sample_2024_plus 剔除Top5交易后失效 (1.016 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.935 < 1.05)；正收益年份占比不足 (52.4% < 70%)
  年度收益最佳/最差：2014 26.26% / 2022 -8.55%。

## 成本、容量与参数邻域

- **VCP_STAGE2_BASE_V1**：
  成本 80bps: REJECTED，OOS PF 1.146，MDD -23.86%。
  成本 100bps: REJECTED，OOS PF 1.064，MDD -28.57%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 1.305，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 1.27，参与率跳过 61 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.1896，MDD -19.55%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.1485，MDD -22.33%。
- **VCP_STAGE2_LEADER_TOP10**：
  成本 80bps: REJECTED，OOS PF 0.585，MDD -28.52%。
  成本 100bps: REJECTED，OOS PF 0.587，MDD -30.66%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 0.651，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 0.65，参与率跳过 18 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.0537，MDD -21.95%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.0537，MDD -21.95%。
- **VCP_STAGE2_TIGHT_H25**：
  成本 80bps: REJECTED，OOS PF 1.2，MDD -25.24%。
  成本 100bps: REJECTED，OOS PF 1.108，MDD -27.27%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 1.345，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 1.281，参与率跳过 26 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.2343，MDD -21.99%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.1917，MDD -21.99%。

## 结论与边界

- 当前五关全部通过的策略：**无**。未通过者均为 REJECTED，不构成有效策略。
- 2024 年以来样本外结果已被历史多轮研究反复查看；后续参数邻域实验仅属探索性，不应视作未触碰的独立确认集。策略过关前仍需预注册新假设及独立确认窗口。
- 当前覆盖是 BaoStock 沪深数据，北交所历史数据未纳入；ST、历史涨跌停规则、实际排队成交和历史费用仍不完整。成交量/涨跌停/复牌/退市均使用报告所述代理，结果不可解释为实盘保证。
- 任何数据勾稽失败、样本量不足、收益集中、成本/容量压力不通过或参数邻域不稳定，均不得宣称发现有效策略。
