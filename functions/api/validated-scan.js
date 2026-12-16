/**
 * 放入 stock-wave-assistant/functions/api/validated-scan.js
 * 新增独立 Cloudflare Pages 接口（/api/validated-scan），不修改或破坏原有 /api/scan。
 * 强制准入原则：
 * 1. 只读取经 GitHub Actions 全市场 BaoStock（含在市+退市）无幸存者偏差回测发布的
 *    /data/research/rigorous-wave-validation.json；
 * 2. 必须同时满足 securities_csv_present === true、includes_delisted === true、
 *    data_quality_audited === true 与策略 status === "PASSED"；
 * 3. 未通过全市场五关终审前，严格返回 liveEnabled: false 并保持空仓纪律，绝不放行未验证候选。
 */
const json = (data, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json;charset=utf-8",
      "cache-control": "no-store",
    },
  });

export async function onRequestGet({ request, env }) {
  const u = new URL(request.url);
  if (!u.pathname.endsWith("/api/validated-scan")) {
    return json({ ok: false, error: "Not found" }, 404);
  }

  let report = null;
  try {
    const targetUrl = u.origin + "/data/research/rigorous-wave-validation.json";
    const reportRes = env?.ASSETS?.fetch
      ? await env.ASSETS.fetch(new Request(targetUrl, { headers: { "cache-control": "no-cache" } }))
      : await fetch(targetUrl, { headers: { "cache-control": "no-cache" } });

    const ctype = reportRes.headers.get("content-type") || "";
    if (reportRes.ok && ctype.includes("application/json")) {
      report = await reportRes.json();
    }
  } catch {
    report = null;
  }

  if (!report || typeof report !== "object") {
    return json({
      ok: true,
      liveEnabled: false,
      reason: "尚未发布全市场 BaoStock（含退市股）严格五关终审报告，禁止输出实盘候选。",
      datasetCoverage: null,
      passedStrategies: [],
      candidates: [],
      executionRules: null,
    });
  }

  const provenance = report.run_provenance || {};
  const strategyAudit = Object.entries(report.strategies || {}).map(([id, item]) => {
    const periods = item?.periods || {};
    const train = periods.train_1990_2020 || {};
    const validation = periods.validation_2021_2023 || {};
    const oos = periods.out_of_sample_2024_plus || {};
    return {
      id,
      name: item?.name || id,
      status: item?.status || "UNVERIFIED",
      totalTrades: item?.total_trades ?? null,
      trainPF: train.profit_factor ?? null,
      validationPF: validation.profit_factor ?? null,
      oosPF: oos.profit_factor ?? null,
      oosExTop5PF: oos.pf_ex_top5_trades ?? null,
      oosExTop5DatePF: oos.pf_ex_top5_signal_dates ?? null,
      mtmMaxDrawdownPct: item?.mtm_max_drawdown_pct ?? null,
      positiveYearRatio: item?.positive_year_ratio ?? null,
      failedGates: Array.isArray(item?.failed_gates) ? item.failed_gates : [],
    };
  });
  const coverage = report.dataset_coverage || null;
  if (
    !coverage ||
    coverage.securities_csv_present !== true ||
    coverage.includes_delisted !== true ||
    coverage.data_quality_audited !== true ||
    Number(coverage.total_securities || 0) < 4000
  ) {
    return json({
      ok: true,
      liveEnabled: false,
      reason: "现有报告未确认包含全市场证券主表、退市证券与数据质量隔离审计，继续禁止实盘。",
      reportProvenance: provenance,
      reportGeneratedAt: provenance.generated_at_utc || null,
      datasetCoverage: coverage,
      strategyAudit,
      passedStrategies: [],
      candidates: [],
      executionRules: null,
    });
  }

  if (provenance.branch !== "research/vcp-stage2-mainwave-v1" || !provenance.workflow_run_id || !provenance.code_revision) {
    return json({
      ok: true,
      liveEnabled: false,
      reason: "严格终审报告来源分支或运行溯源不匹配当前主升浪研究分支；该报告只能作为历史参考，不能作为当前模型验收。",
      reportProvenance: provenance,
      reportGeneratedAt: provenance.generated_at_utc || null,
      datasetCoverage: coverage,
      strategyAudit,
      passedStrategies: [],
      candidates: [],
      executionRules: null,
    });
  }

  const passedEntries = Object.entries(report.strategies || {})
    .filter(([, item]) => item && item.status === "PASSED");

  if (passedEntries.length === 0) {
    return json({
      ok: true,
      liveEnabled: false,
      reason: "全市场五关终审中尚无策略全部通过，继续保持空仓研究纪律。",
      reportProvenance: provenance,
      reportGeneratedAt: provenance.generated_at_utc || null,
      datasetCoverage: coverage,
      dataQualityAudit: report.data_quality_audit || null,
      marketBreadth: report.market_breadth_latest || null,
      strategyAudit,
      passedStrategies: [],
      candidates: [],
      executionRules: null,
    });
  }

  const passedStrategies = passedEntries.map(([id, item]) => ({
    id,
    name: item.name,
    totalTrades: item.total_trades,
    mtmMaxDrawdownPct: item.mtm_max_drawdown_pct,
    mtmIntradayLowMaxDrawdownPct: item.mtm_intraday_low_max_drawdown_pct ?? null,
    positiveYearRatio: item.positive_year_ratio,
    trainPF: item.periods?.train_1990_2020?.profit_factor ?? null,
    valPF: item.periods?.validation_2021_2023?.profit_factor ?? null,
    oosPF: item.periods?.out_of_sample_2024_plus?.profit_factor ?? null,
    oosExTop5PF: item.periods?.out_of_sample_2024_plus?.pf_ex_top5_trades ?? null,
    oosExTop5DatePF: item.periods?.out_of_sample_2024_plus?.pf_ex_top5_signal_dates ?? null,
  }));

  const primaryEntry =
    passedEntries.find(([id]) => id === "PIT_SECTOR_REGIME_VOL_RISK_V1") ||
    passedEntries.find(([id]) => id === "MB_CALM_WAVE_V1") ||
    passedEntries[0];
  const primaryId = primaryEntry[0];
  const primary = primaryEntry[1];

  return json({
    ok: true,
    liveEnabled: true,
    primaryStrategyId: primaryId,
    primaryStrategyName: primary.name || primaryId,
    reportProvenance: provenance,
    reportGeneratedAt: provenance.generated_at_utc || null,
    datasetCoverage: coverage,
    strategyAudit,
    dataQualityAudit: report.data_quality_audit || null,
    marketBreadth: report.market_breadth_latest || null,
    passedStrategies,
    latestSignalDate: primary.latest_date || null,
    candidates: primary.latest_candidates || [],
    executionRules: {
      strategyId: primaryId,
      description: primary.description || "",
      entryTiming: "信号日次一交易日(T+1)开盘买入，一字涨停/高开超限放弃，严格T+1制度",
      assumedFrictionPct: 0.5,
      autoOrderPlacement: false,
    },
  });
}
