# 严格波段策略全市场验证报告

- 生成时间：2026-12-16T05:28:54.891916+00:00
- 研究分支：research/vcp-stage2-mainwave-v1
- 代码版本：`4aa46ade4fa8a7b32dd5b097fff127e9e5f1f7e1`
- Actions Run：`49726055903`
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
| `BTH_PIT_THRUST_V1` (`EXP-BTH-001`) | REJECTED | 1.212 / 33 / 0.104 / 0.024 | 0.087 / 4 / — / — | 1.365 / 6 / 0.0 / — | -2.0% / -2.04% | 5/14 |
| `MFLOW_ACCUM_V1` (`EXP-MFLOW-001`) | REJECTED | 0.767 / 2449 / 0.729 / 0.724 | 0.658 / 622 / 0.542 / 0.535 | 0.705 / 582 / 0.553 / 0.549 | -66.36% / -66.34% | 8/33 |
| `IRSMOM_RANK_V1` (`EXP-IRSMOM-001`) | REJECTED | 1.054 / 1251 / 0.968 / 0.942 | 0.705 / 411 / 0.555 / 0.533 | 0.717 / 381 / 0.538 / 0.52 | -19.41% / -19.25% | 11/20 |
| `GAP_RECLAIM_V1` (`EXP-GAP-REC-001`) | REJECTED | 0.605 / 2486 / 0.579 / 0.577 | 0.447 / 673 / 0.366 / 0.356 | 0.478 / 609 / 0.385 / 0.374 | -78.42% / -78.31% | 4/33 |
| `GAP_ACCEPT_V1` (`EXP-GAP-CONT-001`) | REJECTED | 0.74 / 2954 / 0.709 / 0.705 | 0.512 / 799 / 0.444 / 0.443 | 0.641 / 700 / 0.558 / 0.551 | -74.12% / -74.05% | 4/34 |
| `LOWVOL_REBALANCE_V1` (`EXP-LOWVOL-001`) | REJECTED | 1.096 / 3961 / 1.065 / 0.954 | 0.955 / 621 / 0.764 / 0.501 | 1.083 / 540 / 0.95 / 0.573 | -71.89% / -71.32% | 12/35 |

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

### `BTH_PIT_THRUST_V1` / `EXP-BTH-001`

- 895 个候选信号、22 个信号日；次日开盘可执行筛选 864 个，跳过 31 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.543 / 633 | 1.105 / 627 | 0.732 / 619 |
| 验证 | 0.207 / 136 | 0.18 / 136 | 0.361 / 136 |
| 样本外（已反复查看） | 0.721 / 94 | 2.387 / 94 | 2.466 / 94 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `MFLOW_ACCUM_V1` / `EXP-MFLOW-001`

- 136,702 个候选信号、4,585 个信号日；次日开盘可执行筛选 125,603 个，跳过 11,099 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 0.973 / 85538 | 1.07 / 84988 | 0.957 / 83998 |
| 验证 | 0.736 / 16150 | 0.754 / 16103 | 0.746 / 15883 |
| 样本外（已反复查看） | 0.67 / 22030 | 0.768 / 22030 | 0.869 / 22027 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `IRSMOM_RANK_V1` / `EXP-IRSMOM-001`

- 187,549 个候选信号、3,050 个信号日；次日开盘可执行筛选 180,212 个，跳过 7,337 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 1.058 / 102823 | 1.182 / 102017 | 1.147 / 100719 |
| 验证 | 0.829 / 39214 | 0.856 / 39163 | 0.902 / 38832 |
| 样本外（已反复查看） | 0.832 / 36428 | 0.914 / 36418 | 0.901 / 36409 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `GAP_RECLAIM_V1` / `EXP-GAP-REC-001`

- 59,054 个候选信号、3,752 个信号日；次日开盘可执行筛选 56,140 个，跳过 2,914 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 0.799 / 35507 | 0.86 / 35296 | 0.918 / 35001 |
| 验证 | 0.661 / 8511 | 0.65 / 8456 | 0.595 / 8350 |
| 样本外（已反复查看） | 0.753 / 11245 | 0.763 / 11223 | 0.734 / 11226 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `GAP_ACCEPT_V1` / `EXP-GAP-CONT-001`

- 52,183 个候选信号、3,858 个信号日；次日开盘可执行筛选 39,382 个，跳过 12,801 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 0.899 / 21683 | 1.031 / 21423 | 1.084 / 21300 |
| 验证 | 0.756 / 7068 | 0.749 / 7048 | 0.769 / 6999 |
| 样本外（已反复查看） | 0.87 / 10097 | 0.905 / 10118 | 0.767 / 10115 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

### `LOWVOL_REBALANCE_V1` / `EXP-LOWVOL-001`

- 5,257 个候选信号、282 个信号日；次日开盘可执行筛选 5,214 个，跳过 43 个。
| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |
|---|---:|---:|---:|
| 训练 | 0.995 / 3955 | 1.091 / 3959 | 1.09 / 3939 |
| 验证 | 0.348 / 639 | 0.911 / 640 | 0.956 / 619 |
| 样本外（已反复查看） | 0.351 / 540 | 0.656 / 540 | 1.328 / 540 |
- 轻筛限制：Fixed-horizon event screen uses next-session open and horizon close with baseline costs; it does not model portfolio overlap, delayed exits, capacity, or stop execution.

## 淘汰原因与年度分布

- **VCP_STAGE2_BASE_V1**：validation_2021_2023 PF 不达标 (0.896 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.698 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.698 < 1.05)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.991 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.976 < 1.05)；正收益年份占比不足 (48.0% < 70%)
  年度收益最佳/最差：2014 22.76% / 2022 -10.73%。
- **VCP_STAGE2_LEADER_TOP10**：validation_2021_2023 PF 不达标 (0.812 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.515 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.492 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.651 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.37 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.361 < 1.05)；正收益年份占比不足 (50.0% < 70%)
  年度收益最佳/最差：2014 14.55% / 2022 -7.4%。
- **VCP_STAGE2_TIGHT_H25**：validation_2021_2023 PF 不达标 (0.754 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.546 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.531 < 1.05)；out_of_sample_2024_plus 剔除Top5交易后失效 (1.016 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.935 < 1.05)；正收益年份占比不足 (52.4% < 70%)
  年度收益最佳/最差：2014 26.26% / 2022 -8.55%。
- **BTH_PIT_THRUST_V1**：train_1990_2020 样本量不足 (33 < 80)；train_1990_2020 剔除Top5交易后失效 (0.104 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.024 < 1.05)；validation_2021_2023 样本量不足 (4 < 25)；validation_2021_2023 PF 不达标 (0.087 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (None < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (None < 1.05)；out_of_sample_2024_plus 样本量不足 (6 < 25)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.0 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (None < 1.05)；正收益年份占比不足 (35.7% < 70%)
  年度收益最佳/最差：2017 1.07% / 2011 -0.57%。
- **MFLOW_ACCUM_V1**：train_1990_2020 PF 不达标 (0.767 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.729 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.724 < 1.05)；validation_2021_2023 PF 不达标 (0.658 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.542 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.535 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.705 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.553 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.549 < 1.05)；逐日盯市最大回撤超限 (-66.36% < -25.0%)；正收益年份占比不足 (24.2% < 70%)
  年度收益最佳/最差：2006 10.59% / 2018 -14.2%。
- **IRSMOM_RANK_V1**：train_1990_2020 PF 不达标 (1.054 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.968 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.942 < 1.05)；validation_2021_2023 PF 不达标 (0.705 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.555 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.533 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.717 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.538 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.52 < 1.05)；正收益年份占比不足 (55.0% < 70%)
  年度收益最佳/最差：2014 16.79% / 2016 -7.66%。
- **GAP_RECLAIM_V1**：train_1990_2020 PF 不达标 (0.605 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.579 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.577 < 1.05)；validation_2021_2023 PF 不达标 (0.447 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.366 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.356 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.478 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.385 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.374 < 1.05)；逐日盯市最大回撤超限 (-78.42% < -25.0%)；正收益年份占比不足 (12.1% < 70%)
  年度收益最佳/最差：2007 2.97% / 2022 -13.87%。
- **GAP_ACCEPT_V1**：train_1990_2020 PF 不达标 (0.74 < 1.15)；train_1990_2020 剔除Top5交易后失效 (0.709 < 1.05)；train_1990_2020 剔除Top5信号日后失效 (0.705 < 1.05)；validation_2021_2023 PF 不达标 (0.512 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.444 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.443 < 1.05)；out_of_sample_2024_plus PF 不达标 (0.641 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.558 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.551 < 1.05)；逐日盯市最大回撤超限 (-74.12% < -25.0%)；正收益年份占比不足 (11.8% < 70%)
  年度收益最佳/最差：2007 9.13% / 2023 -15.33%。
- **LOWVOL_REBALANCE_V1**：train_1990_2020 PF 不达标 (1.096 < 1.15)；train_1990_2020 剔除Top5信号日后失效 (0.954 < 1.05)；validation_2021_2023 PF 不达标 (0.955 < 1.15)；validation_2021_2023 剔除Top5交易后失效 (0.764 < 1.05)；validation_2021_2023 剔除Top5信号日后失效 (0.501 < 1.05)；out_of_sample_2024_plus PF 不达标 (1.083 < 1.15)；out_of_sample_2024_plus 剔除Top5交易后失效 (0.95 < 1.05)；out_of_sample_2024_plus 剔除Top5信号日后失效 (0.573 < 1.05)；逐日盯市最大回撤超限 (-71.89% < -25.0%)；正收益年份占比不足 (34.3% < 70%)
  年度收益最佳/最差：2007 89.14% / 2001 -22.0%。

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
- **BTH_PIT_THRUST_V1**：
  成本 80bps: REJECTED，OOS PF 1.251，MDD -2.08%。
  成本 100bps: REJECTED，OOS PF 1.183，MDD -2.12%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 1.365，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 1.365，参与率跳过 0 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.0023，MDD -2.0%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.0023，MDD -2.0%。
- **MFLOW_ACCUM_V1**：
  成本 80bps: REJECTED，OOS PF 0.671，MDD -70.53%。
  成本 100bps: REJECTED，OOS PF 0.654，MDD -74.66%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 0.705，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 0.705，参与率跳过 40 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 0.3843，MDD -66.36%。
  退市压力 writeoff_100pct: REJECTED，最终权益 0.377，MDD -66.36%。
- **IRSMOM_RANK_V1**：
  成本 80bps: REJECTED，OOS PF 0.709，MDD -24.77%。
  成本 100bps: REJECTED，OOS PF 0.644，MDD -28.51%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 0.717，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 0.717，参与率跳过 15 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 0.9868，MDD -19.51%。
  退市压力 writeoff_100pct: REJECTED，最终权益 0.9714，MDD -19.77%。
- **GAP_RECLAIM_V1**：
  成本 80bps: REJECTED，OOS PF 0.488，MDD -81.07%。
  成本 100bps: REJECTED，OOS PF 0.457，MDD -84.07%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 0.478，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 0.478，参与率跳过 1 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 0.2226，MDD -78.42%。
  退市压力 writeoff_100pct: REJECTED，最终权益 0.2226，MDD -78.42%。
- **GAP_ACCEPT_V1**：
  成本 80bps: REJECTED，OOS PF 0.621，MDD -78.9%。
  成本 100bps: REJECTED，OOS PF 0.615，MDD -81.24%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 0.641，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 0.641，参与率跳过 3 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 0.2645，MDD -74.12%。
  退市压力 writeoff_100pct: REJECTED，最终权益 0.2645，MDD -74.12%。
- **LOWVOL_REBALANCE_V1**：
  成本 80bps: REJECTED，OOS PF 0.936，MDD -75.59%。
  成本 100bps: REJECTED，OOS PF 0.85，MDD -77.37%。
  容量 aum_100m_5pct_part: REJECTED，OOS PF 1.083，参与率跳过 0 次。
  容量 aum_500m_5pct_part: REJECTED，OOS PF 1.01，参与率跳过 688 次。
  退市压力 writeoff_50pct: REJECTED，最终权益 1.2318，MDD -71.89%。
  退市压力 writeoff_100pct: REJECTED，最终权益 1.1853，MDD -71.89%。

## 结论与边界

- 当前五关全部通过的策略：**无**。未通过者均为 REJECTED，不构成有效策略。
- 2024 年以来样本外结果已被历史多轮研究反复查看；后续参数邻域实验仅属探索性，不应视作未触碰的独立确认集。策略过关前仍需预注册新假设及独立确认窗口。
- 当前覆盖是 BaoStock 沪深数据，北交所历史数据未纳入；ST、历史涨跌停规则、实际排队成交和历史费用仍不完整。成交量/涨跌停/复牌/退市均使用报告所述代理，结果不可解释为实盘保证。
- 任何数据勾稽失败、样本量不足、收益集中、成本/容量压力不通过或参数邻域不稳定，均不得宣称发现有效策略。
