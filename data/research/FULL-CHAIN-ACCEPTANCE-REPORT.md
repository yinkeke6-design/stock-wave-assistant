# 龙行天下主升浪模型：全链路真实数据联通与验收报告

- **生成时间 (UTC)**：2026-12-14T11:58:35.211364+00:00
- **研究分支**：`research/vcp-stage2-mainwave-v1`
- **总验收状态**：`VERIFIED_WITH_EXPLICIT_GAPS`
- **自动化测试**：运行 15 项，失败 0，异常 0，跳过 0

## 一、 真实数据底座与诚实缺口说明

- **全市场日线与证券主表**：5,568 只 A 股（含 344 只退市/停用标的），完整跨市场日期覆盖 `1990-12-19` 至 `2026-12-08`（`2026-12-09` 仅含分片18的 262 只标的）；北交所历史退市覆盖为 `NOT_AVAILABLE`（`partial_bse_coverage`）。
- **历史行业快照**：241 个月末证监会行业快照（`2006-12-29` 至 `2026-12-10`，820,309 行），严格执行 `snapshot_date <= asof_date`。
- **真实受益证据**：无任何硬编码股票映射；实时读取巨潮历史公告（动态 `orgId`）与东方财富 `zygcfx`（按 `NOTICE_DATE` 对齐截点防止季报未披露前偷看），并对未覆盖年份如实标注 `C_PARTIAL` 或 `UNVERIFIED`。
- **机构与资金流**：状态为 `PARTIAL`——已接入 PIT 十大流通股东（含基金/社保/险资）、股东户数筹码集中度及龙虎榜（剔除未来收益列）；全市场公募全部持仓历史、逐日北向及逐笔资金流明确标注 `NOT_AVAILABLE`，绝不用成交额代理冒充机构资金。

## 二、 10 个跨行业跨年份历史案例真实链路运行结果

| 案例 | 代码 | 名称 | 事件日期 | PIT行业(快照日) | 受益认定 | 财报披露日 | 雷达分层 | T+1入场(跳过涨停) | 20日净收益 | 60日净收益 | 120日净收益 | 120日MDD |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CASE-01 | sz.002594 | 比亚迪 | 2012-07-09 | 制造业-其他制造业-其他制造业 (2012-06-29) | PRODUCT_TECH_RELATED (C_PARTIAL) | 2012-04-26 | RISK_WARNING | 2012-07-10 (0) | -19.79% | -22.56% | 4.42% | -28.8% |
| CASE-02 | sh.600584 | 长电科技 | 2014-09-24 | C39计算机、通信和其他电子设备制造业 (2014-08-29) | DIRECT_BUSINESS (A_VERIFIED) | 2014-08-28 | MAIN_WAVE_CONFIRMATION | 2014-09-25 (0) | 0.57% | 6.39% | 40.51% | -14.12% |
| CASE-03 | sz.300024 | 机器人 | 2015-05-19 | C34通用设备制造业 (2015-04-30) | DISCLOSED_ORDER (B_AUTHORITATIVE) | 2015-04-27 | MAIN_WAVE_CONFIRMATION | 2015-05-20 (0) | 27.66% | 6.64% | 10.18% | -62.26% |
| CASE-04 | sh.600276 | 恒瑞医药 | 2015-08-19 | C27医药制造业 (2015-07-31) | DIRECT_BUSINESS (A_VERIFIED) | 2015-04-18 | OBSERVATION_POOL | 2015-08-20 (0) | -2.3% | 6.86% | -0.99% | -20.37% |
| CASE-05 | sz.000401 | 金隅冀东 | 2017-04-01 | C30非金属矿物制品业 (2017-03-31) | DISCLOSED_ORDER (B_AUTHORITATIVE) | 2017-03-23 | OBSERVATION_POOL | 2017-04-17 (8) | -31.53% | -38.33% | -39.14% | -46.19% |
| CASE-06 | sh.600406 | 国电南瑞 | 2018-09-08 | I65软件和信息技术服务业 (2018-08-31) | PRODUCT_TECH_RELATED (C_PARTIAL) | 2018-08-28 | RISK_WARNING | 2018-09-10 (0) | -4.61% | 10.11% | 24.0% | -9.62% |
| CASE-07 | sz.000063 | 中兴通讯 | 2019-06-06 | C39计算机、通信和其他电子设备制造业 (2019-05-31) | PRODUCT_TECH_RELATED (C_PARTIAL) | 2019-04-30 | RISK_WARNING | 2019-06-10 (0) | 7.97% | -1.74% | 2.65% | -18.13% |
| CASE-08 | sh.601012 | 隆基绿能 | 2021-10-24 | C38电气机械和器材制造业 (2021-09-30) | DIRECT_BUSINESS (A_VERIFIED) | 2021-08-31 | OBSERVATION_POOL | 2021-10-25 (0) | 8.57% | -6.35% | -26.29% | -37.54% |
| CASE-09 | sz.002030 | 达安基因 | 2023-05-29 | C27医药制造业 (2023-04-28) | UNVERIFIED (NOT_AVAILABLE) | 2023-04-29 | RISK_WARNING | 2023-05-30 (0) | -9.61% | -14.06% | -1.04% | -14.85% |
| CASE-10 | sz.000099 | 中信海直 | 2024-04-01 | G56航空运输业 (2024-03-29) | DIRECT_BUSINESS (A_VERIFIED) | 2024-03-19 | MAIN_WAVE_CONFIRMATION | 2024-04-02 (0) | 30.75% | -7.77% | 0.04% | -42.77% |

## 三、 15 项实测与错误注入验收明细

- `test_01_pit_future_isolation_blocks_future_policy_and_financial`: **PASSED**
- `test_02_historical_industry_blocks_future_snapshots`: **PASSED**
- `test_03_real_industry_shards_pit_byd_and_changdian`: **PASSED**
- `test_04_securities_master_utf8_bom_and_delisted_present`: **PASSED**
- `test_05_duplicate_bar_dates_raise_error`: **PASSED**
- `test_06_missing_price_series_returns_blocked_and_not_available`: **PASSED**
- `test_07_bogus_ticker_beneficiary_is_unverified`: **PASSED**
- `test_08_causal_back_adjust_factor_continuity`: **PASSED**
- `test_09_t_plus_1_limit_up_skip_and_limit_down_deferral`: **PASSED**
- `test_10_technical_features_respond_to_real_bars`: **PASSED**
- `test_11_radar_signal_distinguishes_risk_and_confirmation`: **PASSED**
- `test_12_historical_stamp_tax_regime`: **PASSED**
- `test_13_code_normalization_and_error_assertions`: **PASSED**
- `test_14_beneficiary_zygcfx_respects_disclosed_report_date_guard`: **PASSED**
- `test_15_stage2_real_report_counterexample_and_limit_up_invariants`: **PASSED**
