# 龙行天下主升浪模型：全链路真实数据联通与工程审计交接报告

- **更新日期 (UTC)**：2026-12-14
- **研究分支**：`research/vcp-stage2-mainwave-v1`（严禁合并或修改 `main` 与生产环境）
- **核心原则**：零硬编码标的映射、零固定技术指标/收益率、零假冒 `PASSED`，所有 `PARTIAL` / `UNVERIFIED` / `NOT_AVAILABLE` 环节均实事求是暴露，绝不计数为完全打通。

---

## 一、 10 项专项审计与整改落地摘要

1. **修复市场宽度与提取统计归零 (`stocks_extracted > 0`)**：
   - 修正 `scripts/mainwave/market_engine.py`，无论冷启动或命中缓存，均真实读取 `market_breadth_daily.csv`（`8,781` 个交易日，`1990-12-19` 至 `2026-12-09`，最高活跃标的 `5,221` 只）与本地标的文件数。Stage 1 报告核验 `stocks_extracted=58`，Stage 2 报告核验 `stocks_extracted=130`，扫描 `18,767,277` 条日线。
2. **消除硬编码 `/tmp` 路径依赖与全新 Runner 恢复验证**：
   - `scripts/mainwave/data_standard.py` 按 `环境变量 -> 仓库相对目录 -> /tmp` 降级解析路径；已在零缓存目录与 GitHub Actions `ubuntu-latest` 全新环境中验证完整冷启动恢复。
3. **扩充历史政策档案馆 (`data/policy-events-history.json`)**：
   - 从 10 个事件扩充至 **22 个 HTTP 200 实测核验的官方政策原文（2012-07-09 至 2026-07-09）**，涵盖上海自贸区、一带一路、互联网+、科创板实施意见、海南自贸港、东数西算、数据二十条、大规模设备更新、新“国九条”、人工智能+、十五五碳达峰等，全部保留原文 URL 与公开日期。
4. **历史新闻与公告接口实测审计 (`scripts/mainwave/news_sources_probe.py`)**：
   - 生成 `data/research/NEWS-ANNOUNCEMENT-SOURCE-AUDIT.json`：实测验证**巨潮 `hisAnnouncement/query`（2012+，可取全文 PDF）**与**东方财富 `np-anotice-stock`（2012+，元数据）**可历史回溯；实测确认**新浪财经滚动 (`feed.mix.sina.com.cn`)** 与 **央视检索 (`search.cctv.com/ifsearch.php`)** 仅支持近期有限分页，不具备 2012–2023 多年历史回溯能力（如实记录为公开源缺口）。
5. **PIT 财务与事后重述泄漏审计 (`scripts/mainwave/pit_financials.py`)**：
   - 严格强制 `NOTICE_DATE <= asof_date` 与 `REPORT_DATE <= asof_date`，拒绝缺失 `NOTICE_DATE` 记录；针对东方财富 `RPT_F10_FINANCE_*` 存在的 `UPDATE_DATE > asof_date`（通常为次年年报对比期同步或重述时间戳），输出逐表 `pit_audit` 与 `restatement_risk_note` 明示风险。
6. **受益公司公告正文与业务细节提取 (`scripts/mainwave/beneficiary_evidence.py`)**：
   - 接入 Ghostscript (`gs -sDEVICE=txtwrite`) 真实下载并提取巨潮历史 PDF 公告/募集说明书/定期报告正文，统计真实正文关键词命中 (`body_keyword_hits`) 与原文摘录 (`body_excerpt`)；对早期字体编码异常或扫描件 PDF 诚实标注 `FONT_OR_SCAN_UNREADABLE`（如 `600584` 早期担保公告及页眉重复过滤），不假冒已解析正文。
7. **机构持仓与龙虎榜 PIT 与未来列审计 (`scripts/mainwave/institutional_flow.py`)**：
   - 拆分纯过滤函数 `filter_freeholders_pit`、`filter_holdernum_pit`、`filter_lhb_pit` 并输出 `pit_audit`：实测拦截未披露季报（如 `002594@2012-07-09` 拦截 11 条 `2012-06-30` 季报行）、强制剔除 `D1_..D30_` 未来收益列，并排除无 `NOTICE_DATE` 的 `RPT_F10_EH_HOLDERS`；明确保持 `status="PARTIAL"`。
8. **行情复权连续性与板块涨跌停规则审计 (`scripts/mainwave/market_engine.py`)**：
   - 按制度生效日细化 `_limit_threshold_pct`：创业板 `sz.300/301` 于 `2020-08-24` 前按 `10%`、当日及之后按 `20%`；科创板 `sh.688/689` 按 `20%`；北交所 `bj.` 按 `30%`；主板 ST 按 `5%`。验证 `sz.002594`、`sz.300024`、`sz.002030` 等拆股除权日 `causal_back_factor` 平滑连续。
9. **20 项真实测试执行与全量日志留档 (`scripts/test_mainwave_pipeline.py`)**：
   - 全量测试增至 **20 项**（含重述审计、机构未来列过滤、创业板 2020-08-24 涨跌停切换、PDF 正文提取、Stage 1/2 溯源与 `PARTIAL` 诚实约束），真实运行日志完整保存于 `data/research/TEST-EXECUTION-LOG.txt`。
10. **报告全链路原生溯源与 `PARTIAL` 严禁计数为完全打通 (`scripts/run_mainwave_pipeline.py`)**：
    - Stage 1 与 Stage 2 报告新增逐案例 `raw_data_lineage`、`overall_chain_status`（如 `PARTIAL_INSTITUTIONAL_GAP` / `PARTIAL_UNVERIFIED_BENEFICIARY`）、`full_8layer_complete: false` 及 `linkage_honesty_summary`（明确 `full_8layer_complete_cases: 0`）。

---

## 二、 关键产物清单

- 核心模块：`scripts/mainwave/{data_standard,policy_events,pit_industry,beneficiary_evidence,pit_financials,institutional_flow,market_engine,radar_signal,news_sources_probe}.py`
- 管线与测试：`scripts/{run_mainwave_pipeline,run_full_chain_pipeline,unified_main_wave_core,test_mainwave_pipeline}.py`
- 持久化报告与实测日志：
  - `data/policy-events-history.json`（22 项官方政策）
  - `data/research/NEWS-ANNOUNCEMENT-SOURCE-AUDIT.json`
  - `data/research/STAGE1-REAL-CHAIN-REPORT.json`
  - `data/research/STAGE2-10CASES-REAL-CHAIN.json`
  - `data/research/FULL-CHAIN-ACCEPTANCE-REPORT.json` & `.md`
  - `data/research/TEST-EXECUTION-LOG.txt`
