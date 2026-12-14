# 龙行天下主升浪模型：全链路真实数据联通交接报告

- **交接日期 (UTC)**：2026-12-14
- **研究分支**：`research/vcp-stage2-mainwave-v1`（严禁合并或修改 `main` 与生产环境）
- **核心原则**：零硬编码标的映射、零固定技术指标/收益率、零假冒 `PASSED`，所有未覆盖环节如实标注 `PARTIAL` / `NOT_AVAILABLE` / `UNVERIFIED`。

---

## 一、 真实数据链路架构（`scripts/mainwave/`）

1. **统一数据字典与质量审计 (`scripts/mainwave/data_standard.py`)**：
   - 统一主键与元数据标准：`stock_code`, `industry_code`, `event_id`, `trade_date`, `announcement_date`, `source_id`, `acquisition_time`, `effective_time`, `confidence_level`, `data_version`。
   - 修正 `securities.csv` 的 UTF-8 BOM (`\ufeffcode`) 读取问题：核验 5,568 只 A 股（5,224 只在市 + 344 只退市/停用）。
2. **政策/新闻/公告连接器 (`scripts/mainwave/policy_events.py`)**：
   - 接入 `data/policy-events-history.json`（2012–2024 共 10 个经官网 HTTP 200 核验的历史政策事件）及 `data/market-news-archive/*.json.gz`（2026 年 12 月起增量归档），严格校验 `published_date <= asof_date`。
3. **PIT 历史行业与产业链 (`scripts/mainwave/pit_industry.py`)**：
   - 读取 241 个月末证监会行业快照（`2006-12-29` 至 `2026-12-10`，820,309 行），严格执行 `snapshot_date <= asof_date` 与 `updateDate <= asof_date`，并返回同行业历史同伴集合。
4. **公司真实受益证据 (`scripts/mainwave/beneficiary_evidence.py`)**：
   - 动态查询巨潮资讯 `topSearch/query` 获取 `orgId` 并分页拉取 `hisAnnouncement/query`（仅保留 `<= asof_date` 公告与定期报告 PDF 链接）；结合东方财富 `BusinessAnalysis/PageAjax` (`zygcfx`) 分产品/分行业营收占比（并强制受限于 `pit_financials` 中经 `NOTICE_DATE <= asof_date` 核验的最高报告期，杜绝季报未披露前偷看）。
   - 未覆盖年份或无结构化数据时如实降至 `C_PARTIAL` / `UNVERIFIED`。
5. **PIT 五维财务报表 (`scripts/mainwave/pit_financials.py`)**：
   - 接入 `RPT_F10_FINANCE_MAINFINADATA / GINCOME / GBALANCE / GCASHFLOW`，严格执行 `REPORT_DATE <= asof_date` 且 `NOTICE_DATE <= asof_date`，并对 `UPDATE_DATE > asof_date` 的事后重述标记 `restatement_after_asof_warning`。
6. **机构与资金流 (`scripts/mainwave/institutional_flow.py`)**：
   - 已接通真实 PIT 十大流通股东（`RPT_F10_EH_FREEHOLDERS`，基金/社保/险资/QFII 统计）、股东户数集中度（`RPT_F10_EH_HOLDERNUM`）与龙虎榜明细（`RPT_DAILYBILLBOARD_DETAILSNEW`，严格剥离未来收益列）。
   - **明确缺口 (`NOT_AVAILABLE`)**：全市场公募全部持仓历史、逐日北向个股历史流向与 Level-2 逐笔资金流在免费公开接口中缺失，状态如实标注 `PARTIAL`。
7. **全市场量价特征计算与真实交易模拟 (`scripts/mainwave/market_engine.py`)**：
   - 基于 1,876.7 万行日线（`1990-12-19` 至 `2026-12-08` 完整覆盖，`2026-12-09` 仅分片 18 的 262 只标的）与 65,534 条复权因子，严格按 `dividOperateDate <= trade_date` 执行因果向后复权。
   - 构建 `market_breadth_daily.csv`（8,781 个交易日因果 `B20/B60` 与涨跌停统计）及 PIT 行业同伴强度中位数。
   - 真实计算 120/250 日整理宽度、VCP 收缩序列、假跌破收复、均线结构与量比，并由 `radar_signal.py` 生成四层雷达（`MAIN_WAVE_CONFIRMATION / OBSERVATION_POOL / PRE_LAUNCH_RADAR / RISK_WARNING`）。
   - 模拟盘严格执行 T+1 开盘入场、跳过一字涨停板、跌停/停牌顺延卖出、历史印花税分段（2023-08-28 前 10bps / 后 5bps）+ 佣金 + 滑点，输出真实 20/60/120 日净收益、MFE、MAE 与 MDD。

---

## 二、 阶段验证实测摘要（10 个跨行业跨年份案例 + 15 项自动化测试）

- **阶段一（2 个基准案例）与阶段二（10 个跨行业案例）**：详见 `data/research/STAGE1-REAL-CHAIN-REPORT.json`、`data/research/STAGE2-10CASES-REAL-CHAIN.json` 与 `data/research/FULL-CHAIN-ACCEPTANCE-REPORT.md`。
  - **正例验证**：`sh.600584` 长电科技 (`2014-09-24`，芯片封测营收占 95.24%) -> `MAIN_WAVE_CONFIRMATION` -> 120 日 T+1 净收益 `+40.51%`；`sz.300024` 机器人 (`2015-05-19`) -> `+27.66%` (20 日)；`sz.000099` 中信海直 (`2024-04-01`) -> `+30.75%` (20 日)。
  - **风险/证伪验证**：`sz.002594` 比亚迪 (`2012-07-09` 净利同比 -89.86% 且大盘 `B60=24.58% RISK_OFF`) 被实时预警 `RISK_WARNING`，随后 60 日实际回撤 `-22.56%`；`sz.000401` 金隅冀东 (`2017-04-01` 雄安) 因连续一字涨停跳过 8 个无法买入交易日并于 `2017-04-17` 开板入场，实际净收益 `-31.53%`；`sz.002030` 达安基因匹配国家水网规划被真实反例捕获为 `UNVERIFIED`。
- **自动化测试与错误注入 (`scripts/test_mainwave_pipeline.py`)**：15 项真实单元测试与错误注入（未来财报披露日、未来行业快照、无解代码 `invalid.999999`、重复交易日、缺失行情、`zygcfx` 披露期防偷看、T+1 涨跌停顺延与拆股连续性）全部通过。
- **已知数据缺口**：
  1. 北交所历史退市数据缺失（`manifest.json`: `partial_bse_coverage`）。
  2. `data/market-news-archive/` 仅覆盖 2026 年 12 月以后日常资讯，更早期日常新闻舆情仍依赖事件清单 + 巨潮公告。
  3. 完整公募季报持仓与 Level-2 资金流为 `NOT_AVAILABLE`。
