# 严格波段策略全市场验证报告

- 生成时间：2026-12-13T15:09:18.062817+00:00
- 研究分支：research/rigorous-wave-v4
- 代码版本：`197be3c0d561d55214cc1488a77d97c69689495c`
- Actions Run：`49125369467`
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
| `BTH_PIT_THRUST_V1` (`EXP-BTH-001`) | REJECTED | 1.212 / 33 / 0.104 / 0.024 | 0.087 / 4 / — / — | 1.365 / 6 / 0.0 / — | -2.0% / -2.04% | 5/14 |
| `BTH_PIT_THRUST_D15` (`EXP-BTH-001-D15`) | REJECTED | 0.383 / 20 / 0.014 / 0.0 | 0.0 / 2 / — / — | 0.0 / 4 / — / — | -2.13% / -2.08% | 1/10 |
| `BTH_PIT_THRUST_H25` (`EXP-BTH-001-H25`) | REJECTED | 1.132 / 33 / 0.202 / 0.081 | 0.087 / 4 / — / — | 1.466 / 6 / 0.0 / — | -1.94% / -1.99% | 5/14 |

## 预注册实验的事件级轻筛

以下固定持有期事件筛选仅用于决定是否值得进行组合回测；正式结论以含仓位、止损、滑点、T+1、涨跌停及停牌处理的组合回测为准。

### `BTH_PIT_THRUST_V1` / `EXP-BTH-001`

- 895 个候选信号、22 个信号日；次日开盘可执行筛选 864 个，跳过 31 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.543 / 633 | 1.105 / 627 | 0.732 / 619 |
| 验证 | 0.207 / 136 | 0.18 / 136 | 0.361 / 136 |
| 样本外（已反复查看） | 0.721 / 94 | 2.387 / 94 | 2.466 / 94 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `BTH_PIT_THRUST_D15` / `EXP-BTH-001-D15`

- 436 个候选信号、13 个信号日；次日开盘可执行筛选 421 个，跳过 15 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.223 / 256 | 1.737 / 255 | 2.838 / 250 |
| 验证 | 0.178 / 72 | 0.09 / 72 | 0.254 / 72 |
| 样本外（已反复查看） | 0.719 / 92 | 2.348 / 92 | 2.382 / 92 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `BTH_PIT_THRUST_H25` / `EXP-BTH-001-H25`

- 895 个候选信号、22 个信号日；次日开盘可执行筛选 864 个，跳过 31 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.543 / 633 | 1.105 / 627 | 0.732 / 619 |
| 验证 | 0.207 / 136 | 0.18 / 136 | 0.361 / 136 |
| 样本外（已反复查看） | 0.721 / 94 | 2.387 / 94 | 2.466 / 94 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

## 淘汰原因与年度分布

- **BTH_PIT_THRUST_V1**：train_1990_2020 样本量不足 (33 < 80)；train_1990_2020 剔除Top5交易后失效 (0.104 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.024 < 1.05)；validation_2021_2023 样本量不足 (4 < 25)；validation_2021_2023 PF 不达标 (0.087 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (None < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (None < 1.05)；out_of_sample_2024_plus 样本量不足 (6 < 25)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.0 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (None < 1.05)；正收益年份占比不足 (35.7% < 70%)
  年度收益最佳/最差：2017 1.07% / 2011 -0.57%。
- **BTH_PIT_THRUST_D15**：train_1990_2020 样本量不足 (20 < 80)；train_1990_2020 PF 不达标 (0.383 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.014 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.0 < 1.05)；validation_2021_2023 样本量不足 (2 < 25)；validation_2021_2023 PF 不达标 (0.0 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (None < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (None < 1.05)；out_of_sample_2024_plus 样本量不足 (4 < 25)；out_of_sample_2024_plus PF 不达标 (0.0 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (None < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (None < 1.05)；正收益年份占比不足 (10.0% < 70%)
  年度收益最佳/最差：2009 0.34% / 2011 -0.57%。
- **BTH_PIT_THRUST_H25**：train_1990_2020 样本量不足 (33 < 80)；train_1990_2020 PF 不达标 (1.132 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.202 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.081 < 1.05)；validation_2021_2023 样本量不足 (4 < 25)；validation_2021_2023 PF 不达标 (0.087 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (None < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (None < 1.05)；out_of_sample_2024_plus 样本量不足 (6 < 25)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.0 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (None < 1.05)；正收益年份占比不足 (35.7% < 70%)
  年度收益最佳/最差：2017 0.93% / 2011 -0.45%。

## 成本、容量与参数邻域

- **BTH_PIT_THRUST_V1**：
  成本 80bps: REJECTED，OOS PF 1.251，MDD -2.08%。
  成本 100bps: REJECTED，OOS PF 1.183，MDD -2.12%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 1.365，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 1.365，参与率跳过 0 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.0023，MDD -2.0%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.0023，MDD -2.0%。

## 结论与边界

- 当前五关全部通过的策略：**无**。未通过者均为 REJECTED，不构成有效策略。
- 2024 年以来样本外结果已被历史多轮研究反复查看；后续参数邻域实验仅属探索性，不应视作未触碰的独立确认集。策略过关前仍需预注册新假设及独立确认窗口。
- 当前覆盖是 BaoStock 沪深数据，北交所历史数据未纳入；ST、历史涨跌停规则、实际排队成交和历史费用仍不完整。成交量/涨跌停/复牌/退市均使用报告所述代理，结果不可解释为实盘保证。
- 任何数据勾稽失败、样本量不足、收益集中、成本/容量压力不通过或参数邻域不稳定，均不得宣称发现有效策略。
