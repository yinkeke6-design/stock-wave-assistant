import assert from "node:assert/strict";

const { onRequestGet, selectLatestPitRow } = await import("../functions/api/financial.js");

const asOf = "2024-04-30";
const filtered = selectLatestPitRow([
  { REPORT_DATE: "2024-03-31", NOTICE_DATE: "2024-05-01", OPERATE_INCOME: 999 },
  { REPORT_DATE: "2024-03-31", NOTICE_DATE: "2024-04-30", OPERATE_INCOME: 888 },
  { REPORT_DATE: "2023-12-31", NOTICE_DATE: "2024-03-20", UPDATE_DATE: "2024-03-20", OPERATE_INCOME: 80 },
  { REPORT_DATE: "2024-03-31", NOTICE_DATE: "2024-04-25", UPDATE_DATE: "2025-01-20", OPERATE_INCOME: 100 },
  { NOTICE_DATE: "2024-04-20", OPERATE_INCOME: 777 },
  { REPORT_DATE: "2024-03-31", OPERATE_INCOME: 777 },
], asOf);
assert.equal(filtered.status, "PIT_UNVERIFIED");
assert.equal(filtered.row, null);
assert.equal(filtered.counts.futureNotice, 1);
assert.equal(filtered.counts.sameDayNotice, 1);
assert.equal(filtered.counts.missingNotice, 1);
assert.equal(filtered.counts.missingReport, 1);

const verified = selectLatestPitRow([
  { REPORT_DATE: "2024-03-31", NOTICE_DATE: "2024-04-25", UPDATE_DATE: "2024-04-25", OPERATE_INCOME: 100 },
  { REPORT_DATE: "2024-06-30", NOTICE_DATE: "2024-08-20", OPERATE_INCOME: 200 },
], asOf);
assert.equal(verified.status, "AVAILABLE");
assert.equal(verified.row.OPERATE_INCOME, 100);

const originalFetch = globalThis.fetch;
const requested = [];
globalThis.fetch = async (input) => {
  const url = new URL(input);
  requested.push(url);
  const reportName = url.searchParams.get("reportName");
  const row = {
    REPORT_DATE: "2024-03-31",
    NOTICE_DATE: "2024-04-25",
    UPDATE_DATE: "2024-04-25",
    OPERATE_INCOME: 1_000_000,
    PARENT_NETPROFIT: 80_000,
    TOTALOPERATEREVETZ: 12.5,
    ZCFZL: 42,
    ROEJQ: 7.1,
    NETCASH_OPERATE: 55_000,
    TOTAL_ASSETS: 2_000_000,
    TOTAL_LIABILITIES: 840_000,
  };
  assert.ok(reportName.startsWith("RPT_F10_FINANCE_"));
  return new Response(JSON.stringify({ result: { data: [row] } }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
};
try {
  const response = await onRequestGet({
    request: new Request("https://local.test/api/financial?code=002594&asOf=2024-04-30"),
  });
  const result = await response.json();
  assert.equal(response.status, 200);
  assert.equal(result.status, "AVAILABLE");
  assert.equal(result.metrics.revenue, 1_000_000);
  assert.equal(result.metrics.reportDate, "2024-03-31");
  assert.equal(requested.length, 4);
  assert.ok(requested.every((url) => decodeURIComponent(url.search).includes("002594.SZ")));
} finally {
  globalThis.fetch = originalFetch;
}

console.log("PASS financial endpoint applies disclosure-time and restatement PIT gates");
