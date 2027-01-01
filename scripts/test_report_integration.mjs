import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const reportSource = await readFile(new URL("../functions/api/report.js", import.meta.url), "utf8");
const { onRequestPost } = await import(`data:text/javascript;base64,${Buffer.from(reportSource).toString("base64")}`);

const sample = {
  date: "2026-03-02",
  news: {
    items: [{ title: "样例股份发布新能源产品进展", source: "测试新闻源", publishedAt: "2026-03-02T01:00:00Z" }],
    availableSources: 1,
    totalSources: 1,
    sources: [{ source: "测试新闻源", ok: true }],
  },
  policy: {
    source: "政府政策库",
    items: [{ title: "新能源产业政策", date: "2026-03-01", source: "政府政策库", tags: ["新能源"] }],
  },
  announcements: [{
    code: "600001",
    name: "样例股份",
    title: "样例股份风险提示公告",
    sentiment: "negative",
    eventCategory: "监管诉讼",
    publishedAt: "2026-03-02T01:00:00.000Z",
    source: "公告接口",
    url: "https://example.test/announcement/1",
  }],
  limitup: {
    date: "2026-03-02",
    totalLimit: 12,
    totalDown: 2,
    totalBroken: 3,
    maxBoards: 2,
    ladder: [{ code: "600001", name: "样例股份", boards: 2, industry: "新能源" }],
    items: [{ code: "600001", name: "样例股份" }],
  },
  themes: [{
    name: "新能源",
    limitUpCount: 1,
    limitUpStocks: [{ code: "600001", name: "样例股份" }],
  }],
  themeMeta: { totalBoards: 172, processed: 172, failedBoards: 0, incompleteBoards: 0, done: true },
  lhb: { date: "2026-03-02", items: [{ code: "600001", name: "样例股份", net: 100000 }] },
  flow: {
    source: "行情平台估算",
    updatedAt: "2026-03-02T01:00:00Z",
    stocks: [{ code: "600001", name: "样例股份", net5: 50000, netToday: 10000 }],
  },
  survey: { items: [] },
  scan: {
    date: "2026-03-02",
    scanned: 1,
    qualified: 1,
    items: [{
      code: "600001",
      name: "样例股份",
      stage: "即将突破观察",
      score: 55,
      boxDays: 180,
      boxWidth: 24,
      boxHigh: 10,
      boxLow: 8,
      volumeRatio: 0.8,
      contraction: 0.85,
      date: "2026-03-02",
      reason: "接近箱顶",
    }],
  },
  statuses: { news: "ok", policy: "ok", themes: "ok", lhb: "ok", flow: "ok", scan: "ok" },
};

async function analyze(input, env = {}) {
  const request = new Request("https://local.test/api/report", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(input),
  });
  const response = await onRequestPost({ request, env });
  const body = await response.json();
  assert.equal(response.status, 200, JSON.stringify(body));
  return body;
}

function memoryD1(initialRows = []) {
  const rows = [...initialRows];
  return {
    rows,
    prepare(sql) {
      return {
        sql,
        values: [],
        bind(...values) { this.values = values; return this; },
        async first() {
          const code = this.values[0];
          return rows.filter(row => row.code === code)
            .sort((a, b) => a.as_of.localeCompare(b.as_of) || a.id - b.id)
            .map(row => ({ asOf: row.as_of, stage: row.stage })).at(-1) || null;
        },
      };
    },
    async batch(statements) {
      return statements.map(statement => {
        const [code, as_of, stage, overall_status, transition_json, recorded_at, minimumDate] = statement.values;
        const latestDate = rows.filter(row => row.code === code).map(row => row.as_of).sort().at(-1) || "";
        const duplicate = rows.some(row => row.code === code && row.as_of === as_of && row.stage === stage);
        if (as_of < latestDate || as_of < minimumDate || duplicate) return { meta: { changes: 0 } };
        rows.push({ id: rows.length + 1, code, as_of, stage, overall_status, transition_json, recorded_at });
        return { meta: { changes: 1 } };
      });
    },
  };
}

const result = await analyze(sample);
const assessment = result.integratedAnalysis;
assert.ok(assessment, "report endpoint returns the computed integrated assessment");
assert.equal(assessment.candidates.length, 1);
const stock = assessment.candidates[0];
assert.equal(stock.code, "600001");
assert.deepEqual(Object.keys(stock.dimensions), ["fundamentals", "messages", "policy", "industry", "technical", "capital"]);
assert.equal(stock.dimensions.fundamentals.status, "NOT_COVERED");
assert.equal(stock.dimensions.messages.evidence.length, 2);
assert.equal(stock.dimensions.policy.evidence.length, 1);
assert.equal(stock.dimensions.industry.evidence[0].claim, "新能源");
assert.equal(stock.dimensions.technical.evidence[0].claim, "即将突破观察");
assert.equal(stock.dimensions.capital.evidence.length, 3);
assert.equal(stock.dimensions.capital.evidence[2].source, "成交量/换手代理（非机构资金）");
assert.equal(stock.lifecycle.currentStage, "RISK_WARNING");
assert.equal(stock.lifecycle.startupConfirmation, "BLOCKED");
assert.equal(stock.lifecycle.exitJudgment, "RISK_REVIEW");
assert.equal(result.lifecyclePersistence.status, "NOT_CONFIGURED");
assert.match(result.report, /六维同股联动判断/);
assert.match(result.report, /证据不足，不确认主升浪/);

const originalFetch = globalThis.fetch;
globalThis.fetch = async () => new Response(JSON.stringify({
  choices: [{ message: { content: "模型解释文本" } }],
}), { status: 200, headers: { "content-type": "application/json" } });
try {
  const aiResult = await analyze(sample, { AI_API_KEY: "test-key", AI_MODEL: "test-model" });
  assert.equal(aiResult.mode, "ai");
  assert.ok(aiResult.integratedAnalysis?.candidates.length, "AI response preserves the rule engine result for persistence");
} finally {
  globalThis.fetch = originalFetch;
}

const announcementOnly = structuredClone(sample);
announcementOnly.news.items = [];
announcementOnly.scan.items = [];
announcementOnly.limitup.ladder = [];
announcementOnly.themes = [];
announcementOnly.lhb.items = [];
announcementOnly.flow.stocks = [];
announcementOnly.survey.items = [];
const announcementResult = await analyze(announcementOnly);
assert.deepEqual(announcementResult.integratedAnalysis.candidates[0].origins, ["公告/互动"]);
assert.equal(announcementResult.integratedAnalysis.candidates[0].dimensions.messages.evidence.length, 1);

const watch = structuredClone(sample);
watch.announcements = [];
watch.scan.items[0].stage = "即将突破观察";
const watchResult = await analyze(watch);
assert.equal(watchResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "PRELAUNCH_WATCH");
assert.equal(watchResult.integratedAnalysis.candidates[0].lifecycle.observationOnly, true);

const issuerEvidence = structuredClone(watch);
issuerEvidence.announcements = [{
  code: "600001",
  name: "样例股份",
  title: "公司动力电池产品新增客户订单",
  answer: "公司回复称动力电池产品已经向客户交付。",
  sentiment: "positive",
  publishedAt: "2026-03-01T10:00:00+08:00",
  source: "巨潮互动易",
  sourceId: "cninfo_irm",
  url: "https://irm.cninfo.com.cn/ircs/question/questionDetail?questionId=1",
}];
const issuerEvidenceResult = await analyze(issuerEvidence);
const issuerIndustry = issuerEvidenceResult.integratedAnalysis.candidates[0].dimensions.industry;
assert.ok(issuerIndustry.evidence.some(item =>
  item.relation === "issuer_business_disclosure_lead" && item.claimTypes.includes("订单/合同")
));
assert.equal(issuerIndustry.status, "PARTIAL");
assert.equal(issuerEvidenceResult.integratedAnalysis.candidates[0].lifecycle.startupConfirmation, "BLOCKED");

const withFinancial = structuredClone(watch);
withFinancial.financials = [{
  code: "600001",
  asOf: "2026-03-02",
  status: "AVAILABLE",
  source: "测试点时财务源",
  metrics: { revenue: 1_000_000, parentNetProfit: 80_000 },
  tables: { income: { status: "AVAILABLE", noticeDate: "2026-02-28" } },
}];
const financialResult = await analyze(withFinancial);
assert.equal(financialResult.integratedAnalysis.candidates[0].dimensions.fundamentals.status, "AVAILABLE");
assert.equal(financialResult.integratedAnalysis.candidates[0].lifecycle.startupConfirmation, "BLOCKED");

const restatedFinancial = structuredClone(withFinancial);
restatedFinancial.financials[0].status = "PIT_UNVERIFIED";
const restatedResult = await analyze(restatedFinancial);
assert.equal(restatedResult.integratedAnalysis.candidates[0].dimensions.fundamentals.status, "PIT_UNVERIFIED");
assert.equal(restatedResult.integratedAnalysis.candidates[0].lifecycle.startupConfirmation, "BLOCKED");

const futureFinancial = structuredClone(withFinancial);
futureFinancial.financials[0].asOf = "2026-03-03";
const futureFinancialResult = await analyze(futureFinancial);
assert.equal(futureFinancialResult.integratedAnalysis.candidates[0].dimensions.fundamentals.status, "CONFLICT");
assert.equal(futureFinancialResult.integratedAnalysis.candidates[0].overallStatus, "CONFLICT");

const undatedRisk = structuredClone(watch);
undatedRisk.announcements = [{
  code: "600001",
  name: "样例股份",
  title: "风险提示公告",
  sentiment: "negative",
  source: "测试公告源",
}];
const undatedRiskResult = await analyze(undatedRisk);
assert.equal(undatedRiskResult.integratedAnalysis.candidates[0].dimensions.messages.evidence[0].excludedFromAsOf, true);
assert.equal(undatedRiskResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "PRELAUNCH_WATCH");

const conflicted = structuredClone(watch);
conflicted.scan.date = "2026-03-03";
const conflictResult = await analyze(conflicted);
assert.equal(conflictResult.integratedAnalysis.marketDateConflicts.length, 1);
assert.equal(conflictResult.integratedAnalysis.candidates[0].dimensions.technical.status, "CONFLICT");
assert.equal(conflictResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "STATE_UNCERTAIN");

const stale = structuredClone(watch);
stale.lhb.date = "2026-03-01";
stale.lhb.items[0].net = -100000;
const staleResult = await analyze(stale);
assert.equal(staleResult.integratedAnalysis.marketDateConflicts.length, 0);
assert.equal(staleResult.integratedAnalysis.marketDateDifferences[0].relation, "STALE");
assert.equal(staleResult.integratedAnalysis.candidates[0].dimensions.capital.status, "STALE");
assert.equal(staleResult.integratedAnalysis.candidates[0].dimensions.capital.conflicts.length, 0);
assert.equal(staleResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "PRELAUNCH_WATCH");

const staleTechnicalItem = structuredClone(watch);
staleTechnicalItem.scan.items[0].date = "2026-03-01";
const staleTechnicalResult = await analyze(staleTechnicalItem);
assert.equal(staleTechnicalResult.integratedAnalysis.marketDateConflicts.length, 0);
assert.equal(staleTechnicalResult.integratedAnalysis.candidates[0].dimensions.technical.status, "STALE");
assert.equal(staleTechnicalResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "STATE_UNCERTAIN");

const tracked = structuredClone(watch);
tracked.scan.items = [];
tracked.scan.trackedItems = [{
  code: "600001",
  name: "样例股份",
  stage: "常规跟踪中",
  lifecycleSignal: "TRACKING_CONTEXT",
  date: "2026-03-02",
  boxLow: 8,
  supportBreak: false,
}];
const lifecycleDb = memoryD1([{
  id: 1,
  code: "600001",
  as_of: "2026-03-01",
  stage: "STARTUP_CANDIDATE",
  overall_status: "PARTIAL",
}]);
const trackingResult = await analyze(tracked, { RESEARCH_LIFECYCLE_DB: lifecycleDb });
assert.equal(trackingResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "TREND_TRACKING");
assert.deepEqual(trackingResult.integratedAnalysis.candidates[0].lifecycle.transition, {
  from: "STARTUP_CANDIDATE",
  to: "TREND_TRACKING",
  asOf: "2026-03-02",
});
assert.equal(trackingResult.lifecyclePersistence.status, "OK");
assert.equal(lifecycleDb.rows.at(-1).stage, "TREND_TRACKING");

tracked.scan.trackedItems[0].stage = "支撑位失守复核";
tracked.scan.trackedItems[0].lifecycleSignal = "EXIT_REVIEW";
tracked.scan.trackedItems[0].supportBreak = true;
const exitReviewResult = await analyze(tracked, { RESEARCH_LIFECYCLE_DB: lifecycleDb });
assert.equal(exitReviewResult.integratedAnalysis.candidates[0].lifecycle.currentStage, "EXIT_REVIEW");
assert.equal(exitReviewResult.integratedAnalysis.candidates[0].lifecycle.exitJudgment, "REVIEW_EXIT");
assert.equal(exitReviewResult.lifecyclePersistence.status, "OK");
assert.equal(lifecycleDb.rows.at(-1).stage, "EXIT_REVIEW");
assert.equal(lifecycleDb.rows.length, 3);
const olderLifecycleReport = structuredClone(tracked);
olderLifecycleReport.date = "2026-03-01";
olderLifecycleReport.limitup.date = "2026-03-01";
olderLifecycleReport.scan.date = "2026-03-01";
olderLifecycleReport.scan.trackedItems[0].date = "2026-03-01";
const olderLifecycleResult = await analyze(olderLifecycleReport, { RESEARCH_LIFECYCLE_DB: lifecycleDb });
assert.equal(olderLifecycleResult.integratedAnalysis.candidates[0].lifecycle.previousStage, null);
assert.equal(olderLifecycleResult.lifecyclePersistence.records, 0);
assert.equal(lifecycleDb.rows.at(-1).stage, "EXIT_REVIEW");

const capitalConflict = structuredClone(watch);
capitalConflict.lhb.items[0].net = -100000;
const capitalConflictResult = await analyze(capitalConflict);
assert.equal(capitalConflictResult.integratedAnalysis.candidates[0].dimensions.capital.status, "CONFLICT");
assert.equal(capitalConflictResult.integratedAnalysis.candidates[0].overallStatus, "CONFLICT");

const unavailableAnnouncements = structuredClone(watch);
unavailableAnnouncements.news.items = [];
unavailableAnnouncements.announcements = [];
unavailableAnnouncements.statuses.announcements = "failed";
const unavailableResult = await analyze(unavailableAnnouncements);
assert.equal(unavailableResult.integratedAnalysis.candidates[0].dimensions.messages.status, "FETCH_FAILED");

console.log("PASS report endpoint integrates six dimensions, source evidence, conflicts, and lifecycle gates");
