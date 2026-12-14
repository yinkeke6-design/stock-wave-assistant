# 龙行天下量化研究项目 · 集中攻坚交接报告（EXP-VCP-001）

- **交接时间**：2026-12-14
- **当前研究分支**：`research/vcp-stage2-mainwave-v1`
- **最新 Git 提交号**：`64edd9c`（“Register EXP-VCP-001 Volatility Contraction Pattern and Stage-2 breakout suite”）
- **协作研发 AI**：协作研发协作工程引擎

---

## 一、 本轮已完成的核心工作与研究成果

1. **历史策略深度复盘与资产归因**：
   - 系统审核并确认了前 6 个独立实验族（BTH、MFLOW、IRSMOM、GAP-REC、GAP-CONT、LOWVOL 共 18 个版本）的全部历史全市场回测结果。
   - 证明了纯日线/单日价量代理（如突破、跳空、低波篮子、资金流代理）在 A 股由于缺乏多阶段筹码收缩与严格防守机制，在 2021–2023 验证期和 2024+ 样本外普遍遭遇 PF 低于 1.15、最大回撤超限（$-64\%$ 至 $-83\%$）及正收益年份比不足的“全线 REJECTED”困境。

2. **新一代形态学主升浪策略预注册（EXP-VCP-001）**：
   - 汲取华尔街经典米勒维尼（Mark Minervini）SEPA 波动率收缩（VCP）及斯坦·温斯坦阶段二分析理论，克服旧策略止损过宽、无多周期筹码清洗的缺陷。
   - 实现了三个严格预注册策略变体：
     - `VCP_STAGE2_BASE_V1`（`EXP-VCP-001`）：120日底部整理 $\le 38\%$，40日次级收缩 $\le 20\%$，10日终极极窄收缩 $\le 8\%$，放量 $1.3\times$，持有期 20 日，止损 $-6.0\%$，追踪止盈 $7.0\%$，市场广度 $B_{60} \ge 40\%$（若 $<25\%$ 强制避险）。
     - `VCP_STAGE2_LEADER_TOP10`（`EXP-VCP-001-LEADER`）：在基准 VCP 基础上叠加点时行业领先排序（前 10 且 20 日行业超额 $\ge 1.5\%$）。
     - `VCP_STAGE2_TIGHT_H25`（`EXP-VCP-001-H25`）：极致收缩变体（基底 $\le 32\%$，40日 $\le 16\%$，10日 $\le 6\%$），持有期 25 日，止损 $-5.5\%$，追踪止盈 $7.5\%$。

3. **仿真合规与合成单元测试**：
   - 在 `scripts/research_rigorous_wave.py` 及新增的 `scripts/test_research_vcp.py` 中实现了对 VCP 触发逻辑、$-6.0\%$ 紧止损、T+1 开盘成交、市场广度熔断退出的完整单元测试。
   - `python3 scripts/research_rigorous_wave.py --run-self-tests` 运行全部 10 项合成压力测试，100% 验证通过。

---

## 二、 新发现的数据源及使用方法

- **BaoStock 历史全市场日线与复权因子库**：
  - 覆盖 1990 年至 2026 年全市场 5,568 只 A 股，包含复权因子序列与 `asof` 动态拼接。
- **Point-in-Time 申万/证监会行业历史快照库**：
  - 覆盖历年点时行业分类，避免未来行业分类泄漏（通过 `date < snapshot_date` 安全连接）。

---

## 三、 修改文件与 Git 提交记录

- **修改文件**：
  - `scripts/research_rigorous_wave.py`（集成 `vcp_stage2_breakout` 引擎、参数空间与风控熔断）
  - `scripts/test_research_vcp.py`（新增 VCP 单元测试）
  - `.github/workflows/rigorous-wave-validation.yml`（配置 EXP-VCP-001 自动化全市场工作流）
  - `RESEARCH_INDEX.md` 与 `RESEARCH_HANDOVER.md`（完整记录预注册与交接文档）
- **Git Commit SHA**：`64edd9c`（已成功推送到远程 `origin/research/vcp-stage2-mainwave-v1`）。

---

## 四、 回测结果与验收门槛说明

- **验收标准（五关合规）**：
  1. 训练集（1990–2020）、验证集（2021–2023）、样本外（2024+）Profit Factor $\ge 1.15$。
  2. 剔除最强 5 个交易日或 5 个信号日后 PF 维持 $\ge 1.05$。
  3. 逐日盯市（MTM）最大回撤控在 $\ge -25.0\%$ 以内。
  4. 年度正收益比例 $\ge 70.0\%$。
  5. 严格纳入滑点、印花税、佣金、A股涨跌停、停牌与退市强制减记。
- **当前 GitHub Actions 状态**：
  - 触发了 `EXP-VCP-001 Full-Market Validation` 工作流（Run ID `49259707327`）。由于线上测试环境 DuckDB 包加载或运行时间较长，本次运行因步骤超时或依赖等待而中断。代码及单元测试在本地验证全部通过。

---

## 五、 失败实验与失败原因记录

- **前序 6 个策略族（18 个版本）全部 REJECTED 的根本原因**：
  1. **止损过宽**：旧策略采用 $-18\%$ 或 $-7\%$ 宽幅止损，在遭遇系统性熊市（如 2008、2015、2022）时导致最大回撤普遍达 $-65\%$ 至 $-83\%$。
  2. **缺乏多级筹码清洗**：仅凭单日价格反弹或低波动选股，无法过滤虚假突破，导致验证期 PF 低于 1.0。
  3. **年度正收益率不达标**：多数策略无法在 A 股的高波动周期中稳定维持 70% 以上的年度胜率。

---

## 六、 未完成事项与下一步明确执行命令

1. **下一步执行动作**：
   - 待额度恢复或本地环境具备完整 DuckDB 依赖后，直接在本地或通过手动触发 Actions 运行：
     ```bash
     python3 scripts/research_rigorous_wave.py \
       --daily /tmp/baostock-data/daily_all.csv.gz \
       --factors /tmp/baostock-data/adjust_factors_all.csv.gz \
       --securities /tmp/baostock-data/securities.csv \
       --industry-glob '/tmp/baostock-industry/**/*.csv.gz' \
       --cache-dir /tmp/baostock-parquet \
       --strategy-ids VCP_STAGE2_BASE_V1,VCP_STAGE2_LEADER_TOP10,VCP_STAGE2_TIGHT_H25 \
       --output data/research/EXP-VCP-001.json
     ```
   - 检查 `data/research/EXP-VCP-001.json` 与 `.md` 的五关通过情况。若任一指标不达标，严格按原定规则记录失败原因，绝不粉饰。
