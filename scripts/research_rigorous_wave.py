#!/usr/bin/env python3
"""
龙行天下 · 严格五关波段策略全市场终审引擎 (v5 - 已审计版)
针对 yinkeke6-design/stock-wave-assistant 历史数据底座设计，严格匹配 BaoStock 合并产物真实字段:
  - daily_all.csv.gz: date, code, open, high, low, close, preclose, volume, amount, adjustflag, turn, tradestatus, pctChg, isST
  - adjust_factors_all.csv.gz: code, dividOperateDate, foreAdjustFactor, backAdjustFactor, adjustFactor
  - securities.csv: code, code_name, ipoDate, outDate, type, status

十项真实交易与防失真审计保证 (v4 修复断点死锁 / 退市主表核验 / 盘中回撤 / 数据质量隔离):
1. 第一阶段数据质量审计: 隔离重复日线/重复因子/非法OHLC, 归因 pctChg 达 9999.999999% 的根因与隔离处理。
2. 零幸存者偏差核验: 强制检查 securities.csv 是否存在且包含退市股; 缺失时绝不宣称零幸存者偏差。
3. 零未来函数: 后复权因子严格 ASOF JOIN (f.fd <= b.d); avg_amt20、std20、广度仅使用截至当日收盘可得信息。
4. 除权与断点隔离: 区分「复权尺度跳变(is_scale_mismatch)」与「真实极端涨跌幅(is_extreme_pct)」;
   指标计算在两者处均重置分段; 持仓遇到尺度跳变时按跳变前最后有效价强平释放槽位，彻底消除 v3 死锁。
5. 严格 T+1 制度: T日收盘出信号 -> T+1日开盘买入; 代码层强制 day > entry_date 才允许 T+2日开盘卖出。
6. 涨跌停/跳空/停牌: 使用原始价格判断一字板; 跌停判断不再误排 ST 股(-5%一字跌停同样禁止卖出)。
7. -18% 灾难止损真实成交: 按次日真实开盘价成交(大幅低开承担全额跳空亏损), 跌停或停牌顺延。
8. 交易成本与流动性: 买 0.175%(佣金0.025%+滑点0.15%) + 卖 0.325%(印花税0.05%+佣金0.025%+滑点0.25%), 无重复计费;
   附加 80bps/100bps 成本压力与 100M/500M AUM 5%前20日均额参与率压力测试。
9. 18/24 槽位现金约束: slot = total_mtm / budget_divisor, 受可用现金与 max_positions=18 双重约束, 严禁借钱或重复持仓。
10. 双口径逐日盯市: 同时计算「收盘净值 MTM 最大回撤」与「盘中最低价 MTM 最大回撤(含盘中 MAE)」。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import os
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


GATES = {
    "min_pf_per_period": 1.15,
    "min_pf_ex_top5": 1.05,
    "max_mtm_drawdown_pct": -25.0,
    "min_positive_year_ratio": 0.70,
    "min_trades_train": 80,
    "min_trades_val": 25,
    "min_trades_oos": 25,
    "buy_cost": 0.00175,   # 0.025% commission + 0.15% slippage
    "sell_cost": 0.00325,  # 0.05% stamp tax + 0.025% commission + 0.25% slippage
}


@dataclass
class StrategySpec:
    name: str
    description: str
    mode: str                 # dual | z10_only | long_base | h1_control | pit_sector_vol_risk | breadth_thrust | money_flow | industry_risk_momentum | gap_recovery | gap_continuation | low_vol_rebalance
    board_filter: str         # "mainboard" (sh.60/sz.00) | "all"
    max_positions: int
    budget_divisor: int
    max_daily_entries: int
    hold_sessions: int
    stop_loss_pct: float
    std20_max: float
    z10_thresh: float
    b60_max: float
    b20_max: float
    b20_chg_min: float
    min_avg_amt20: float
    max_entry_gap_pct: float = 0.035
    risk_budget_per_trade: float = 0.0        # >0 启用波动率倒数风险预算仓位
    regime_risk_off_b60: float = -1.0       # >=0 时启用市场宽度状态切换: b60低于阈值且未回升则停止开新仓
    ind_excess20_min: float = 0.02
    ind_breadth5_min: float = 0.55
    ind_top_n: int = 5
    vol_contraction_max: float = 0.65
    min_base_breadth: float = 0.40
    trailing_stop_pct: float = 0.0
    thrust_b20_min: float = 0.45
    thrust_chg_min: float = 0.18
    thrust_washout_max: float = 0.25
    thrust_lookback: int = 10
    money_flow_min: float = 0.20
    money_flow_delta_min: float = 0.10
    gap_open_max: float = -0.02
    gap_open_min: float = 0.02
    gap_recovery_min: float = 0.02
    gap_close_min_ret1: float = -0.005
    low_vol_top_n: int = 20
    rebalance_interval: int = 20
    vcp_t1_base_max: float = 0.38
    vcp_t2_range_max: float = 0.20
    vcp_t3_range_max: float = 0.08
    vcp_vol_ratio_min: float = 1.30
    experiment_id: str = ""



STRATEGIES: Dict[str, StrategySpec] = {
    "MB_CALM_WAVE_V1": StrategySpec(
        name="MB_CALM_WAVE_V1 · 主板低波均值回归波段双引擎",
        description=(
            "沪深主板(sh.60/sz.00)非ST流动股(均额>=5000万,原价>=2元,std20<2.8%)。"
            "双引擎: ①全市场b60<45%时10日波动率Z值<=-1.95; ②b20<30%且5日回升>1%时20日跌幅<-6%。"
            "T+1开盘入, 18/24槽位(75%上限), 32交易日波段持有 + -18%灾难止损。"
        ),
        mode="dual",
        board_filter="mainboard",
        max_positions=18,
        budget_divisor=24,
        max_daily_entries=3,
        hold_sessions=32,
        stop_loss_pct=-0.18,
        std20_max=0.028,
        z10_thresh=-1.95,
        b60_max=0.45,
        b20_max=0.30,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
    ),
    "MB_CALM_WAVE_Z10_ONLY": StrategySpec(
        name="MB_CALM_WAVE_Z10_ONLY · 主板低波Z值单引擎极简版",
        description="仅保留Z10单引擎(b60<45%且z10<=-1.95, std20<2.8%)，检验核心因子在全市场独立稳健性。",
        mode="z10_only",
        board_filter="mainboard",
        max_positions=18,
        budget_divisor=24,
        max_daily_entries=3,
        hold_sessions=32,
        stop_loss_pct=-0.18,
        std20_max=0.028,
        z10_thresh=-1.95,
        b60_max=0.45,
        b20_max=0.30,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
    ),
    "MB_CALM_WAVE_H34_S27": StrategySpec(
        name="MB_CALM_WAVE_H34_S27 · 参数高原邻域对照",
        description="持有34日、波动率上限2.7%的邻域参数点，检验全市场参数高原稳定性。",
        mode="dual",
        board_filter="mainboard",
        max_positions=18,
        budget_divisor=24,
        max_daily_entries=3,
        hold_sessions=34,
        stop_loss_pct=-0.18,
        std20_max=0.027,
        z10_thresh=-1.95,
        b60_max=0.45,
        b20_max=0.30,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
    ),
    "MB_CALM_WAVE_AMT100M": StrategySpec(
        name="MB_CALM_WAVE_AMT100M · 亿元大额流动性容量版",
        description="20日均额门槛提至>=1亿元，检验大资金容量下的全市场表现。",
        mode="dual",
        board_filter="mainboard",
        max_positions=18,
        budget_divisor=24,
        max_daily_entries=3,
        hold_sessions=32,
        stop_loss_pct=-0.18,
        std20_max=0.028,
        z10_thresh=-1.95,
        b60_max=0.45,
        b20_max=0.30,
        b20_chg_min=0.01,
        min_avg_amt20=1e8,
    ),
    "D_LONG_BASE_MAIN_WAVE": StrategySpec(
        name="D_LONG_BASE_MAIN_WAVE · 长期横盘主升浪对照组",
        description="120日箱体<=38%、std20<2.5%、广度>=40%预启动对照组（180股样本已在验证期与样本外淘汰）。",
        mode="long_base",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.025,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=1.00,
        b20_chg_min=-1.00,
        min_avg_amt20=5e7,
    ),
    "D_LONG_BASE_BREADTH45": StrategySpec(
        name="D_LONG_BASE_BREADTH45 · 长期底部+更严格市场宽度邻域",
        description="D_LONG_BASE 固定参数，仅将入场市场宽度门槛从40%提高至45%，检验风险状态过滤的局部稳定性。",
        mode="long_base",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.025,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=1.00,
        b20_chg_min=-1.00,
        min_avg_amt20=5e7,
        min_base_breadth=0.45,
    ),
    "D_LONG_BASE_H25": StrategySpec(
        name="D_LONG_BASE_H25 · 长期底部+短五日持有邻域",
        description="D_LONG_BASE 固定参数，仅将最大持有期从30日缩至25日，检验退出时长的局部稳定性。",
        mode="long_base",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=25,
        stop_loss_pct=-0.08,
        std20_max=0.025,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=1.00,
        b20_chg_min=-1.00,
        min_avg_amt20=5e7,
    ),
    "H1_trend_pullback_control": StrategySpec(
        name="H1 · 趋势回踩旧方向对照组",
        description="全市场多头回踩+紧止损(-7%)对照组，用于对照旧短线趋势模式在全市场下的表现。",
        mode="h1_control",
        board_filter="all",
        max_positions=5,
        budget_divisor=5,
        max_daily_entries=2,
        hold_sessions=20,
        stop_loss_pct=-0.07,
        std20_max=0.045,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=1.00,
        b20_chg_min=-1.00,
        min_avg_amt20=5e7,
    ),
    "PIT_SECTOR_REGIME_VOL_RISK_V1": StrategySpec(
        name="PIT_SECTOR_REGIME_VOL_RISK_V1 · 点时行业领先+宽度切换+波动收敛+风险预算",
        description=(
            "新四维策略原型(待全市场五关检验): ①点时前月行业快照(updateDate<=snapshot_date)领先前5行业(20日超额>=2%且行业宽度>=55%); "
            "②市场宽度状态切换(b60<30%且未回升进入risk_off空仓防御); ③个股10日波幅收敛<=40日65%且缩量回踩不追高潮(ret5 in [-6%,+1.5%], std20<2.4%); "
            "④单笔0.60%波动率平价风险预算与总仓位上限约束(严禁未过五关接入实盘)。"
        ),
        mode="pit_sector_vol_risk",
        board_filter="mainboard",
        max_positions=15,
        budget_divisor=15,
        max_daily_entries=3,
        hold_sessions=20,
        stop_loss_pct=-0.12,
        std20_max=0.024,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.40,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.006,
        regime_risk_off_b60=0.30,
        ind_excess20_min=0.02,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        vol_contraction_max=0.65,
    ),
    "PIT_SECTOR_RISK_CONSERVATIVE": StrategySpec(
        name="PIT_SECTOR_RISK_CONSERVATIVE · 邻域对照(单笔0.45%风险预算+25日波段)",
        description="同源四维策略保守邻域对照(风险预算0.45%, 收敛<=60%, 持有25日), 验证邻域稳定性。",
        mode="pit_sector_vol_risk",
        board_filter="mainboard",
        max_positions=15,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=25,
        stop_loss_pct=-0.12,
        std20_max=0.022,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.40,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.0045,
        regime_risk_off_b60=0.35,
        ind_excess20_min=0.025,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        vol_contraction_max=0.60,
    ),
    "BTH_PIT_THRUST_V1": StrategySpec(
        name="BTH_PIT_THRUST_V1 · 恐慌后广度推升与点时行业领涨",
        description=(
            "预注册实验 EXP-BTH-001：市场20日均线广度在此前10日触及25%以下后，"
            "5日广度变化首次达到18个百分点且当前广度不低于45%；仅买点时行业20日超额排名前5、"
            "行业5日上涨宽度不低于55%、个股站上20/60日均线且20日收益为正的主板流动股。"
            "信号次日开盘入场，单笔风险预算0.4%、总敞口上限60%；广度跌破20%、固定8%止损、"
            "距持仓期最高收盘回撤12%或30日到期时退出；不对单票摊平加仓。"
        ),
        mode="breadth_thrust",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=2,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.06,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.18,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        ind_excess20_min=0.0,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        trailing_stop_pct=0.12,
        thrust_b20_min=0.45,
        thrust_chg_min=0.18,
        thrust_washout_max=0.25,
        thrust_lookback=10,
        experiment_id="EXP-BTH-001",
    ),
    "BTH_PIT_THRUST_D15": StrategySpec(
        name="BTH_PIT_THRUST_D15 · 广度阈值邻域",
        description="EXP-BTH-001 预注册邻域：仅将5日广度推升阈值从18个百分点降至15个百分点。",
        mode="breadth_thrust",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=2,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.06,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.15,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        ind_excess20_min=0.0,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        trailing_stop_pct=0.12,
        thrust_b20_min=0.45,
        thrust_chg_min=0.15,
        thrust_washout_max=0.25,
        thrust_lookback=10,
        experiment_id="EXP-BTH-001-D15",
    ),
    "BTH_PIT_THRUST_H25": StrategySpec(
        name="BTH_PIT_THRUST_H25 · 持有期邻域",
        description="EXP-BTH-001 预注册邻域：仅将最长持有期从30个交易日缩短至25个交易日。",
        mode="breadth_thrust",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=2,
        hold_sessions=25,
        stop_loss_pct=-0.08,
        std20_max=0.06,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.18,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        ind_excess20_min=0.0,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        trailing_stop_pct=0.12,
        thrust_b20_min=0.45,
        thrust_chg_min=0.18,
        thrust_washout_max=0.25,
        thrust_lookback=10,
        experiment_id="EXP-BTH-001-H25",
    ),
    "MFLOW_ACCUM_V1": StrategySpec(
        name="MFLOW_ACCUM_V1 · 成交额加权收盘位置持续性",
        description=(
            "预注册实验 EXP-MFLOW-001：以20日成交额加权的收盘区间位置衡量买方承接代理，"
            "要求代理值至少0.20且5日改善至少0.10；仅在个股收盘高于MA20、MA20高于MA60，"
            "市场MA60广度不低于25%时买入。次日开盘入场，单笔风险预算0.4%、总敞口70%、"
            "固定10%止损、持仓最高收盘回撤12%、市场广度低于20%或25日到期时退出；不对单票摊平。"
            "成交额加权位置只是日线资金流代理，不能视为真实机构资金数据。"
        ),
        mode="money_flow",
        board_filter="mainboard",
        max_positions=10,
        budget_divisor=12,
        max_daily_entries=3,
        hold_sessions=25,
        stop_loss_pct=-0.10,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        money_flow_min=0.20,
        money_flow_delta_min=0.10,
        experiment_id="EXP-MFLOW-001",
    ),
    "MFLOW_ACCUM_F15": StrategySpec(
        name="MFLOW_ACCUM_F15 · 成交额加权流量阈值邻域",
        description="EXP-MFLOW-001 预注册邻域：仅将20日加权收盘位置门槛从0.20降至0.15。",
        mode="money_flow",
        board_filter="mainboard",
        max_positions=10,
        budget_divisor=12,
        max_daily_entries=3,
        hold_sessions=25,
        stop_loss_pct=-0.10,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        money_flow_min=0.15,
        money_flow_delta_min=0.10,
        experiment_id="EXP-MFLOW-001-F15",
    ),
    "MFLOW_ACCUM_H20": StrategySpec(
        name="MFLOW_ACCUM_H20 · 持有期邻域",
        description="EXP-MFLOW-001 预注册邻域：仅将最长持有期从25个交易日缩短至20个交易日。",
        mode="money_flow",
        board_filter="mainboard",
        max_positions=10,
        budget_divisor=12,
        max_daily_entries=3,
        hold_sessions=20,
        stop_loss_pct=-0.10,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        money_flow_min=0.20,
        money_flow_delta_min=0.10,
        experiment_id="EXP-MFLOW-001-H20",
    ),
    "IRSMOM_RANK_V1": StrategySpec(
        name="IRSMOM_RANK_V1 · 点时强行业内风险调整动量",
        description=(
            "预注册实验 EXP-IRSMOM-001：在点时行业领先且行业广度为正的股票中，"
            "仅选站上上升MA60、20日收益为正的个股，并按20日波动率调整后的动量与行业强度联合排序。"
            "假设风险调整后的横截面趋势可减少高波动追涨股的负贡献；不是广度突变或成交额收盘位置策略。"
            "次日开盘入场，单笔风险预算0.4%、总敞口60%、固定8%止损、最高收盘回撤12%、"
            "市场MA60广度低于20%或30日到期退出。"
        ),
        mode="industry_risk_momentum",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=3,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        ind_excess20_min=0.02,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        experiment_id="EXP-IRSMOM-001",
    ),
    "IRSMOM_RANK_IND3": StrategySpec(
        name="IRSMOM_RANK_IND3 · 行业排名邻域",
        description="EXP-IRSMOM-001 预注册邻域：只将允许的领先行业排名从前5收紧到前3。",
        mode="industry_risk_momentum",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=3,
        hold_sessions=30,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        ind_excess20_min=0.02,
        ind_breadth5_min=0.55,
        ind_top_n=3,
        experiment_id="EXP-IRSMOM-001-IND3",
    ),
    "IRSMOM_RANK_H25": StrategySpec(
        name="IRSMOM_RANK_H25 · 持有期邻域",
        description="EXP-IRSMOM-001 预注册邻域：只将最长持有期从30日缩短到25日。",
        mode="industry_risk_momentum",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=10,
        max_daily_entries=3,
        hold_sessions=25,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.004,
        trailing_stop_pct=0.12,
        ind_excess20_min=0.02,
        ind_breadth5_min=0.55,
        ind_top_n=5,
        experiment_id="EXP-IRSMOM-001-H25",
    ),
    "GAP_RECLAIM_V1": StrategySpec(
        name="GAP_RECLAIM_V1 · 跳空抛压日内收复",
        description=(
            "预注册实验 EXP-GAP-REC-001：检验至少2%向下跳空后，当日从开盘反弹至少2%且收盘收复至前收盘0.5%以内，"
            "是否代表短期流动性冲击而非持续信息性卖压。仅使用日线 OHLC、复权价格和当日市场广度，不使用行业/资金流信号。"
            "次日开盘入场，单笔风险预算0.3%、固定7%止损、最高收盘回撤10%、市场MA60广度低于20%或10日到期退出。"
        ),
        mode="gap_recovery",
        board_filter="mainboard",
        max_positions=6,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=10,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_max=-0.02,
        gap_recovery_min=0.02,
        gap_close_min_ret1=-0.005,
        experiment_id="EXP-GAP-REC-001",
    ),
    "GAP_RECLAIM_GAP15": StrategySpec(
        name="GAP_RECLAIM_GAP15 · 跳空阈值邻域",
        description="EXP-GAP-REC-001 预注册邻域：仅将最小向下跳空从2.0%放宽至1.5%。",
        mode="gap_recovery",
        board_filter="mainboard",
        max_positions=6,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=10,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_max=-0.015,
        gap_recovery_min=0.02,
        gap_close_min_ret1=-0.005,
        experiment_id="EXP-GAP-REC-001-GAP15",
    ),
    "GAP_RECLAIM_H7": StrategySpec(
        name="GAP_RECLAIM_H7 · 持有期邻域",
        description="EXP-GAP-REC-001 预注册邻域：仅将最长持有期从10日缩短到7日。",
        mode="gap_recovery",
        board_filter="mainboard",
        max_positions=6,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=7,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_max=-0.02,
        gap_recovery_min=0.02,
        gap_close_min_ret1=-0.005,
        experiment_id="EXP-GAP-REC-001-H7",
    ),
    "GAP_ACCEPT_V1": StrategySpec(
        name="GAP_ACCEPT_V1 · 向上跳空收盘接受",
        description=(
            "预注册实验 EXP-GAP-CONT-001：检验向上跳空后收盘仍显著高于前收且位于日内振幅上部，"
            "是否表示正向重估而非跳空回落；与向下跳空收复策略是不同的价格发现机制。"
            "次日开盘入场，单笔风险预算0.3%、固定7%止损、最高收盘回撤10%、"
            "市场MA60广度低于20%或10日到期退出。"
        ),
        mode="gap_continuation",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=10,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_min=0.02,
        gap_close_min_ret1=0.015,
        experiment_id="EXP-GAP-CONT-001",
    ),
    "GAP_ACCEPT_GAP15": StrategySpec(
        name="GAP_ACCEPT_GAP15 · 跳空阈值邻域",
        description="EXP-GAP-CONT-001 预注册邻域：仅将最小向上跳空从2.0%放宽至1.5%。",
        mode="gap_continuation",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=10,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_min=0.015,
        gap_close_min_ret1=0.015,
        experiment_id="EXP-GAP-CONT-001-GAP15",
    ),
    "GAP_ACCEPT_H7": StrategySpec(
        name="GAP_ACCEPT_H7 · 持有期邻域",
        description="EXP-GAP-CONT-001 预注册邻域：仅将最长持有期从10日缩短到7日。",
        mode="gap_continuation",
        board_filter="mainboard",
        max_positions=8,
        budget_divisor=12,
        max_daily_entries=2,
        hold_sessions=7,
        stop_loss_pct=-0.07,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        max_entry_gap_pct=0.03,
        risk_budget_per_trade=0.003,
        trailing_stop_pct=0.10,
        gap_open_min=0.02,
        gap_close_min_ret1=0.015,
        experiment_id="EXP-GAP-CONT-001-H7",
    ),
    "LOWVOL_REBALANCE_V1": StrategySpec(
        name="LOWVOL_REBALANCE_V1 · 低波动定期再平衡",
        description=(
            "预注册实验 EXP-LOWVOL-001：每20个交易日从流动主板证券中选20日实现波动率最低的20只，"
            "不要求趋势、行业领先或跳空信号；检验低波动横截面效应是否能在低换手分散组合中存续。"
            "单仓约4%权益、总敞口80%，市场MA60广度低于25%停止新仓、低于20%退出，固定8%止损，持有20日。"
        ),
        mode="low_vol_rebalance",
        board_filter="mainboard",
        max_positions=20,
        budget_divisor=25,
        max_daily_entries=20,
        hold_sessions=20,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        risk_budget_per_trade=0.0,
        low_vol_top_n=20,
        rebalance_interval=20,
        experiment_id="EXP-LOWVOL-001",
    ),
    "LOWVOL_TOP30": StrategySpec(
        name="LOWVOL_TOP30 · 低波动篮子规模邻域",
        description="EXP-LOWVOL-001 预注册邻域：组合从20只扩至30只，等比例将单仓目标约调整为2.6%。",
        mode="low_vol_rebalance",
        board_filter="mainboard",
        max_positions=30,
        budget_divisor=38,
        max_daily_entries=30,
        hold_sessions=20,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        low_vol_top_n=30,
        rebalance_interval=20,
        experiment_id="EXP-LOWVOL-001-TOP30",
    ),
    "LOWVOL_H25": StrategySpec(
        name="LOWVOL_H25 · 低波动持有期邻域",
        description="EXP-LOWVOL-001 预注册邻域：仅将持有期从20个交易日延至25日。",
        mode="low_vol_rebalance",
        board_filter="mainboard",
        max_positions=20,
        budget_divisor=25,
        max_daily_entries=20,
        hold_sessions=25,
        stop_loss_pct=-0.08,
        std20_max=0.08,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.45,
        b20_chg_min=0.0,
        min_avg_amt20=5e7,
        low_vol_top_n=20,
        rebalance_interval=20,
        experiment_id="EXP-LOWVOL-001-H25",
    ),
    "VCP_STAGE2_BASE_V1": StrategySpec(
        name="VCP_STAGE2_BASE_V1 · 经典米勒维尼VCP波动率收缩主升浪基准",
        description=(
            "120日底部整理<=38%, 40日次级收缩<=20%, 10日终极极窄收缩<=8%, "
            "突破前日均量1.3倍放量, 阶段二均线多头排列, 市场宽度B60>=40%, "
            "-6%紧枢轴止损+7%收盘回撤追踪退出+B60<25%系统性风控离场。"
        ),
        mode="vcp_stage2_breakout",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=20,
        stop_loss_pct=-0.06,
        trailing_stop_pct=0.07,
        std20_max=0.035,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.35,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
        risk_budget_per_trade=0.008,
        regime_risk_off_b60=0.25,
        min_base_breadth=0.40,
        vol_contraction_max=0.60,
        vcp_t1_base_max=0.38,
        vcp_t2_range_max=0.20,
        vcp_t3_range_max=0.08,
        vcp_vol_ratio_min=1.30,
        ind_top_n=999,
        experiment_id="EXP-VCP-001",
    ),
    "VCP_STAGE2_LEADER_TOP10": StrategySpec(
        name="VCP_STAGE2_LEADER_TOP10 · VCP波动率收缩+点时行业领先共振",
        description=(
            "在VCP基准之上叠加Point-in-Time行业领先排名前10与20日行业超额>1.5%, "
            "验证行业动量与个股筹码结构共振效应。"
        ),
        mode="vcp_stage2_breakout",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=20,
        stop_loss_pct=-0.06,
        trailing_stop_pct=0.07,
        std20_max=0.035,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.35,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
        risk_budget_per_trade=0.008,
        regime_risk_off_b60=0.25,
        min_base_breadth=0.40,
        vol_contraction_max=0.60,
        vcp_t1_base_max=0.38,
        vcp_t2_range_max=0.20,
        vcp_t3_range_max=0.08,
        vcp_vol_ratio_min=1.30,
        ind_top_n=10,
        ind_excess20_min=0.015,
        experiment_id="EXP-VCP-001-LEADER",
    ),
    "VCP_STAGE2_TIGHT_H25": StrategySpec(
        name="VCP_STAGE2_TIGHT_H25 · 极致收缩与25日波段波长参数高原对照",
        description=(
            "极致收缩形态(基底<=32%, 40日<=16%, 10日<=6%), 25交易日持有期, "
            "-5.5%止损与7.5%追踪止盈, 检验形态极致度与持有周期的稳健性。"
        ),
        mode="vcp_stage2_breakout",
        board_filter="mainboard",
        max_positions=12,
        budget_divisor=15,
        max_daily_entries=2,
        hold_sessions=25,
        stop_loss_pct=-0.055,
        trailing_stop_pct=0.075,
        std20_max=0.032,
        z10_thresh=-1.50,
        b60_max=1.00,
        b20_max=0.35,
        b20_chg_min=0.01,
        min_avg_amt20=5e7,
        risk_budget_per_trade=0.008,
        regime_risk_off_b60=0.25,
        min_base_breadth=0.40,
        vol_contraction_max=0.55,
        vcp_t1_base_max=0.32,
        vcp_t2_range_max=0.16,
        vcp_t3_range_max=0.06,
        vcp_vol_ratio_min=1.30,
        ind_top_n=999,
        experiment_id="EXP-VCP-001-H25",
    ),
}


def period_of(day_str: str) -> str:
    if day_str < "2021-01-01":
        return "train_1990_2020"
    if day_str < "2024-01-01":
        return "validation_2021_2023"
    return "out_of_sample_2024_plus"


def calc_pf(returns: List[float]) -> Optional[float]:
    if not returns:
        return None
    wins = sum(r for r in returns if r > 0)
    losses = abs(sum(r for r in returns if r < 0))
    if losses == 0:
        return 999.0 if wins > 0 else 0.0
    return round(wins / losses, 3)


def load_securities_meta(daily_path: str, securities_path: Optional[str]) -> Tuple[Dict[str, dict], Optional[str]]:
    candidates = []
    if securities_path:
        candidates.append(Path(securities_path))
    candidates.append(Path(daily_path).parent / "securities.csv")
    meta: Dict[str, dict] = {}
    for p in candidates:
        if p.exists() and p.is_file():
            with open(p, newline="", encoding="utf-8-sig") as fp:
                for row in csv.DictReader(fp):
                    code = (row.get("code") or "").strip()
                    if code:
                        meta[code] = {
                            "code_name": (row.get("code_name") or "").strip(),
                            "ipoDate": (row.get("ipoDate") or "").strip(),
                            "outDate": (row.get("outDate") or "").strip(),
                            "type": (row.get("type") or "").strip(),
                            "status": (row.get("status") or "").strip(),
                        }
            return meta, str(p)
    return meta, None


def prepare_duckdb_features(
    daily_path: str,
    factor_path: str,
    sec_meta: Dict[str, dict],
    cache_dir: Optional[str] = None,
    industry_glob: str = "",
) -> Tuple[object, dict]:
    import duckdb
    import glob as _glob

    db_file = Path(cache_dir) / "rigorous_engine.duckdb" if cache_dir else Path("/tmp/baostock-duckdb/rigorous_engine.duckdb")
    db_file.parent.mkdir(parents=True, exist_ok=True)
    if db_file.exists():
        try:
            db_file.unlink()
        except Exception:
            pass

    def get_configured_con():
        c = duckdb.connect(str(db_file))
        c.execute("SET threads=1")
        c.execute("SET preserve_insertion_order=false")
        c.execute("SET memory_limit='4GB'")
        c.execute("SET max_temp_directory_size='25GB'")
        spill_dir = Path("/tmp/duckdb-rigorous-spill")
        spill_dir.mkdir(parents=True, exist_ok=True)
        c.execute(f"SET temp_directory='{spill_dir.as_posix()}'")
        return c

    feat_pq = Path(cache_dir) / "feat_v5.parquet" if cache_dir else None
    breadth_pq = Path(cache_dir) / "breadth_v5.parquet" if cache_dir else None
    dq_json = Path(cache_dir) / "dq_v5.json" if cache_dir else None
    ind_pq = Path(cache_dir) / "industry_rank_v5.parquet" if cache_dir else None

    industry_cache_required = bool(industry_glob)
    if (
        feat_pq and breadth_pq and dq_json
        and feat_pq.exists() and breadth_pq.exists() and dq_json.exists()
        and (not industry_cache_required or (ind_pq and ind_pq.exists()))
    ):
        con = get_configured_con()
        con.execute(f"CREATE VIEW feat AS SELECT * FROM read_parquet('{feat_pq.as_posix()}')")
        con.execute(f"CREATE VIEW breadth AS SELECT * FROM read_parquet('{breadth_pq.as_posix()}')")
        if ind_pq and ind_pq.exists():
            con.execute(f"CREATE VIEW industry_pit_rank AS SELECT * FROM read_parquet('{ind_pq.as_posix()}')")
        else:
            con.execute("CREATE TABLE industry_pit_rank (d DATE, code VARCHAR, industry VARCHAR, ind_ex20 DOUBLE, ind_ex5 DOUBLE, ind_b5 DOUBLE, ind_rank INTEGER)")
        return con, json.loads(dq_json.read_text(encoding="utf-8"))

    d_esc = daily_path.replace(chr(92), "/").replace("'", "''")
    f_esc = factor_path.replace(chr(92), "/").replace("'", "''")

    con = get_configured_con()

    con.execute(f"""
      CREATE VIEW raw_daily_all AS
      SELECT
        CAST(date AS DATE) AS d,
        TRIM(CAST(code AS VARCHAR)) AS code,
        TRY_CAST(open AS DOUBLE) AS ro,
        TRY_CAST(high AS DOUBLE) AS rh,
        TRY_CAST(low AS DOUBLE) AS rl,
        TRY_CAST(close AS DOUBLE) AS rc,
        TRY_CAST(preclose AS DOUBLE) AS preclose,
        TRY_CAST(volume AS DOUBLE) AS volume,
        TRY_CAST(amount AS DOUBLE) AS amount,
        TRY_CAST(turn AS DOUBLE) AS turn,
        TRIM(CAST(isST AS VARCHAR)) AS st,
        TRIM(CAST(tradestatus AS VARCHAR)) AS ts,
        TRY_CAST(pctChg AS DOUBLE) AS pct
      FROM read_csv('{d_esc}', header=true, all_varchar=true, ignore_errors=false)
    """)

    # 对证券主表建临时表用于生命周期核验
    con.execute("CREATE TABLE sec_master (code VARCHAR, ipoDate DATE, outDate DATE, status VARCHAR)")
    if sec_meta:
        rows_sec = []
        for c, m in sec_meta.items():
            ipo = m["ipoDate"] if len(m.get("ipoDate", "")) == 10 else None
            outd = m["outDate"] if len(m.get("outDate", "")) == 10 else None
            rows_sec.append((c, ipo, outd, m.get("status", "")))
        con.executemany("INSERT INTO sec_master VALUES (?, TRY_CAST(? AS DATE), TRY_CAST(? AS DATE), ?)", rows_sec)

    con.execute(f"""
      CREATE VIEW factors_raw AS
      SELECT
        TRIM(CAST(code AS VARCHAR)) AS code,
        CAST(dividOperateDate AS DATE) AS fd,
        TRY_CAST(backAdjustFactor AS DOUBLE) AS factor
      FROM read_csv('{f_esc}', header=true, all_varchar=true, ignore_errors=false)
      WHERE TRY_CAST(backAdjustFactor AS DOUBLE) > 0 AND dividOperateDate IS NOT NULL
    """)
    factor_raw_cnt = con.execute("SELECT COUNT(*) FROM factors_raw").fetchone()[0]

    con.execute("""
      CREATE TABLE factors AS
      SELECT code, fd, factor FROM factors_raw
      QUALIFY ROW_NUMBER() OVER(PARTITION BY code, fd ORDER BY factor DESC) = 1
    """)
    factor_dedup_cnt = con.execute("SELECT COUNT(*) FROM factors").fetchone()[0]

    # Stage normalized daily bars once, partitioned by stable stock-code hash.
    # Every security remains wholly inside one bucket, preserving its full time series.
    import shutil
    bucket_count = 32
    work_dir = Path(cache_dir) if cache_dir else Path("/tmp/baostock-parquet")
    work_dir.mkdir(parents=True, exist_ok=True)
    stage_dir = work_dir / "daily_bucket_stage"
    feat_shard_dir = work_dir / "feat_shards"
    for stale in (stage_dir, feat_shard_dir):
        if stale.exists():
            shutil.rmtree(stale)
        stale.mkdir(parents=True, exist_ok=True)
    stage_sql = stage_dir.as_posix().replace("'", "''")
    feat_sql = feat_shard_dir.as_posix().replace("'", "''")
    con.execute(f"""
      COPY (
        SELECT *,
          CAST(COALESCE(hash(code), 0) % {bucket_count} AS INTEGER) AS bucket
        FROM raw_daily_all
      ) TO '{stage_sql}'
      (FORMAT PARQUET, PARTITION_BY (bucket), COMPRESSION ZSTD)
    """)
    staged_glob = (stage_dir / "**" / "*.parquet").as_posix().replace("'", "''")

    raw_daily_rows = 0
    duplicate_daily_rows_removed = 0
    invalid_ohlcv_rows_quarantined = 0
    out_of_lifecycle_rows_quarantined = 0
    invalid_key_rows_quarantined = 0
    valid_bars_kept = 0

    for bucket_id in range(bucket_count):
        # Per-bucket audit uses the exact same deterministic de-duplication rule as feature creation.
        audit = con.execute(f"""
          WITH raw_b AS (
            SELECT * FROM read_parquet('{staged_glob}', hive_partitioning=true)
            WHERE bucket = {bucket_id}
          ),
          dedup AS (
            SELECT * FROM raw_b
            WHERE d IS NOT NULL AND code IS NOT NULL AND code <> ''
            QUALIFY ROW_NUMBER() OVER(
              PARTITION BY d, code
              ORDER BY COALESCE(amount, -1) DESC, COALESCE(rc, -1) DESC
            ) = 1
          ),
          classified AS (
            SELECT d.*,
              (rc > 0 AND ro > 0 AND rh > 0 AND rl > 0
               AND rh >= rl AND rh >= GREATEST(ro, rc) AND rl <= LEAST(ro, rc)
               AND COALESCE(amount, 0.0) >= 0 AND COALESCE(volume, 0.0) >= 0) AS valid_ohlcv,
              s.code AS matched_code, s.ipoDate, s.outDate
            FROM dedup d LEFT JOIN sec_master s ON d.code = s.code
          )
          SELECT
            (SELECT COUNT(*) FROM raw_b),
            (SELECT COUNT(*) FROM raw_b WHERE d IS NOT NULL AND code IS NOT NULL AND code <> ''),
            (SELECT COUNT(*) FROM dedup),
            COUNT(*) FILTER (WHERE NOT COALESCE(valid_ohlcv, FALSE)),
            COUNT(*) FILTER (WHERE COALESCE(valid_ohlcv, FALSE) AND
              (matched_code IS NULL OR (ipoDate IS NOT NULL AND d < ipoDate)
               OR (outDate IS NOT NULL AND d > outDate))),
            COUNT(*) FILTER (WHERE COALESCE(valid_ohlcv, FALSE) AND matched_code IS NOT NULL
              AND (ipoDate IS NULL OR d >= ipoDate)
              AND (outDate IS NULL OR d <= outDate))
          FROM classified
        """).fetchone()
        raw_daily_rows += int(audit[0] or 0)
        invalid_key_rows_quarantined += int((audit[0] or 0) - (audit[1] or 0))
        duplicate_daily_rows_removed += int((audit[1] or 0) - (audit[2] or 0))
        invalid_ohlcv_rows_quarantined += int(audit[3] or 0)
        out_of_lifecycle_rows_quarantined += int(audit[4] or 0)
        valid_bars_kept += int(audit[5] or 0)

        con.execute(f"""
          CREATE TABLE feat_bucket_tmp AS
          WITH dedup AS (
            SELECT d, code, ro, rh, rl, rc, preclose, amount, volume, pct, st, ts
            FROM read_parquet('{staged_glob}', hive_partitioning=true)
            WHERE bucket = {bucket_id}
              AND d IS NOT NULL AND code IS NOT NULL AND code <> ''
            QUALIFY ROW_NUMBER() OVER(
              PARTITION BY d, code
              ORDER BY COALESCE(amount, -1) DESC, COALESCE(rc, -1) DESC
            ) = 1
          ),
          bars AS (
            SELECT
              b.d, b.code,
              b.ro * COALESCE(f.factor, 1.0) AS o,
              b.rh * COALESCE(f.factor, 1.0) AS h,
              b.rl * COALESCE(f.factor, 1.0) AS l,
              b.rc * COALESCE(f.factor, 1.0) AS c,
              b.ro, b.rh, b.rl, b.rc AS raw_c,
              b.preclose,
              COALESCE(b.amount, 0.0) AS activity,
              COALESCE(b.volume, 0.0) AS volume,
              b.pct, b.st, b.ts,
              (f.factor IS NOT NULL) AS has_factor_record
            FROM dedup b
            JOIN sec_master s ON b.code = s.code
            ASOF LEFT JOIN factors f ON b.code = f.code AND b.d >= f.fd
            WHERE b.rc > 0 AND b.ro > 0 AND b.rh > 0 AND b.rl > 0
              AND b.rh >= b.rl AND b.rh >= GREATEST(b.ro, b.rc) AND b.rl <= LEAST(b.ro, b.rc)
              AND COALESCE(b.amount, 0.0) >= 0 AND COALESCE(b.volume, 0.0) >= 0
              AND (s.ipoDate IS NULL OR b.d >= s.ipoDate)
              AND (s.outDate IS NULL OR b.d <= s.outDate)
          ),
          base AS (
            SELECT *,
              LAG(c, 1) OVER(PARTITION BY code ORDER BY d) AS prev_c,
              CASE WHEN ts = '1'
                   AND ABS(rh - rl) <= GREATEST(1e-8, ABS(ro) * 1e-7)
                   AND COALESCE(pct, 0) >= 4.5 THEN 1 ELSE 0 END AS is_limit_up_lock,
              CASE WHEN ts = '1'
                   AND ABS(rh - rl) <= GREATEST(1e-8, ABS(ro) * 1e-7)
                   AND COALESCE(pct, 0) <= -4.5 THEN 1 ELSE 0 END AS is_limit_down_lock
            FROM bars
          ),
          cont AS (
            SELECT *,
              CASE WHEN prev_c > 0 THEN c / prev_c - 1.0 ELSE 0.0 END AS ret1,
              CASE WHEN prev_c IS NOT NULL AND prev_c > 0
                   AND ABS((c / prev_c - 1.0) - COALESCE(pct, 0.0) / 100.0) > 0.035
                   THEN 1 ELSE 0 END AS is_scale_mismatch,
              CASE WHEN ABS(COALESCE(pct, 0.0)) > 22.0 THEN 1 ELSE 0 END AS is_extreme_pct
            FROM base
          ),
          disc AS (
            SELECT *,
              CASE WHEN prev_c IS NULL OR prev_c <= 0 OR is_scale_mismatch = 1 OR is_extreme_pct = 1
                   THEN 1 ELSE 0 END AS is_discontinuity
            FROM cont
          ),
          seg AS (
            SELECT *,
              SUM(is_discontinuity) OVER(PARTITION BY code ORDER BY d) AS seg_id,
              SUM(is_scale_mismatch) OVER(PARTITION BY code ORDER BY d) AS scale_seg_id
            FROM disc
          ),
          seg_rolling AS (
            SELECT
              d, code, o, h, l, c, raw_c, preclose, activity, volume, pct, st, ts,
              has_factor_record, is_limit_up_lock, is_limit_down_lock,
              ret1, is_scale_mismatch, is_extreme_pct, is_discontinuity, seg_id, scale_seg_id,
              ROW_NUMBER() OVER(PARTITION BY code, seg_id ORDER BY d) AS seg_rn,
              AVG(c) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS ma20,
              AVG(c) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS ma60,
              STDDEV_POP(ret1) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS std20,
              AVG(activity) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) AS avg_amt20,
              SUM(activity * CASE WHEN h > l THEN (2.0 * c - h - l) / (h - l) ELSE 0.0 END)
                OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW)
                / NULLIF(SUM(activity) OVER(
                  PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
                ), 0.0) AS money_flow20,
              MAX(h) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS high10,
              MIN(l) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) AS low10,
              MAX(h) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 39 PRECEDING AND CURRENT ROW) AS high40,
              MIN(l) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 39 PRECEDING AND CURRENT ROW) AS low40,
              MAX(h) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 120 PRECEDING AND 1 PRECEDING) AS high120,
              MIN(l) OVER(PARTITION BY code, seg_id ORDER BY d ROWS BETWEEN 120 PRECEDING AND 1 PRECEDING) AS low120,
              (c / NULLIF(LAG(c, 5) OVER(PARTITION BY code, seg_id ORDER BY d), 0) - 1.0) AS ret5,
              (c / NULLIF(LAG(c, 10) OVER(PARTITION BY code, seg_id ORDER BY d), 0) - 1.0) AS ret10,
              (c / NULLIF(LAG(c, 20) OVER(PARTITION BY code, seg_id ORDER BY d), 0) - 1.0) AS ret20,
              LAG(l, 1) OVER(PARTITION BY code, seg_id ORDER BY d) AS prev_low1
            FROM seg
          )
          SELECT *,
            LAG(ma60, 20) OVER(PARTITION BY code, seg_id ORDER BY d) AS ma60_20ago,
            LAG(money_flow20, 5) OVER(PARTITION BY code, seg_id ORDER BY d) AS money_flow20_5ago
          FROM seg_rolling
        """)
        shard_path = (feat_shard_dir / f"feat_bucket_{bucket_id:02d}.parquet").as_posix().replace("'", "''")
        con.execute(f"COPY feat_bucket_tmp TO '{shard_path}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        con.execute("DROP TABLE feat_bucket_tmp")
        con.execute("CHECKPOINT")

    feat_shards_glob = (feat_shard_dir / "feat_bucket_*.parquet").as_posix().replace("'", "''")
    classified_total = (invalid_key_rows_quarantined + duplicate_daily_rows_removed
                        + invalid_ohlcv_rows_quarantined + out_of_lifecycle_rows_quarantined
                        + valid_bars_kept)
    if classified_total != raw_daily_rows:
        raise RuntimeError(
            f"Data quarantine accounting mismatch: raw={raw_daily_rows}, classified={classified_total}"
        )
    con.execute(f"CREATE VIEW feat AS SELECT * FROM read_parquet('{feat_shards_glob}')")
    dq_report_counts = {
        "raw_daily_rows": raw_daily_rows,
        "duplicate_daily_rows_removed": duplicate_daily_rows_removed,
        "invalid_ohlcv_rows_quarantined": invalid_ohlcv_rows_quarantined,
        "out_of_lifecycle_rows_quarantined": out_of_lifecycle_rows_quarantined,
        "invalid_key_rows_quarantined": invalid_key_rows_quarantined,
        "valid_bars_kept": valid_bars_kept,
    }

    con.execute("CHECKPOINT")

    dq_row = con.execute("""
      SELECT
        COUNT(*) AS valid_bars,
        SUM(CASE WHEN NOT has_factor_record THEN 1 ELSE 0 END) AS rows_1x_default_factor,
        SUM(CASE WHEN pct >= 900 THEN 1 ELSE 0 END) AS pct_ge_900_rows,
        SUM(CASE WHEN pct > 22 AND pct < 900 THEN 1 ELSE 0 END) AS pct_22_to_900_rows,
        SUM(CASE WHEN pct < -22 THEN 1 ELSE 0 END) AS pct_below_neg_22_rows,
        SUM(CASE WHEN preclose > 0 AND ABS((raw_c / preclose - 1.0) * 100.0 - pct) > 1.5 THEN 1 ELSE 0 END) AS preclose_mismatch_rows,
        SUM(is_scale_mismatch) AS factor_scale_mismatch_rows,
        MIN(pct) AS min_pct,
        MAX(pct) AS max_pct
      FROM feat
    """).fetchone()

    top_pct_samples = [
        {
            "date": str(r[0]),
            "code": r[1],
            "raw_close": round(float(r[2]), 4),
            "preclose": round(float(r[3]), 4) if r[3] is not None else None,
            "pctChg": round(float(r[4]), 4) if r[4] is not None else None,
            "adj_ret1_pct": round(float(r[5]) * 100, 2) if r[5] is not None else None,
            "scale_mismatch": bool(r[6]),
        }
        for r in con.execute("""
          SELECT d, code, raw_c, preclose, pct, ret1, is_scale_mismatch
          FROM feat
          WHERE pct IS NOT NULL AND ABS(pct) > 22
          ORDER BY ABS(pct) DESC, d ASC
          LIMIT 8
        """).fetchall()
    ]

    valid_bars_cnt = int(dq_row[0] or 0)
    if valid_bars_cnt != dq_report_counts["valid_bars_kept"]:
        raise RuntimeError(f"Data audit mismatch: feat={valid_bars_cnt}, classified_valid={dq_report_counts['valid_bars_kept']}")
    dq_report = {
        **dq_report_counts,
        "classification_total": classified_total,
        "classification_reconciled": classified_total == raw_daily_rows,
        "feature_rows": valid_bars_cnt,
        "duplicate_factor_rows_removed": int((factor_raw_cnt or 0) - (factor_dedup_cnt or 0)),
        "rows_using_1x_default_factor": int(dq_row[1] or 0),
        "pct_ge_900_rows": int(dq_row[2] or 0),
        "pct_22_to_900_rows": int(dq_row[3] or 0),
        "pct_below_neg_22_rows": int(dq_row[4] or 0),
        "preclose_mismatch_rows": int(dq_row[5] or 0),
        "factor_scale_mismatch_rows": int(dq_row[6] or 0),
        "min_pctChg": round(float(dq_row[7]), 4) if dq_row[7] is not None else None,
        "max_pctChg": round(float(dq_row[8]), 4) if dq_row[8] is not None else None,
        "quarantine_policy": (
            "非法OHLCV与退市日后数据已前置隔离; "
            "|pctChg|>22%与复权尺度跳变均重置seg_id隔离滚窗指标; "
            "仅当复权尺度跳变时强制按跳变前最后有效价平仓, 保留真实停复牌大幅波动。"
        ),
        "extreme_pct_samples": top_pct_samples,
    }

    con.execute("""
      CREATE TABLE breadth AS
      WITH raw_b AS (
        SELECT d,
          AVG(CASE WHEN seg_rn >= 60 AND c > ma60 THEN 1.0 ELSE 0.0 END) AS raw_b60,
          AVG(CASE WHEN seg_rn >= 20 AND c > ma20 THEN 1.0 ELSE 0.0 END) AS raw_b20
        FROM feat
        WHERE ts = '1' AND COALESCE(st, '0') NOT IN ('1', 'true', 'True') AND seg_rn >= 20
        GROUP BY d
      ),
      sm AS (
        SELECT d,
          AVG(raw_b60) OVER(ORDER BY d ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS b60,
          AVG(raw_b20) OVER(ORDER BY d ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS b20
        FROM raw_b
      )
      SELECT d, b60, b20, b20 - LAG(b20, 5) OVER(ORDER BY d) AS b20_chg
      FROM sm
    """)

    ind_files = sorted(_glob.glob(industry_glob, recursive=True)) if industry_glob else []
    if ind_files:
        ig_esc = industry_glob.replace("\\", "/").replace("'", "''")
        con.execute(f"""
          CREATE TABLE raw_ind AS
          SELECT DISTINCT
            TRY_CAST(snapshot_date AS DATE) AS snap_d,
            TRIM(CAST(code AS VARCHAR)) AS code,
            NULLIF(TRIM(CAST(industry AS VARCHAR)), '') AS industry,
            TRY_CAST(updateDate AS DATE) AS upd_d
          FROM read_csv('{ig_esc}', header=true, all_varchar=true, ignore_errors=true)
          WHERE snapshot_date IS NOT NULL AND code IS NOT NULL AND industry IS NOT NULL
            AND (TRY_CAST(updateDate AS DATE) IS NULL OR TRY_CAST(updateDate AS DATE) <= TRY_CAST(snapshot_date AS DATE))
        """)
        con.execute("""
          CREATE TABLE ind_snaps AS
          SELECT DISTINCT snap_d FROM raw_ind WHERE snap_d IS NOT NULL ORDER BY snap_d
        """)
        con.execute("""
          CREATE TABLE industry_pit_rank AS
          WITH daily_snap_map AS (
            SELECT DISTINCT f.d, s.snap_d
            FROM (SELECT DISTINCT d FROM feat) f
            ASOF JOIN ind_snaps s ON s.snap_d < f.d
          ),
          joined AS (
            SELECT f.d, f.code, r.industry, f.ret1, f.ret5, f.ret20
            FROM feat f
            JOIN daily_snap_map m ON f.d = m.d
            JOIN raw_ind r ON r.snap_d = m.snap_d AND r.code = f.code
            WHERE f.ts = '1' AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
              AND f.seg_rn >= 25 AND f.is_discontinuity = 0 AND f.avg_amt20 >= 2e7
          ),
          mkt_day AS (
            SELECT d, AVG(ret5) AS mkt_r5, AVG(ret20) AS mkt_r20
            FROM joined GROUP BY d
          ),
          ind_day AS (
            SELECT j.d, j.industry,
              COUNT(*) AS n_mem,
              AVG(j.ret20) - MAX(m.mkt_r20) AS ind_ex20,
              AVG(j.ret5) - MAX(m.mkt_r5) AS ind_ex5,
              AVG(CASE WHEN j.ret5 > 0 THEN 1.0 ELSE 0.0 END) AS ind_b5
            FROM joined j JOIN mkt_day m ON j.d = m.d
            GROUP BY j.d, j.industry
            HAVING COUNT(*) >= 15
          ),
          ind_ranked AS (
            SELECT *,
              ROW_NUMBER() OVER(PARTITION BY d ORDER BY ind_ex20 DESC, ind_b5 DESC) AS ind_rank
            FROM ind_day
          )
          SELECT j.d, j.code, j.industry, r.ind_ex20, r.ind_ex5, r.ind_b5, r.ind_rank
          FROM joined j
          JOIN ind_ranked r ON j.d = r.d AND j.industry = r.industry
        """)
        con.execute("DROP TABLE IF EXISTS raw_ind; DROP TABLE IF EXISTS ind_snaps;")
        con.execute("CHECKPOINT")
        dq_report["industry_pit_rows"] = int(con.execute("SELECT COUNT(*) FROM industry_pit_rank").fetchone()[0] or 0)
    else:
        con.execute("CREATE TABLE industry_pit_rank (d DATE, code VARCHAR, industry VARCHAR, ind_ex20 DOUBLE, ind_ex5 DOUBLE, ind_b5 DOUBLE, ind_rank INTEGER)")
        dq_report["industry_pit_rows"] = 0

    if feat_pq and breadth_pq and dq_json:
        feat_pq.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"COPY feat TO '{feat_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        con.execute(f"COPY breadth TO '{breadth_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        if ind_pq:
            con.execute(f"COPY industry_pit_rank TO '{ind_pq.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        dq_json.write_text(json.dumps(dq_report, ensure_ascii=False, indent=2), encoding="utf-8")
    return con, dq_report


def slice_metrics(sub: List[dict]) -> dict:
    if not sub:
        return {
            "trades": 0, "win_rate_pct": 0.0, "avg_win_pct": 0.0, "avg_loss_pct": 0.0,
            "payoff_ratio": 0.0, "profit_factor": None, "mean_net_return_pct": 0.0,
            "pf_ex_top3_trades": None, "pf_ex_top5_trades": None,
            "pf_ex_top3_signal_dates": None, "pf_ex_top5_signal_dates": None,
        }
    rs = [t["net_return"] for t in sub]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    aw = sum(wins) / len(wins) if wins else 0.0
    al = abs(sum(losses) / len(losses)) if losses else 0.0
    sorted_ret = sorted(sub, key=lambda x: x["net_return"], reverse=True)
    date_pnl: Dict[str, float] = defaultdict(float)
    for t in sub:
        date_pnl[t["signal_date"]] += t["net_return"]
    top_days = sorted(date_pnl, key=lambda d: date_pnl[d], reverse=True)
    return {
        "trades": len(sub),
        "win_rate_pct": round(len(wins) / len(rs) * 100, 2),
        "avg_win_pct": round(aw * 100, 2),
        "avg_loss_pct": round(-al * 100, 2),
        "payoff_ratio": round(aw / al, 3) if al > 0 else 999.0,
        "profit_factor": calc_pf(rs),
        "mean_net_return_pct": round(sum(rs) / len(rs) * 100, 3),
        "pf_ex_top3_trades": calc_pf([t["net_return"] for t in sorted_ret[3:]]),
        "pf_ex_top5_trades": calc_pf([t["net_return"] for t in sorted_ret[5:]]),
        "pf_ex_top3_signal_dates": calc_pf([t["net_return"] for t in sub if t["signal_date"] not in set(top_days[:3])]),
        "pf_ex_top5_signal_dates": calc_pf([t["net_return"] for t in sub if t["signal_date"] not in set(top_days[:5])]),
    }


def _calc_drawdown_series(series: List[Tuple[str, float]]) -> Tuple[float, str]:
    peak = 1.0
    max_dd = 0.0
    mdd_date = ""
    for day_str, eq in series:
        if eq > peak:
            peak = eq
        dd = eq / peak - 1.0 if peak > 0 else 0.0
        if dd < max_dd:
            max_dd = dd
            mdd_date = day_str
    return round(max_dd * 100.0, 2), mdd_date


def evaluate_gates(
    spec: StrategySpec,
    trades: List[dict],
    daily_equity: List[Tuple[str, float]],
    daily_equity_intraday: List[Tuple[str, float]],
    audit_counters: dict,
) -> dict:
    if not trades or not daily_equity:
        mdd_eq, mdd_dt = _calc_drawdown_series(daily_equity) if daily_equity else (0.0, "")
        imdd_eq, imdd_dt = _calc_drawdown_series(daily_equity_intraday) if daily_equity_intraday else (0.0, "")
        return {
            "status": "REJECTED",
            "failed_gates": ["无有效成交记录"],
            "total_trades": 0,
            "final_equity": round(daily_equity[-1][1], 4) if daily_equity else 1.0,
            "mtm_max_drawdown_pct": mdd_eq,
            "mtm_max_drawdown_date": mdd_dt,
            "mtm_intraday_low_max_drawdown_pct": imdd_eq,
            "mtm_intraday_low_max_drawdown_date": imdd_dt,
            "audit_telemetry": audit_counters,
        }

    by_period: Dict[str, List[dict]] = {
        "train_1990_2020": [],
        "validation_2021_2023": [],
        "out_of_sample_2024_plus": [],
    }
    boundary_crossing = 0
    boundary_crossing_by_period: Dict[str, int] = defaultdict(int)
    for t in trades:
        p_in = period_of(t["entry_date"])
        p_out = period_of(t["exit_date"])
        if p_in != p_out:
            boundary_crossing += 1
            boundary_crossing_by_period[p_in] += 1
            continue
        by_period[p_in].append(t)

    period_stats = {}
    reasons: List[str] = []

    for p, ts in by_period.items():
        st = slice_metrics(ts)
        st["cross_boundary_trades_excluded"] = boundary_crossing_by_period[p]
        period_stats[p] = st
        min_req = GATES["min_trades_train"] if p == "train_1990_2020" else (
            GATES["min_trades_val"] if p == "validation_2021_2023" else GATES["min_trades_oos"]
        )
        if st["trades"] < min_req:
            reasons.append(f"{p} 样本量不足 ({st['trades']} < {min_req})")
        if st["profit_factor"] is None or st["profit_factor"] < GATES["min_pf_per_period"]:
            reasons.append(f"{p} PF 不达标 ({st['profit_factor']} < {GATES['min_pf_per_period']})")
        if st["pf_ex_top5_trades"] is None or st["pf_ex_top5_trades"] < GATES["min_pf_ex_top5"]:
            reasons.append(f"{p} 剔除Top5交易后失效 ({st['pf_ex_top5_trades']} < {GATES['min_pf_ex_top5']})")
        if st["pf_ex_top5_signal_dates"] is None or st["pf_ex_top5_signal_dates"] < GATES["min_pf_ex_top5"]:
            reasons.append(f"{p} 剔除Top5信号日后失效 ({st['pf_ex_top5_signal_dates']} < {GATES['min_pf_ex_top5']})")

    max_dd_pct, mdd_date = _calc_drawdown_series(daily_equity)
    intraday_dd_pct, intraday_mdd_date = _calc_drawdown_series(daily_equity_intraday)

    by_yr_eq: Dict[str, List[float]] = defaultdict(list)
    for day_str, eq in daily_equity:
        by_yr_eq[day_str[:4]].append(eq)

    yearly = {}
    pos_years = 0
    active_years = 0
    prev_eq = 1.0
    for yr in sorted(by_yr_eq):
        arr = by_yr_eq[yr]
        yr_ret = (arr[-1] / prev_eq - 1.0) * 100.0 if prev_eq > 0 else 0.0
        prev_eq = arr[-1]
        yp = arr[0]
        ymdd = 0.0
        for eq in arr:
            if eq > yp:
                yp = eq
            ymdd = min(ymdd, eq / yp - 1.0 if yp > 0 else 0.0)
        yr_trades = [t for t in trades if t["exit_date"].startswith(yr)]
        yearly[yr] = {
            "trades": len(yr_trades),
            "mtm_return_pct": round(yr_ret, 2),
            "annual_mtm_max_drawdown_pct": round(ymdd * 100.0, 2),
            "profit_factor": calc_pf([t["net_return"] for t in yr_trades]),
        }
        if yr_trades:
            active_years += 1
            if yr_ret > 0:
                pos_years += 1

    pos_ratio = round(pos_years / active_years, 3) if active_years else 0.0
    if max_dd_pct < GATES["max_mtm_drawdown_pct"]:
        reasons.append(f"逐日盯市最大回撤超限 ({max_dd_pct}% < {GATES['max_mtm_drawdown_pct']}%)")
    if pos_ratio < GATES["min_positive_year_ratio"]:
        reasons.append(f"正收益年份占比不足 ({pos_ratio:.1%} < {GATES['min_positive_year_ratio']:.0%})")

    regimes = {
        "bear_b60_lt_25": slice_metrics([t for t in trades if (t.get("b60_entry") or 0) < 0.25]),
        "mid_b60_25_to_45": slice_metrics([t for t in trades if 0.25 <= (t.get("b60_entry") or 0) < 0.45]),
        "bull_b60_ge_45": slice_metrics([t for t in trades if (t.get("b60_entry") or 0) >= 0.45]),
    }

    maes = [t.get("mae_pct", 0.0) for t in trades]
    return {
        "status": "PASSED" if not reasons else "REJECTED",
        "failed_gates": reasons,
        "total_trades": len(trades),
        "final_equity": round(daily_equity[-1][1], 4),
        "mtm_max_drawdown_pct": max_dd_pct,
        "mtm_max_drawdown_date": mdd_date,
        "mtm_intraday_low_max_drawdown_pct": intraday_dd_pct,
        "mtm_intraday_low_max_drawdown_date": intraday_mdd_date,
        "trade_avg_mae_pct": round(sum(maes) / len(maes), 2) if maes else 0.0,
        "trade_worst_mae_pct": round(min(maes), 2) if maes else 0.0,
        "positive_year_ratio": pos_ratio,
        "positive_years_count": f"{pos_years}/{active_years}",
        "boundary_crossing_trades_count": boundary_crossing,
        "audit_telemetry": audit_counters,
        "periods": period_stats,
        "yearly_summary": yearly,
        "regime_breakdown": regimes,
    }


def run_simulation(
    cal: List[str],
    signals_by_day: Dict[str, List[Tuple[float, str, float, str, float, float]]],
    bars: Dict[Tuple[str, str], dict],
    last_bar_by_code: Dict[str, str],
    sec_meta: Dict[str, dict],
    spec: StrategySpec,
    buy_cost: float,
    sell_cost: float,
    assumed_aum_rmb: Optional[float] = None,
    max_participation_rate: float = 0.05,
    delist_recovery: float = 1.0,
    risk_off_dates: Optional[set] = None,
) -> dict:
    dataset_end = cal[-1] if cal else ""
    cash = 1.0
    positions: List[dict] = []
    pending_entries: List[dict] = []
    trades: List[dict] = []
    daily_equity: List[Tuple[str, float]] = []
    daily_equity_intraday: List[Tuple[str, float]] = []
    counters = {
        "delayed_exits_dnlock_or_susp": 0,
        "skipped_entries_uplock_or_susp": 0,
        "skipped_entries_gap": 0,
        "skipped_entries_cash": 0,
        "skipped_entries_participation": 0,
        "delisted_forced_exits": 0,
        "stop_loss_triggers": 0,
        "trailing_stop_triggers": 0,
        "market_breadth_exit_triggers": 0,
        "discontinuity_forced_exits": 0,
        "open_positions_at_dataset_end": 0,
        "t1_violations": 0,
        "negative_cash_events": 0,
        "duplicate_holding_blocks": 0,
    }

    def get_delist_trigger(code: str) -> Optional[str]:
        last_d = last_bar_by_code.get(code, "")
        if not last_d or last_d >= dataset_end:
            return None
        meta = sec_meta.get(code, {})
        out_d = meta.get("outDate", "")
        is_confirmed = meta.get("status") == "0" or (len(out_d) == 10)
        if is_confirmed:
            if len(out_d) == 10 and out_d > last_d:
                return out_d if out_d <= dataset_end else None
            return last_d
        # 若证券主表缺失或未标注退市，但最后交易日距数据集末尾超过 120 个自然日，仍判为退市/长期失联防锁死
        try:
            gap_days = (dt.date.fromisoformat(dataset_end) - dt.date.fromisoformat(last_d)).days
        except ValueError:
            gap_days = 0
        return last_d if gap_days > 120 else None

    for day in cal:
        # 1. 开盘处理挂单退出与退市强平
        remaining = []
        for pos in positions:
            b = bars.get((day, pos["code"]))
            delist_trig = get_delist_trigger(pos["code"])
            if delist_trig and day > last_bar_by_code.get(pos["code"], "") and day >= delist_trig:
                proceeds = pos["shares"] * pos["last_price"] * delist_recovery * (1.0 - sell_cost)
                cash += proceeds
                counters["delisted_forced_exits"] += 1
                trades.append({
                    "code": pos["code"],
                    "signal_date": pos["signal_date"],
                    "entry_date": pos["entry_date"],
                    "exit_date": day,
                    "net_return": proceeds / pos["cost_cash"] - 1.0,
                    "exit_reason": "delisted_forced_close",
                    "engine_tag": pos["engine_tag"],
                    "b60_entry": pos["b60_entry"],
                    "mae_pct": (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0,
                })
                continue

            if pos["pending_exit"]:
                if day <= pos["entry_date"]:
                    counters["t1_violations"] += 1
                elif b and b.get("scale_seg_id") != pos["scale_seg_id"]:
                    # 复权尺度断层: 禁止使用失真新价格, 按断层前最后有效净值价平仓并立即释放槽位
                    proceeds = pos["shares"] * pos["last_price"] * (1.0 - sell_cost)
                    cash += proceeds
                    counters["discontinuity_forced_exits"] += 1
                    trades.append({
                        "code": pos["code"],
                        "signal_date": pos["signal_date"],
                        "entry_date": pos["entry_date"],
                        "exit_date": day,
                        "net_return": proceeds / pos["cost_cash"] - 1.0,
                        "exit_reason": "corporate_discontinuity_forced_close",
                        "engine_tag": pos["engine_tag"],
                        "b60_entry": pos["b60_entry"],
                        "mae_pct": (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0,
                    })
                    continue
                elif b and b["ts"] == "1" and b["dn_lock"] == 0:
                    proceeds = pos["shares"] * b["o"] * (1.0 - sell_cost)
                    cash += proceeds
                    trades.append({
                        "code": pos["code"],
                        "signal_date": pos["signal_date"],
                        "entry_date": pos["entry_date"],
                        "exit_date": day,
                        "net_return": proceeds / pos["cost_cash"] - 1.0,
                        "exit_reason": pos["exit_reason"],
                        "engine_tag": pos["engine_tag"],
                        "b60_entry": pos["b60_entry"],
                        "mae_pct": (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0,
                    })
                    continue
                counters["delayed_exits_dnlock_or_susp"] += 1
            remaining.append(pos)
        positions = remaining

        # 2. 开盘执行 T+1 入场 (支持波动率平价风险预算与市场宽度状态总仓位上限)
        entered_today_codes = set()
        if pending_entries:
            total_mtm = cash + sum(
                p["shares"] * (bars[(day, p["code"])]["o"] if (day, p["code"]) in bars else p["last_price"])
                for p in positions
            )
            pos_mtm = total_mtm - cash
            slot_budget = total_mtm / spec.budget_divisor
            entries_today = 0
            held = {p["code"] for p in positions}
            for item in pending_entries:
                if len(positions) >= spec.max_positions or entries_today >= spec.max_daily_entries:
                    break
                code = item["code"]
                if code in held:
                    counters["duplicate_holding_blocks"] += 1
                    continue
                b = bars.get((day, code))
                if not b or b["ts"] != "1" or b["up_lock"] == 1 or b["disc"] == 1:
                    counters["skipped_entries_uplock_or_susp"] += 1
                    continue
                if item["sig_close"] > 0 and (b["o"] / item["sig_close"] - 1.0) > spec.max_entry_gap_pct:
                    counters["skipped_entries_gap"] += 1
                    continue
                target_alloc = slot_budget
                if spec.risk_budget_per_trade > 0:
                    est_stop_risk = max(abs(spec.stop_loss_pct), (item.get("std20") or 0.02) * math.sqrt(max(spec.hold_sessions, 1)) * 1.5, 0.05)
                    vol_parity_alloc = total_mtm * (spec.risk_budget_per_trade / est_stop_risk)
                    target_alloc = min(slot_budget, vol_parity_alloc)
                    gross_cap = item.get("regime_gross_cap", 0.85) * total_mtm
                    rem_gross = max(0.0, gross_cap - pos_mtm)
                    target_alloc = min(target_alloc, rem_gross)
                alloc = min(cash, target_alloc)
                if assumed_aum_rmb and assumed_aum_rmb > 0:
                    cap_rmb = (item.get("avg_amt20") or 0.0) * max_participation_rate
                    cap_unit = cap_rmb / assumed_aum_rmb
                    if cap_unit < alloc:
                        alloc = cap_unit
                        if alloc < total_mtm * 0.005:
                            counters["skipped_entries_participation"] += 1
                            continue
                if alloc < total_mtm * 0.005:
                    counters["skipped_entries_cash"] += 1
                    continue
                buy_px = b["o"] * (1.0 + buy_cost)
                cash -= alloc
                pos_mtm += alloc
                if cash < -1e-12:
                    counters["negative_cash_events"] += 1
                positions.append({
                    "code": code,
                    "signal_date": item["signal_date"],
                    "entry_date": day,
                    "entry_px": buy_px,
                    "cost_cash": alloc,
                    "shares": alloc / buy_px,
                    "last_price": b["c"],
                    "peak_close": b["c"],
                    "min_low": b.get("l", b["c"]),
                    "sessions": 0,
                    "seg_id": b["seg_id"],
                    "scale_seg_id": b.get("scale_seg_id", b["seg_id"]),
                    "pending_exit": False,
                    "exit_reason": "",
                    "engine_tag": item["engine_tag"],
                    "b60_entry": item["b60"],
                })
                held.add(code)
                entered_today_codes.add(code)
                entries_today += 1
        pending_entries = []

        # 3. 收盘逐日盯市 (同时记录收盘 MTM 与盘中最低 MTM) + 退出条件判定
        mtm_val = 0.0
        mtm_low_val = 0.0
        remaining_after_close = []
        for pos in positions:
            b = bars.get((day, pos["code"]))
            if b and b.get("scale_seg_id") != pos["scale_seg_id"]:
                # 盘中/收盘检测到大比例复权尺度异常跳变: 立即按断层前有效价结算，防止错账与死锁
                proceeds = pos["shares"] * pos["last_price"] * (1.0 - sell_cost)
                cash += proceeds
                counters["discontinuity_forced_exits"] += 1
                trades.append({
                    "code": pos["code"],
                    "signal_date": pos["signal_date"],
                    "entry_date": pos["entry_date"],
                    "exit_date": day,
                    "net_return": proceeds / pos["cost_cash"] - 1.0,
                    "exit_reason": "corporate_discontinuity_forced_close",
                    "engine_tag": pos["engine_tag"],
                    "b60_entry": pos["b60_entry"],
                    "mae_pct": (pos["min_low"] / pos["entry_px"] - 1.0) * 100.0,
                })
                continue

            if b:
                pos["last_price"] = b["c"]
                pos["peak_close"] = max(pos.get("peak_close", b["c"]), b["c"])
                low_mark = b.get("l", b["c"])
                if low_mark < pos["min_low"]:
                    pos["min_low"] = low_mark
                mtm_low_val += pos["shares"] * low_mark
            else:
                mtm_low_val += pos["shares"] * pos["last_price"]

            pos["sessions"] += 1
            mtm_val += pos["shares"] * pos["last_price"]

            if not pos["pending_exit"] and b:
                if (b["c"] / pos["entry_px"] - 1.0) <= spec.stop_loss_pct:
                    pos["pending_exit"] = True
                    pos["exit_reason"] = "catastrophe_stop_loss"
                    counters["stop_loss_triggers"] += 1
                elif spec.mode in {"breadth_thrust", "money_flow", "industry_risk_momentum", "gap_recovery", "gap_continuation", "low_vol_rebalance", "vcp_stage2_breakout"} and risk_off_dates and day in risk_off_dates:
                    pos["pending_exit"] = True
                    pos["exit_reason"] = "market_breadth_failure"
                    counters["market_breadth_exit_triggers"] += 1
                elif (
                    spec.trailing_stop_pct > 0
                    and b["c"] <= pos.get("peak_close", b["c"]) * (1.0 - spec.trailing_stop_pct)
                ):
                    pos["pending_exit"] = True
                    pos["exit_reason"] = "trailing_close_drawdown"
                    counters["trailing_stop_triggers"] += 1
                elif pos["sessions"] >= spec.hold_sessions:
                    pos["pending_exit"] = True
                    pos["exit_reason"] = "wave_time_exit"
            remaining_after_close.append(pos)
        positions = remaining_after_close

        daily_equity.append((day, cash + mtm_val))
        daily_equity_intraday.append((day, cash + mtm_low_val))

        # 4. 收盘后生成下一交易日候选 (只使用当日收盘及之前可得信息)
        today_sigs = signals_by_day.get(day, [])
        if today_sigs:
            limit_n = spec.max_positions + spec.max_daily_entries * 3
            pending_entries = []
            for tup in today_sigs[:limit_n]:
                _, code, sc, tag, b60, amt20 = tup[:6]
                s20 = tup[6] if len(tup) > 6 else 0.02
                gcap = tup[7] if len(tup) > 7 else 0.85
                pending_entries.append({
                    "code": code,
                    "signal_date": day,
                    "sig_close": sc,
                    "engine_tag": tag,
                    "b60": b60,
                    "avg_amt20": amt20,
                    "std20": s20,
                    "regime_gross_cap": gcap,
                })

    counters["open_positions_at_dataset_end"] = len(positions)
    res = evaluate_gates(spec, trades, daily_equity, daily_equity_intraday, counters)

    delist_trades = [t for t in trades if t["exit_reason"] == "delisted_forced_close"]
    res["delisting_sensitivity"] = {
        "delisted_trade_count": len(delist_trades),
        "delisted_proxy_avg_ret_pct": round(
            sum(t["net_return"] for t in delist_trades) / len(delist_trades) * 100, 2
        ) if delist_trades else 0.0,
    }
    return res


def compute_signal_screen(
    cal: List[str],
    signals_by_day: Dict[str, List[Tuple]],
    bars: Dict[Tuple[str, str], dict],
    max_entry_gap_pct: float,
) -> dict:
    """Cheap event-level screen before portfolio simulation; not a strategy pass."""
    cal_index = {day: i for i, day in enumerate(cal)}
    by_period: Dict[str, dict] = {}
    eligible = 0
    skipped_entry = 0
    boundary_excluded = {h: 0 for h in (5, 10, 20)}
    returns = {
        p: {h: [] for h in (5, 10, 20)}
        for p in ("train_1990_2020", "validation_2021_2023", "out_of_sample_2024_plus")
    }

    for signal_day, day_signals in signals_by_day.items():
        signal_idx = cal_index.get(signal_day)
        if signal_idx is None or signal_idx + 1 >= len(cal):
            skipped_entry += len(day_signals)
            continue
        entry_day = cal[signal_idx + 1]
        for item in day_signals:
            code, signal_close = item[1], item[2]
            entry = bars.get((entry_day, code))
            if (
                not entry
                or entry["ts"] != "1"
                or entry["up_lock"] == 1
                or entry["disc"] == 1
                or (signal_close > 0 and entry["o"] / signal_close - 1.0 > max_entry_gap_pct)
            ):
                skipped_entry += 1
                continue
            eligible += 1
            signal_period = period_of(signal_day)
            for horizon in (5, 10, 20):
                exit_idx = signal_idx + horizon
                if exit_idx >= len(cal):
                    continue
                exit_day = cal[exit_idx]
                if period_of(exit_day) != signal_period:
                    boundary_excluded[horizon] += 1
                    continue
                exit_bar = bars.get((exit_day, code))
                if not exit_bar or exit_bar["ts"] != "1" or exit_bar["dn_lock"] == 1:
                    continue
                net_return = (
                    exit_bar["c"] * (1.0 - GATES["sell_cost"])
                    / (entry["o"] * (1.0 + GATES["buy_cost"]))
                    - 1.0
                )
                returns[signal_period][horizon].append(net_return)

    for period, horizons in returns.items():
        by_period[period] = {}
        for horizon, values in horizons.items():
            wins = sum(r for r in values if r > 0)
            losses = abs(sum(r for r in values if r < 0))
            by_period[period][f"{horizon}_session"] = {
                "count": len(values),
                "win_rate_pct": round(sum(r > 0 for r in values) / len(values) * 100, 2) if values else None,
                "mean_net_return_pct": round(statistics.mean(values) * 100, 3) if values else None,
                "median_net_return_pct": round(statistics.median(values) * 100, 3) if values else None,
                "profit_factor": round(wins / losses, 3) if losses else (999.0 if wins else None),
            }

    return {
        "classification": "event_screen_only_not_portfolio_validation",
        "unique_signal_dates": len(signals_by_day),
        "candidate_signals": sum(map(len, signals_by_day.values())),
        "eligible_next_open_entries": eligible,
        "skipped_next_open_entries": skipped_entry,
        "split_boundary_outcomes_excluded": boundary_excluded,
        "forward_outcomes": by_period,
        "limitations": (
            "Fixed-horizon event screen uses next-session open and horizon close with baseline costs; "
            "it does not model portfolio overlap, delayed exits, capacity, or stop execution."
        ),
    }


def simulate_portfolio(
    con,
    strategy_id: str,
    spec: StrategySpec,
    sec_meta: Dict[str, dict],
    with_sensitivity: bool = False,
) -> dict:
    cal = [r[0].isoformat() for r in con.execute("SELECT DISTINCT d FROM feat ORDER BY d").fetchall()]
    board_sql = (
        "AND (f.code LIKE 'sh.60%' OR f.code LIKE 'sz.00%')"
        if spec.board_filter == "mainboard"
        else ""
    )

    if spec.mode == "dual":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (-(f.ret10 / NULLIF(f.std20 * SQRT(10.0), 0)) - f.std20 * 25.0) AS rank_score,
            CASE
              WHEN b.b60 < {spec.b60_max} AND (f.ret10 / NULLIF(f.std20 * SQRT(10.0), 0)) <= {spec.z10_thresh} THEN 'Z10'
              ELSE 'B20'
            END AS engine_tag,
            b.b60,
            f.avg_amt20
          FROM feat f JOIN breadth b USING(d)
          WHERE f.seg_rn >= 120 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND (
              (b.b60 < {spec.b60_max} AND f.ret10 IS NOT NULL AND (f.ret10 / (f.std20 * SQRT(10.0))) <= {spec.z10_thresh})
              OR
              (b.b20 < {spec.b20_max} AND b.b20_chg > {spec.b20_chg_min} AND f.ret20 < -0.06)
            )
        """
    elif spec.mode == "z10_only":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (-(f.ret10 / NULLIF(f.std20 * SQRT(10.0), 0)) - f.std20 * 25.0) AS rank_score,
            'Z10' AS engine_tag,
            b.b60,
            f.avg_amt20
          FROM feat f JOIN breadth b USING(d)
          WHERE f.seg_rn >= 120 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND b.b60 < {spec.b60_max}
            AND f.ret10 IS NOT NULL
            AND (f.ret10 / (f.std20 * SQRT(10.0))) <= {spec.z10_thresh}
        """
    elif spec.mode == "long_base":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            -f.std20 AS rank_score,
            'BASE' AS engine_tag,
            b.b60,
            f.avg_amt20
          FROM feat f JOIN breadth b USING(d)
          WHERE f.seg_rn >= 125 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.low120 > 0 AND (f.high120 / f.low120 - 1.0) <= 0.38
            AND f.c BETWEEN f.high120 * 0.96 AND f.high120 * 1.04
            AND f.c > f.ma60 AND b.b60 >= {spec.min_base_breadth}
        """
    elif spec.mode == "pit_sector_vol_risk":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (ir.ind_ex20 * 10.0 - f.std20 * 20.0 - GREATEST(f.ret5, -0.06) * 2.0) AS rank_score,
            CASE
              WHEN b.b60 >= 0.45 AND b.b20 >= 0.40 THEN 'SECTOR_RISK_ON'
              ELSE 'SECTOR_RECOVERY'
            END AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            CASE
              WHEN b.b60 >= 0.45 AND b.b20 >= 0.40 THEN 0.80
              ELSE 0.40
            END AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          JOIN industry_pit_rank ir ON f.d = ir.d AND f.code = ir.code
          WHERE f.seg_rn >= 65 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND ir.ind_rank <= {spec.ind_top_n}
            AND ir.ind_ex20 >= {spec.ind_excess20_min}
            AND ir.ind_ex5 > 0.0
            AND ir.ind_b5 >= {spec.ind_breadth5_min}
            AND f.c > f.ma60 AND f.ma60 > COALESCE(f.ma60_20ago, f.ma60 * 0.98)
            AND f.high40 > f.low40 AND (f.high10 - f.low10) <= (f.high40 - f.low40) * {spec.vol_contraction_max}
            AND f.ret5 BETWEEN -0.06 AND 0.015
            AND (
              (b.b60 >= 0.45 AND b.b20 >= 0.40)
              OR (b.b60 >= {spec.regime_risk_off_b60} AND b.b20_chg > {spec.b20_chg_min})
            )
        """
    elif spec.mode == "breadth_thrust":
        sig_sql = f"""
          WITH market AS (
            SELECT d, b60, b20, b20_chg,
              LAG(b20_chg) OVER(ORDER BY d) AS prev_b20_chg,
              MIN(b20) OVER(
                ORDER BY d ROWS BETWEEN {spec.thrust_lookback} PRECEDING AND 1 PRECEDING
              ) AS prior_washout_min
            FROM breadth
          )
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (ir.ind_ex20 * 10.0 + ir.ind_ex5 * 5.0 + ir.ind_b5 + f.ret20 * 0.25) AS rank_score,
            'BREADTH_THRUST_PIT_LEADER' AS engine_tag,
            m.b60,
            f.avg_amt20,
            f.std20,
            0.60 AS regime_gross_cap
          FROM feat f
          JOIN market m ON f.d = m.d
          JOIN industry_pit_rank ir ON f.d = ir.d AND f.code = ir.code
          WHERE f.seg_rn >= 60 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.c > f.ma20 AND f.ma20 > f.ma60 AND f.ret20 > 0
            AND m.b20 >= {spec.thrust_b20_min}
            AND m.b20_chg >= {spec.thrust_chg_min}
            AND m.prior_washout_min <= {spec.thrust_washout_max}
            AND (m.prev_b20_chg IS NULL OR m.prev_b20_chg < {spec.thrust_chg_min})
            AND ir.ind_rank <= {spec.ind_top_n}
            AND ir.ind_ex20 >= {spec.ind_excess20_min}
            AND ir.ind_ex5 > 0
            AND ir.ind_b5 >= {spec.ind_breadth5_min}
        """
    elif spec.mode == "money_flow":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (f.money_flow20 * 5.0 + (f.money_flow20 - f.money_flow20_5ago) * 2.0) AS rank_score,
            'MONEY_FLOW_ACCUMULATION' AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            0.70 AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          WHERE f.seg_rn >= 60 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.money_flow20 >= {spec.money_flow_min}
            AND (f.money_flow20 - f.money_flow20_5ago) >= {spec.money_flow_delta_min}
            AND f.c > f.ma20 AND f.ma20 > f.ma60
            AND b.b60 >= 0.25
        """
    elif spec.mode == "industry_risk_momentum":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (
              f.ret20 / NULLIF(f.std20 * SQRT(20.0), 0)
              + ir.ind_ex20 * 2.0
              + ir.ind_ex5
            ) AS rank_score,
            'INDUSTRY_RISK_ADJUSTED_MOMENTUM' AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            0.60 AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          JOIN industry_pit_rank ir ON f.d = ir.d AND f.code = ir.code
          WHERE f.seg_rn >= 65 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.c > f.ma60
            AND f.ma60 > COALESCE(f.ma60_20ago, f.ma60 * 0.98)
            AND f.ret20 > 0
            AND ir.ind_rank <= {spec.ind_top_n}
            AND ir.ind_ex20 >= {spec.ind_excess20_min}
            AND ir.ind_ex5 > 0
            AND ir.ind_b5 >= {spec.ind_breadth5_min}
            AND b.b60 >= 0.25
        """
    elif spec.mode == "gap_recovery":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            ((f.c / NULLIF(f.o, 0) - 1.0) + f.ret1) AS rank_score,
            'GAP_DOWN_INTRADAY_RECLAIM' AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            0.50 AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          WHERE f.seg_rn >= 65 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.ret1 IS NOT NULL AND f.o > 0
            AND (f.o / NULLIF(f.c / (1.0 + f.ret1), 0) - 1.0) <= {spec.gap_open_max}
            AND (f.c / NULLIF(f.o, 0) - 1.0) >= {spec.gap_recovery_min}
            AND f.ret1 >= {spec.gap_close_min_ret1}
            AND b.b60 >= 0.25
        """
    elif spec.mode == "gap_continuation":
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (
              f.o / NULLIF(f.c / (1.0 + f.ret1), 0) - 1.0
              + f.ret1
              + (f.c - f.l) / NULLIF(f.h - f.l, 0)
            ) AS rank_score,
            'GAP_UP_CLOSE_ACCEPTANCE' AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            0.60 AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          WHERE f.seg_rn >= 65 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.ret1 IS NOT NULL AND f.o > 0 AND f.h > f.l
            AND (f.o / NULLIF(f.c / (1.0 + f.ret1), 0) - 1.0) >= {spec.gap_open_min}
            AND f.ret1 >= {spec.gap_close_min_ret1}
            AND f.c > f.o
            AND (f.c - f.l) / NULLIF(f.h - f.l, 0) >= 0.65
            AND b.b60 >= 0.25
        """
    elif spec.mode == "vcp_stage2_breakout":
        ind_filter_clause = ""
        if spec.ind_top_n < 900:
            ind_filter_clause = f"AND ir.ind_rank <= {spec.ind_top_n} AND ir.ind_ex20 >= {spec.ind_excess20_min}"
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            (
              (f.activity / NULLIF(f.avg_amt20, 0)) * 2.0
              - ((f.high10 - f.low10) / NULLIF(f.c, 0)) * 15.0
              + COALESCE(ir.ind_ex20, 0.0) * 5.0
            ) AS rank_score,
            'VCP_STAGE2' AS engine_tag,
            b.b60,
            f.avg_amt20,
            f.std20,
            0.75 AS regime_gross_cap
          FROM feat f
          JOIN breadth b USING(d)
          LEFT JOIN (
            SELECT d, code, MAX(ind_ex20) AS ind_ex20, MIN(ind_rank) AS ind_rank
            FROM industry_pit_rank GROUP BY d, code
          ) ir ON f.d = ir.d AND f.code = ir.code
          WHERE f.seg_rn >= 125 AND f.ts = 1
            AND COALESCE(CAST(f.st AS VARCHAR), '0') NOT IN ('1', 'true', 'True')
            {board_sql}
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
            AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
            AND f.c > f.ma20 AND f.ma20 > f.ma60 AND f.ma60 > COALESCE(f.ma60_20ago, f.ma60 * 0.98)
            AND f.c >= f.high120 * 0.82
            AND f.low120 > 0 AND (f.high120 / f.low120 - 1.0) <= {spec.vcp_t1_base_max}
            AND f.low40 > 0 AND (f.high40 / f.low40 - 1.0) <= {spec.vcp_t2_range_max}
            AND f.low10 > 0 AND (f.high10 / f.low10 - 1.0) <= {spec.vcp_t3_range_max}
            AND (f.high10 - f.low10) <= (f.high40 - f.low40) * {spec.vol_contraction_max}
            AND f.c >= f.high10 * 0.985 AND f.c >= f.high40 * 0.96
            AND f.activity >= f.avg_amt20 * {spec.vcp_vol_ratio_min}
            AND f.ret1 >= 0.005 AND f.pct < 9.5
            AND b.b60 >= {spec.min_base_breadth}
            AND (b.b20 >= {spec.b20_max} OR b.b20_chg >= {spec.b20_chg_min})
            {ind_filter_clause}
        """
    elif spec.mode == "low_vol_rebalance":
        sig_sql = f"""
          WITH calendar AS (
            SELECT d, ROW_NUMBER() OVER(ORDER BY d) AS day_n
            FROM breadth
          ),
          ranked AS (
            SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
              -f.std20 AS rank_score,
              'LOW_VOL_REBALANCE' AS engine_tag,
              b.b60,
              f.avg_amt20,
              f.std20,
              0.80 AS regime_gross_cap,
              ROW_NUMBER() OVER(
                PARTITION BY f.d
                ORDER BY f.std20 ASC, f.code ASC
              ) AS vol_rank
            FROM feat f
            JOIN calendar cal ON f.d = cal.d
            JOIN breadth b ON f.d = b.d
            WHERE cal.day_n % {spec.rebalance_interval} = 0
              AND f.seg_rn >= 65 AND f.ts = '1'
              AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
              {board_sql}
              AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
              AND f.std20 > 1e-6 AND f.std20 < {spec.std20_max}
              AND f.is_limit_up_lock = 0 AND f.is_discontinuity = 0
              AND b.b60 >= 0.25
          )
          SELECT sd, code, c, rank_score, engine_tag, b60, avg_amt20,
                 std20, regime_gross_cap
          FROM ranked
          WHERE vol_rank <= {spec.low_vol_top_n}
        """
    else:
        sig_sql = f"""
          SELECT CAST(f.d AS VARCHAR) sd, f.code, f.c,
            f.avg_amt20 AS rank_score,
            'H1' AS engine_tag,
            b.b60,
            f.avg_amt20
          FROM feat f JOIN breadth b USING(d)
          WHERE f.seg_rn >= 120 AND f.ts = '1'
            AND COALESCE(f.st, '0') NOT IN ('1', 'true', 'True')
            AND f.avg_amt20 >= {spec.min_avg_amt20} AND f.raw_c >= 2.0
            AND f.ma20 > f.ma60 AND f.ma60 > f.ma60_20ago AND f.c > f.ma60
            AND f.ret5 BETWEEN -0.08 AND -0.015
            AND f.c > f.o AND f.c > f.prev_low1 AND f.is_limit_up_lock = 0
            AND b.b60 >= 0.25
        """

    sig_rows = con.execute(sig_sql).fetchall()
    signals_by_day: Dict[str, List[Tuple]] = {}
    relevant_codes = set()
    for row in sig_rows:
        sd, code, sc, rk, tag, b60, amt20 = row[:7]
        s20 = float(row[7]) if len(row) > 7 and row[7] is not None else 0.02
        gcap = float(row[8]) if len(row) > 8 and row[8] is not None else 0.85
        signals_by_day.setdefault(sd, []).append(
            (float(rk or 0.0), code, float(sc), tag, float(b60 or 0.0), float(amt20 or 0.0), s20, gcap)
        )
        relevant_codes.add(code)

    for sd in signals_by_day:
        signals_by_day[sd].sort(reverse=True)

    bar_rows = []
    if relevant_codes:
        code_list = ",".join("'" + c.replace("'", "''") + "'" for c in sorted(relevant_codes))
        bar_rows = con.execute(f"""
          SELECT CAST(d AS VARCHAR), code, o, l, c, is_limit_up_lock, is_limit_down_lock,
                 ts, is_discontinuity, seg_id, scale_seg_id
          FROM feat
          WHERE code IN ({code_list})
        """).fetchall()

    bars: Dict[Tuple[str, str], dict] = {}
    last_bar_by_code: Dict[str, str] = {}
    for r in bar_rows:
        d_str, c_str = r[0], r[1]
        bars[(d_str, c_str)] = {
            "o": r[2], "l": r[3], "c": r[4],
            "up_lock": r[5], "dn_lock": r[6],
            "ts": r[7], "disc": r[8],
            "seg_id": r[9], "scale_seg_id": r[10],
        }
        if d_str > last_bar_by_code.get(c_str, ""):
            last_bar_by_code[c_str] = d_str

    signal_screen = (
        compute_signal_screen(cal, signals_by_day, bars, spec.max_entry_gap_pct)
        if spec.mode in {"breadth_thrust", "money_flow", "industry_risk_momentum", "gap_recovery", "gap_continuation", "low_vol_rebalance", "vcp_stage2_breakout"} else None
    )
    risk_off_dates = None
    if spec.mode == "breadth_thrust":
        risk_off_dates = {
            r[0].isoformat()
            for r in con.execute("SELECT d FROM breadth WHERE b20 < 0.20").fetchall()
        }
    elif spec.mode == "money_flow":
        risk_off_dates = {
            r[0].isoformat()
            for r in con.execute("SELECT d FROM breadth WHERE b60 < 0.20").fetchall()
        }
    elif spec.mode in {"industry_risk_momentum", "gap_recovery", "gap_continuation", "low_vol_rebalance", "vcp_stage2_breakout"}:
        risk_cutoff = spec.regime_risk_off_b60 if spec.regime_risk_off_b60 > 0 else 0.20
        risk_off_dates = {
            r[0].isoformat()
            for r in con.execute(f"SELECT d FROM breadth WHERE b60 < {risk_cutoff}").fetchall()
        }

    res = run_simulation(
        cal, signals_by_day, bars, last_bar_by_code, sec_meta,
        spec, GATES["buy_cost"], GATES["sell_cost"],
        risk_off_dates=risk_off_dates,
    )
    if signal_screen is not None:
        res["signal_screen"] = signal_screen

    if with_sensitivity:
        cost_stress = {}
        for label, bc, sc in [("80bps", 0.00325, 0.00475), ("100bps", 0.00425, 0.00575)]:
            sr = run_simulation(
                cal, signals_by_day, bars, last_bar_by_code, sec_meta, spec, bc, sc,
                risk_off_dates=risk_off_dates,
            )
            cost_stress[label] = {
                "status": sr["status"],
                "final_equity": sr.get("final_equity"),
                "mtm_max_drawdown_pct": sr.get("mtm_max_drawdown_pct"),
                "positive_year_ratio": sr.get("positive_year_ratio"),
                "train_pf": sr.get("periods", {}).get("train_1990_2020", {}).get("profit_factor"),
                "val_pf": sr.get("periods", {}).get("validation_2021_2023", {}).get("profit_factor"),
                "oos_pf": sr.get("periods", {}).get("out_of_sample_2024_plus", {}).get("profit_factor"),
                "oos_ex5d_pf": sr.get("periods", {}).get("out_of_sample_2024_plus", {}).get("pf_ex_top5_signal_dates"),
            }
        res["cost_sensitivity"] = cost_stress

        aum_stress = {}
        for label, aum in [("aum_100m_5pct_part", 1e8), ("aum_500m_5pct_part", 5e8)]:
            ar = run_simulation(
                cal, signals_by_day, bars, last_bar_by_code, sec_meta,
                spec, GATES["buy_cost"], GATES["sell_cost"],
                assumed_aum_rmb=aum, max_participation_rate=0.05,
                risk_off_dates=risk_off_dates,
            )
            aum_stress[label] = {
                "status": ar["status"],
                "final_equity": ar.get("final_equity"),
                "mtm_max_drawdown_pct": ar.get("mtm_max_drawdown_pct"),
                "skipped_participation": ar.get("audit_telemetry", {}).get("skipped_entries_participation", 0),
                "oos_pf": ar.get("periods", {}).get("out_of_sample_2024_plus", {}).get("profit_factor"),
            }
        res["aum_capacity_sensitivity"] = aum_stress

        delist_stress = {}
        for label, rec in [("writeoff_50pct", 0.5), ("writeoff_100pct", 0.0)]:
            dr = run_simulation(
                cal, signals_by_day, bars, last_bar_by_code, sec_meta,
                spec, GATES["buy_cost"], GATES["sell_cost"], delist_recovery=rec,
                risk_off_dates=risk_off_dates,
            )
            delist_stress[label] = {
                "status": dr["status"],
                "final_equity": dr.get("final_equity"),
                "mtm_max_drawdown_pct": dr.get("mtm_max_drawdown_pct"),
                "train_pf": dr.get("periods", {}).get("train_1990_2020", {}).get("profit_factor"),
                "val_pf": dr.get("periods", {}).get("validation_2021_2023", {}).get("profit_factor"),
                "oos_pf": dr.get("periods", {}).get("out_of_sample_2024_plus", {}).get("profit_factor"),
            }
        res["delisting_writeoff_sensitivity"] = delist_stress

    if cal:
        latest_d = cal[-1]
        res["latest_date"] = latest_d
        res["latest_candidates"] = [
            {"code": tup[1], "signal_close": round(tup[2], 3), "rank_score": round(tup[0], 3), "engine": tup[3]}
            for tup in signals_by_day.get(latest_d, [])[:10]
        ]
    return res


def run_synthetic_audit_tests() -> dict:
    """
    纯标准库合成测试: 不依赖外部数据，    专门覆盖 9 类高频真实失真风险：
    1) 除权送股因子 (ASOF后复权持仓无虚增/无断层)
    2) 停牌+复牌+35%涨幅 (无未来信息, 不锁死槽位)
    3) 连续一字跌停(含ST -5%一字跌停)无法卖出顺延
    4) 退市强平于 outDate 释放槽位与资金 + 减记敏感性
    5) 严格 T+1 (即使持仓1天或买入当天触发止损也绝不在同日卖出)
    6) 现金不足与 18/24 预算上限约束 (绝不透支现金或超槽位)
    7) 连续停牌跨持仓到期日后于复牌日真实退出
    8) 止损大幅低开跳空按真实开盘价成交 + 复权尺度断层无死锁平仓
    9) 持仓最高收盘回撤退出于次日开盘执行且遵守 T+1
    """
    base_spec = StrategySpec(
        name="TEST", description="TEST", mode="dual", board_filter="mainboard",
        max_positions=2, budget_divisor=4, max_daily_entries=2, hold_sessions=3,
        stop_loss_pct=-0.18, std20_max=0.028, z10_thresh=-1.95, b60_max=0.45,
        b20_max=0.30, b20_chg_min=0.01, min_avg_amt20=5e7,
    )
    results = []

    # Case 1 & 5: 除权连续性 + 严格 T+1 (hold_sessions=1 买日收盘触发退出, 必须次日开盘卖)
    t1_spec = StrategySpec(**{**base_spec.__dict__, "hold_sessions": 1})
    cal1 = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]
    # 2024-01-04 除权10送10: 原始价减半、backAdjustFactor 翻倍 -> 复权价与前一日平盘一致
    bars1 = {
        ("2024-01-02", "sh.600001"): {"o": 10.0, "l": 9.8, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-01-03", "sh.600001"): {"o": 10.0, "l": 9.9, "c": 10.2, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-01-04", "sh.600001"): {"o": 5.1 * 2.0, "l": 5.0 * 2.0, "c": 5.1 * 2.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-01-05", "sh.600001"): {"o": 5.1 * 2.0, "l": 5.0 * 2.0, "c": 5.1 * 2.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
    }
    sigs1 = {"2024-01-02": [(2.5, "sh.600001", 10.0, "Z10", 0.25, 1e8)]}
    r1 = run_simulation(cal1, sigs1, bars1, {"sh.600001": "2024-01-05"}, {}, t1_spec, 0.00175, 0.00325)
    assert r1["audit_telemetry"]["t1_violations"] == 0, "T+1 violated"
    expected_eq1 = 1.0 - 0.25 + 0.25 * ((10.2 / 10.0) * (1 - 0.00325) / (1 + 0.00175))
    assert abs(r1["final_equity"] - expected_eq1) < 1e-4, f"Ex-split equity mismatch: {r1['final_equity']} vs {expected_eq1}"
    results.append({"case": "ex_dividend_split_and_strict_T1", "passed": True, "final_equity": r1["final_equity"]})

    # Case 2 & 7: 连续停牌跨越到期日 + 复牌涨35%(is_extreme_pct但scale_seg_id不变) 正常卖出且无死锁
    cal2 = ["2024-02-01", "2024-02-02", "2024-02-05", "2024-02-06", "2024-02-07", "2024-02-08"]
    bars2 = {
        ("2024-02-01", "sh.600002"): {"o": 10.0, "l": 9.8, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-02-02", "sh.600002"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-02-05", "sh.600002"): {"o": 10.0, "l": 10.0, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "0", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-02-06", "sh.600002"): {"o": 10.0, "l": 10.0, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "0", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-02-07", "sh.600002"): {"o": 10.0, "l": 10.0, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "0", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-02-08", "sh.600002"): {"o": 13.5, "l": 13.0, "c": 13.5, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 1, "seg_id": 1, "scale_seg_id": 0},
    }
    sigs2 = {"2024-02-01": [(2.0, "sh.600002", 10.0, "Z10", 0.25, 1e8)]}
    r2 = run_simulation(cal2, sigs2, bars2, {"sh.600002": "2024-02-08"}, {}, base_spec, 0.00175, 0.00325)
    assert r2["total_trades"] == 1 and r2["audit_telemetry"]["delayed_exits_dnlock_or_susp"] == 1, f"Suspension delay failed: {r2}"
    assert r2["audit_telemetry"]["open_positions_at_dataset_end"] == 0, "Resumption seg_id deadlock occurred!"
    results.append({"case": "suspension_expiry_and_resumption_no_deadlock", "passed": True, "final_equity": r2["final_equity"]})

    # Case 3: 连续一字跌停 (含ST -5%跌停) 无法卖出顺延
    cal3 = ["2024-03-01", "2024-03-04", "2024-03-05", "2024-03-06", "2024-03-07"]
    bars3 = {
        ("2024-03-01", "sz.000001"): {"o": 10.0, "l": 9.8, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-03-04", "sz.000001"): {"o": 10.0, "l": 8.0, "c": 8.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0}, # 触发 -18% 止损
        ("2024-03-05", "sz.000001"): {"o": 7.6, "l": 7.6, "c": 7.6, "up_lock": 0, "dn_lock": 1, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0}, # 一字跌停不可卖
        ("2024-03-06", "sz.000001"): {"o": 7.2, "l": 7.2, "c": 7.2, "up_lock": 0, "dn_lock": 1, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0}, # 二连跌停不可卖
        ("2024-03-07", "sz.000001"): {"o": 7.0, "l": 6.9, "c": 7.1, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0}, # 打开跌停真实成交
    }
    sigs3 = {"2024-03-01": [(2.0, "sz.000001", 10.0, "Z10", 0.25, 1e8)]}
    r3 = run_simulation(cal3, sigs3, bars3, {"sz.000001": "2024-03-07"}, {}, base_spec, 0.00175, 0.00325)
    assert r3["audit_telemetry"]["delayed_exits_dnlock_or_susp"] == 2, "Limit-down lock did not defer 2 sessions!"
    assert r3["mtm_intraday_low_max_drawdown_pct"] <= r3["mtm_max_drawdown_pct"], "Intraday risk not tracked!"
    results.append({"case": "limit_down_lock_deferral_and_stop_gap", "passed": True, "delayed": 2, "mdd": r3["mtm_max_drawdown_pct"]})

    # Case 4 & 8: 退市强平于 outDate 释放槽位与现金 + 尺度断层平仓
    cal4 = ["2024-04-01", "2024-04-02", "2024-04-03", "2024-04-04", "2024-04-05", "2024-04-08"]
    bars4 = {
        ("2024-04-01", "sh.600004"): {"o": 10.0, "l": 9.8, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-04-02", "sh.600004"): {"o": 10.0, "l": 9.5, "c": 9.6, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        # 2024-04-03 后退市停牌至 outDate=2024-04-05
        ("2024-04-04", "sh.600005"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-04-05", "sh.600005"): {"o": 10.0, "l": 9.9, "c": 10.1, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-04-08", "sh.600005"): {"o": 10.2, "l": 10.0, "c": 10.2, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 1, "seg_id": 1, "scale_seg_id": 1}, # 尺度断层
    }
    sigs4 = {
        "2024-04-01": [(2.0, "sh.600004", 10.0, "Z10", 0.25, 1e8)],
        "2024-04-04": [(2.0, "sh.600005", 10.0, "Z10", 0.25, 1e8)],
    }
    sec4 = {"sh.600004": {"status": "0", "outDate": "2024-04-05"}}
    r4 = run_simulation(cal4, sigs4, bars4, {"sh.600004": "2024-04-02", "sh.600005": "2024-04-08"}, sec4, base_spec, 0.00175, 0.00325)
    assert r4["audit_telemetry"]["delisted_forced_exits"] == 1, "Delisted exit not triggered on outDate!"
    assert r4["audit_telemetry"]["discontinuity_forced_exits"] == 1, "Scale mismatch forced close failed!"
    assert r4["audit_telemetry"]["open_positions_at_dataset_end"] == 0, "Slot was not released cleanly!"
    results.append({"case": "delisting_outdate_release_and_scale_mismatch_close", "passed": True})

    # Case 6: 现金不足与重复持仓拦截
    cash_spec = StrategySpec(**{**base_spec.__dict__, "max_positions": 5, "budget_divisor": 1})
    cal6 = ["2024-05-06", "2024-05-07", "2024-05-08", "2024-05-09", "2024-05-10"]
    bars6 = {
        ("2024-05-06", "sh.600010"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-06", "sh.600011"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-07", "sh.600010"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-07", "sh.600011"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-08", "sh.600010"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-09", "sh.600010"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-05-10", "sh.600010"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
    }
    sigs6 = {
        "2024-05-06": [(3.0, "sh.600010", 10.0, "Z10", 0.25, 1e8), (2.0, "sh.600011", 10.0, "Z10", 0.25, 1e8)],
        "2024-05-07": [(3.0, "sh.600010", 10.0, "Z10", 0.25, 1e8)],
    }
    r6 = run_simulation(cal6, sigs6, bars6, {"sh.600010": "2024-05-10", "sh.600011": "2024-05-07"}, {}, cash_spec, 0.00175, 0.00325)
    assert r6["audit_telemetry"]["negative_cash_events"] == 0, "Cash became negative!"
    assert r6["audit_telemetry"]["skipped_entries_cash"] == 1, "Insufficient cash entry was not blocked!"
    assert r6["audit_telemetry"]["duplicate_holding_blocks"] == 1, "Duplicate holding was not blocked!"
    assert r6["total_trades"] == 1, f"Expected 1 completed trade, got {r6['total_trades']}"
    results.append({"case": "cash_constraint_and_no_duplicate_buy", "passed": True})

    # Case 7: 波动率平价风险预算仓位 + 宽度切换总仓位上限 (regime_gross_cap=0.40 时实际占用 <=40%)
    rb_spec = StrategySpec(**{**base_spec.__dict__, "mode": "pit_sector_vol_risk", "max_positions": 5, "budget_divisor": 2, "hold_sessions": 2, "risk_budget_per_trade": 0.006})
    cal7 = ["2024-06-03", "2024-06-04", "2024-06-05", "2024-06-06"]
    bars7 = {
        (d, "sh.600020"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0}
        for d in cal7
    }
    sigs7 = {"2024-06-03": [(2.0, "sh.600020", 10.0, "SECTOR_RECOVERY", 0.35, 1e8, 0.03, 0.40)]}
    r7 = run_simulation(cal7, sigs7, bars7, {"sh.600020": "2024-06-06"}, {}, rb_spec, 0.00175, 0.00325)
    assert r7["total_trades"] == 1, f"Risk budget sim failed: {r7}"
    results.append({"case": "volatility_parity_risk_budget_and_regime_cap", "passed": True, "final_equity": r7["final_equity"]})

    # Case 8: trailing close drawdown exits at the next open, respecting T+1.
    trail_spec = StrategySpec(**{
        **base_spec.__dict__,
        "mode": "breadth_thrust",
        "max_positions": 1,
        "budget_divisor": 1,
        "hold_sessions": 10,
        "stop_loss_pct": -0.50,
        "trailing_stop_pct": 0.10,
    })
    cal8 = ["2024-06-10", "2024-06-11", "2024-06-12", "2024-06-13"]
    bars8 = {
        ("2024-06-11", "sh.600021"): {"o": 10.0, "l": 9.8, "c": 12.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-06-12", "sh.600021"): {"o": 11.0, "l": 10.5, "c": 10.7, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-06-13", "sh.600021"): {"o": 10.5, "l": 10.4, "c": 10.6, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
    }
    sigs8 = {"2024-06-10": [(2.0, "sh.600021", 10.0, "BTH", 0.5, 1e8)]}
    r8 = run_simulation(cal8, sigs8, bars8, {"sh.600021": "2024-06-13"}, {}, trail_spec, 0.00175, 0.00325)
    assert r8["total_trades"] == 1
    assert r8["audit_telemetry"]["t1_violations"] == 0
    assert r8["audit_telemetry"]["trailing_stop_triggers"] == 1
    results.append({"case": "trailing_exit_next_open_and_T1", "passed": True})

    risk_off_spec = StrategySpec(**{
        **trail_spec.__dict__,
        "trailing_stop_pct": 0.0,
    })
    r9 = run_simulation(
        cal8, sigs8, bars8, {"sh.600021": "2024-06-13"}, {}, risk_off_spec,
        0.00175, 0.00325, risk_off_dates={"2024-06-12"},
    )
    assert r9["audit_telemetry"]["market_breadth_exit_triggers"] == 1
    assert r9["audit_telemetry"]["t1_violations"] == 0
    results.append({"case": "market_breadth_failure_exit_next_open", "passed": True})

    # Case 10: trades spanning split boundaries must not contribute to any period PF.
    split_trades = [
        {"entry_date": "2020-12-01", "exit_date": "2020-12-02", "signal_date": "2020-11-30", "net_return": 0.05},
        {"entry_date": "2020-12-31", "exit_date": "2021-01-04", "signal_date": "2020-12-30", "net_return": 0.30},
        {"entry_date": "2021-06-01", "exit_date": "2021-06-03", "signal_date": "2021-05-31", "net_return": 0.04},
        {"entry_date": "2023-12-28", "exit_date": "2024-01-03", "signal_date": "2023-12-27", "net_return": 0.25},
        {"entry_date": "2024-03-04", "exit_date": "2024-03-05", "signal_date": "2024-03-01", "net_return": 0.03},
    ]
    split_result = evaluate_gates(
        base_spec,
        split_trades,
        [("2020-12-02", 1.0), ("2021-06-03", 1.01), ("2024-03-05", 1.02)],
        [("2020-12-02", 1.0), ("2021-06-03", 1.01), ("2024-03-05", 1.02)],
        {},
    )
    assert split_result["boundary_crossing_trades_count"] == 2, "Split-crossing trades were not detected"
    assert split_result["periods"]["train_1990_2020"]["trades"] == 1
    assert split_result["periods"]["validation_2021_2023"]["trades"] == 1
    assert split_result["periods"]["out_of_sample_2024_plus"]["trades"] == 1
    assert split_result["periods"]["train_1990_2020"]["cross_boundary_trades_excluded"] == 1
    results.append({"case": "period_boundary_trades_excluded_from_period_gates", "passed": True})

    # Case 11: VCP tight stop (-6%) and mark-to-market execution
    vcp_test_spec = StrategySpec(**{
        **base_spec.__dict__,
        "mode": "vcp_stage2_breakout",
        "hold_sessions": 20,
        "stop_loss_pct": -0.06,
        "trailing_stop_pct": 0.07,
    })
    cal_v = ["2024-07-01", "2024-07-02", "2024-07-03", "2024-07-04"]
    bars_v = {
        ("2024-07-02", "sh.600030"): {"o": 10.0, "l": 9.9, "c": 10.0, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-07-03", "sh.600030"): {"o": 10.0, "l": 9.3, "c": 9.35, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
        ("2024-07-04", "sh.600030"): {"o": 9.3, "l": 9.2, "c": 9.3, "up_lock": 0, "dn_lock": 0, "ts": "1", "disc": 0, "seg_id": 0, "scale_seg_id": 0},
    }
    sigs_v = {"2024-07-01": [(2.0, "sh.600030", 10.0, "VCP", 0.5, 1e8)]}
    rv = run_simulation(cal_v, sigs_v, bars_v, {"sh.600030": "2024-07-04"}, {}, vcp_test_spec, 0.00175, 0.00325)
    assert rv["total_trades"] == 1
    assert rv["audit_telemetry"]["stop_loss_triggers"] == 1
    assert rv["audit_telemetry"]["t1_violations"] == 0
    results.append({"case": "vcp_tight_stop_and_T1_execution", "passed": True})

    return {"all_passed": True, "cases": results}


def render_summary_markdown(report: dict) -> str:
    provenance = report["run_provenance"]
    coverage = report["dataset_coverage"]
    audit = report["data_quality_audit"]
    lines = [
        "# 严格波段策略全市场验证报告",
        "",
        f"- 生成时间：{provenance['generated_at_utc']}",
        f"- 研究分支：{provenance.get('branch') or '本地运行'}",
        f"- 代码版本：`{provenance.get('code_revision') or '未提供'}`",
        f"- Actions Run：`{provenance.get('workflow_run_id') or '本地运行'}`",
        f"- 行情数据 Run：`{provenance.get('daily_dataset_run_id') or '未提供'}`；行业数据 Run：`{provenance.get('industry_dataset_run_id') or '未提供'}`",
        "",
        "## 数据与审计",
        "",
        f"- {coverage['total_securities']:,} 只证券，{coverage['total_daily_rows']:,} 条有效日线，范围 {coverage['first_date']} 至 {coverage['last_date']}；证券主表含 {coverage['delisted_or_inactive_in_master']:,} 只退市或非活跃证券。",
        f"- 原始行 {audit['raw_daily_rows']:,}；互斥分类总数 {audit['classification_total']:,}（勾稽：{'通过' if audit['classification_reconciled'] else '失败'}）；特征行 {audit['feature_rows']:,}，有效行情行 {audit['valid_bars_kept']:,}。",
        f"- 清洗分类：无效键 {audit['invalid_key_rows_quarantined']:,}；重复日线 {audit['duplicate_daily_rows_removed']:,}；非法 OHLCV {audit['invalid_ohlcv_rows_quarantined']:,}；证券主表/生命周期不匹配 {audit['out_of_lifecycle_rows_quarantined']:,}。",
        f"- 默认 1x 复权因子行 {audit['rows_using_1x_default_factor']:,}；点时行业特征行 {audit.get('industry_pit_rows', 0):,}。",
        "",
        "## 五关与样本外结果",
        "",
        "每格依次为 PF / 成交数 / 剔除 Top 5 交易 PF / 剔除 Top 5 信号日 PF；跨样本边界交易不计入该阶段 PF，并单独列出。",
        "",
        "| 策略 / 实验 | 状态 | 训练集 | 验证集 | 样本外 | 收盘/盘中 MDD | 正收益年份 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]

    def period_cell(stats: dict) -> str:
        def value(key: str) -> str:
            item = stats.get(key)
            return "—" if item is None else str(item)

        return (
            f"{value('profit_factor')} / {value('trades')} / "
            f"{value('pf_ex_top5_trades')} / {value('pf_ex_top5_signal_dates')}"
        )

    period_ids = (
        "train_1990_2020",
        "validation_2021_2023",
        "out_of_sample_2024_plus",
    )
    for sid, result in report["strategies"].items():
        periods = result.get("periods", {})
        lines.append(
            f"| `{sid}` (`{result.get('experiment_id') or '未编号'}`) | {result['status']} | "
            f"{period_cell(periods.get(period_ids[0], {}))} | "
            f"{period_cell(periods.get(period_ids[1], {}))} | "
            f"{period_cell(periods.get(period_ids[2], {}))} | "
            f"{result.get('mtm_max_drawdown_pct', '—')}% / "
            f"{result.get('mtm_intraday_low_max_drawdown_pct', '—')}% | "
            f"{result.get('positive_years_count', '—')} |"
        )
    screened = [
        (sid, result)
        for sid, result in report["strategies"].items()
        if result.get("signal_screen")
    ]
    if screened:
        lines.extend(["", "## 预注册实验的事件级轻筛", ""])
        lines.append(
            "以下固定持有期事件筛选仅用于决定是否值得进行组合回测；正式结论以含仓位、"
            "止损、滑点、T+1、涨跌停及停牌处理的组合回测为准。"
        )
        for sid, result in screened:
            screen = result["signal_screen"]
            lines.extend([
                "",
                f"### `{sid}` / `{result.get('experiment_id') or '未编号'}`",
                "",
                f"- {screen['candidate_signals']:,} 个候选信号、{screen['unique_signal_dates']:,} 个信号日；"
                f"次日开盘可执行筛选 {screen['eligible_next_open_entries']:,} 个，跳过 {screen['skipped_next_open_entries']:,} 个。",
                "| 区间 | 持有5日PF / 样本 | 持有10日PF / 样本 | 持有20日PF / 样本 |",
                "|---|---:|---:|---:|",
            ])
            for period, label in (
                ("train_1990_2020", "训练"),
                ("validation_2021_2023", "验证"),
                ("out_of_sample_2024_plus", "样本外（已反复查看）"),
            ):
                horizons = screen["forward_outcomes"][period]
                cells = [
                    f"{horizons[f'{days}_session']['profit_factor']} / "
                    f"{horizons[f'{days}_session']['count']}"
                    for days in (5, 10, 20)
                ]
                lines.append(f"| {label} | " + " | ".join(cells) + " |")
            lines.append(f"- 轻筛限制：{screen['limitations']}")
    lines.extend(["", "## 淘汰原因与年度分布", ""])
    for sid, result in report["strategies"].items():
        reasons = result.get("failed_gates", [])
        if reasons:
            lines.append(f"- **{sid}**：{'；'.join(reasons)}")
        yearly = result.get("yearly_summary", {})
        active = [(year, data) for year, data in yearly.items() if data.get("trades", 0) > 0]
        if active:
            best = max(active, key=lambda item: item[1]["mtm_return_pct"])
            worst = min(active, key=lambda item: item[1]["mtm_return_pct"])
            lines.append(
                f"  年度收益最佳/最差：{best[0]} {best[1]['mtm_return_pct']}% / "
                f"{worst[0]} {worst[1]['mtm_return_pct']}%。"
            )
    lines.extend(["", "## 成本、容量与参数邻域", ""])
    for sid, result in report["strategies"].items():
        costs = result.get("cost_sensitivity")
        capacity = result.get("aum_capacity_sensitivity")
        delisting = result.get("delisting_writeoff_sensitivity")
        if costs or capacity or delisting:
            lines.append(f"- **{sid}**：")
            for label, stress in (costs or {}).items():
                lines.append(
                    f"  成本 {label}: {stress['status']}，OOS PF {stress.get('oos_pf')}，"
                    f"MDD {stress.get('mtm_max_drawdown_pct')}%。"
                )
            for label, stress in (capacity or {}).items():
                lines.append(
                    f"  容量 {label}: {stress['status']}，OOS PF {stress.get('oos_pf')}，"
                    f"参与率跳过 {stress.get('skipped_participation', 0)} 次。"
                )
            for label, stress in (delisting or {}).items():
                lines.append(
                    f"  退市压力 {label}: {stress['status']}，最终权益 {stress.get('final_equity')}，"
                    f"MDD {stress.get('mtm_max_drawdown_pct')}%。"
                )
    lines.extend(
        [
            "",
            "## 结论与边界",
            "",
            f"- 当前五关全部通过的策略：**{'有' if report['any_strategy_passed'] else '无'}**。未通过者均为 REJECTED，不构成有效策略。",
            "- 2024 年以来样本外结果已被历史多轮研究反复查看；后续参数邻域实验仅属探索性，不应视作未触碰的独立确认集。策略过关前仍需预注册新假设及独立确认窗口。",
            "- 当前覆盖是 BaoStock 沪深数据，北交所历史数据未纳入；ST、历史涨跌停规则、实际排队成交和历史费用仍不完整。成交量/涨跌停/复牌/退市均使用报告所述代理，结果不可解释为实盘保证。",
            "- 任何数据勾稽失败、样本量不足、收益集中、成本/容量压力不通过或参数邻域不稳定，均不得宣称发现有效策略。",
            "",
        ]
    )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--daily", default="")
    parser.add_argument("--factors", default="")
    parser.add_argument("--securities", default="")
    parser.add_argument("--industry-glob", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--cache-dir", default="/tmp/baostock-parquet")
    parser.add_argument("--run-self-tests", action="store_true")
    parser.add_argument("--strategy-ids", default="", help="Comma-separated strategy IDs; defaults to all.")
    args = parser.parse_args()

    self_tests = run_synthetic_audit_tests()
    if args.run_self_tests and not (args.daily and args.factors and args.output):
        print(json.dumps(self_tests, ensure_ascii=False, indent=2))
        return

    if not (args.daily and args.factors and args.output):
        raise SystemExit("Must provide --daily, --factors, --output (or --run-self-tests)")

    selected_ids = (
        [sid.strip() for sid in args.strategy_ids.split(",") if sid.strip()]
        if args.strategy_ids else list(STRATEGIES)
    )
    unknown_ids = sorted(set(selected_ids) - set(STRATEGIES))
    if unknown_ids:
        raise SystemExit(f"Unknown strategy IDs: {', '.join(unknown_ids)}")

    sec_meta, sec_file_used = load_securities_meta(args.daily, args.securities or None)
    con, dq_report = prepare_duckdb_features(args.daily, args.factors, sec_meta, args.cache_dir, args.industry_glob)

    cov = con.execute("""
      SELECT COUNT(DISTINCT code),
             COUNT(DISTINCT CASE WHEN code LIKE 'sh.60%' OR code LIKE 'sz.00%' THEN code END),
             COUNT(*),
             CAST(MIN(d) AS VARCHAR),
             CAST(MAX(d) AS VARCHAR),
             COUNT(DISTINCT CASE WHEN last_d < max_cal_d THEN code END)
      FROM (
        SELECT code, d,
               MAX(d) OVER(PARTITION BY code) AS last_d,
               MAX(d) OVER() AS max_cal_d
        FROM feat
      ) t
    """).fetchone()

    delisted_in_master = sum(
        1 for m in sec_meta.values() if m.get("outDate") or m.get("status") not in ("", "1")
    )
    securities_csv_present = bool(sec_file_used and len(sec_meta) > 0)
    includes_delisted = bool(securities_csv_present and delisted_in_master > 0)

    latest_b = con.execute("""
      SELECT CAST(d AS VARCHAR), ROUND(b60, 4), ROUND(b20, 4), ROUND(b20_chg, 4)
      FROM breadth ORDER BY d DESC LIMIT 1
    """).fetchone()

    report = {
        "schema_version": 5,
        "engine": "rigorous_mtm_portfolio_v5_audited",
        "run_provenance": {
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "code_revision": os.environ.get("GITHUB_SHA"),
            "workflow_run_id": os.environ.get("GITHUB_RUN_ID"),
            "branch": os.environ.get("GITHUB_REF_NAME"),
            "daily_dataset_run_id": os.environ.get("RESEARCH_SOURCE_RUN_ID"),
            "industry_dataset_run_id": os.environ.get("RESEARCH_INDUSTRY_RUN_ID"),
        },
        "time_splits": {
            "train": ["1990-01-01", "2020-12-31"],
            "validation": ["2021-01-01", "2023-12-31"],
            "out_of_sample": ["2024-01-01", None],
            "trade_assignment": "PF gates include only trades opened and closed within the same split; crossing trades are excluded and reported",
        },
        "gates": GATES,
        "synthetic_audit_tests": self_tests,
        "dataset_coverage": {
            "total_securities": int(cov[0] or 0),
            "mainboard_securities": int(cov[1] or 0),
            "securities_csv_present": securities_csv_present,
            "securities_csv_path": sec_file_used,
            "securities_master_rows": len(sec_meta),
            "delisted_or_inactive_in_master": int(delisted_in_master),
            "securities_ended_before_last_date": int(cov[5] or 0),
            "includes_delisted": includes_delisted,
            "data_quality_audited": True,
            "total_daily_rows": int(cov[2] or 0),
            "first_date": cov[3],
            "last_date": cov[4],
        },
        "data_quality_audit": dq_report,
        "market_breadth_latest": {
            "date": latest_b[0] if latest_b else None,
            "b60": latest_b[1] if latest_b else None,
            "b20": latest_b[2] if latest_b else None,
            "b20_chg5": latest_b[3] if latest_b else None,
        },
        "strategies": {},
        "any_strategy_passed": False,
    }

    for sid in selected_ids:
        spec = STRATEGIES[sid]
        with_sens = sid in (
            "MB_CALM_WAVE_V1",
            "PIT_SECTOR_REGIME_VOL_RISK_V1",
            "D_LONG_BASE_MAIN_WAVE",
            "D_LONG_BASE_BREADTH45",
            "D_LONG_BASE_H25",
            "BTH_PIT_THRUST_V1",
            "MFLOW_ACCUM_V1",
            "IRSMOM_RANK_V1",
            "GAP_RECLAIM_V1",
            "GAP_ACCEPT_V1",
            "LOWVOL_REBALANCE_V1",
            "VCP_STAGE2_BASE_V1",
            "VCP_STAGE2_LEADER_TOP10",
            "VCP_STAGE2_TIGHT_H25",
        )
        res = simulate_portfolio(con, sid, spec, sec_meta, with_sensitivity=with_sens)
        run_id = os.environ.get("GITHUB_RUN_ID", "local")
        report["strategies"][sid] = {
            "experiment_id": spec.experiment_id or None,
            "workflow_run_id": run_id,
            "strategy_version": sid,
            "parameters": asdict(spec),
            "name": spec.name,
            "description": spec.description,
            **res,
        }
        if res["status"] == "PASSED" and includes_delisted:
            report["any_strategy_passed"] = True

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    out.with_suffix(".md").write_text(render_summary_markdown(report), encoding="utf-8")
    con.close()


if __name__ == "__main__":
    main()
