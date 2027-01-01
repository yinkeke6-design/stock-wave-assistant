import assert from "node:assert/strict";

const { analyzeRows, onRequestGet } = await import("../functions/api/scan.js");

function history({ supportBroken = false, breakout = false } = {}) {
  const rows = [];
  const start = Date.UTC(2025, 0, 1);
  for (let index = 0; index < 320; index++) {
    const date = new Date(start + index * 86_400_000).toISOString().slice(0, 10);
    let close = 11.2;
    let high = 12;
    let low = 10;
    let volume = 100;
    if (index >= 300) {
      close = 11.4;
      high = 11.6;
      low = 11.2;
    }
    if (breakout && index === 319) {
      close = 12.3;
      high = 12.4;
      low = 12.1;
      volume = 200;
    }
    if (supportBroken && index === 319) {
      close = 9.7;
      high = 10;
      low = 9.6;
    }
    const previousClose = index ? Number(rows[index - 1][2]) : close;
    const change = previousClose ? (close / previousClose - 1) * 100 : 0;
    rows.push([
      date, close, close, high, low, volume, 1_000_000, 1, change, close - previousClose, 1.5,
    ].map(String));
  }
  return rows;
}

const observed = analyzeRows(history(), { f12: "600001", f14: "样例", f2: 11.4, f3: 0, f8: 1.5 }, { name: "测试板块" });
assert.equal(observed.boxDays, 250);
assert.equal(observed.baseWindow, "250_TRADING_SESSIONS");
assert.equal(observed.stage, "即将突破观察");
assert.equal(observed.lifecycleSignal, "PRELAUNCH_WATCH");
assert.equal(observed.turnoverPct, 1.5);
assert.equal(analyzeRows(history({ breakout: true }), { f12: "600001", f14: "样例", f2: 12.3, f3: 4, f8: 1.5 }, { name: "测试板块" }).lifecycleSignal, "STARTUP_CANDIDATE");
assert.equal(analyzeRows(history({ supportBroken: true }), { f12: "600001", f14: "样例", f2: 9.7, f3: -14, f8: 1.5 }, { name: "自选跟踪" }, true).lifecycleSignal, "EXIT_REVIEW");
assert.equal(analyzeRows(history({ supportBroken: true }), { f12: "600001", f14: "样例", f2: 9.7, f3: -14, f8: 1.5 }, { name: "测试板块" }), null);
assert.equal(analyzeRows(history().slice(-130), { f12: "600001", f14: "样例", f2: 11.4, f3: 0 }, { name: "测试板块" }), null);
assert.equal(analyzeRows(history().slice(-130), { f12: "600001", f14: "样例", f2: 11.4, f3: 0 }, { name: "自选跟踪" }, true).lifecycleSignal, "UNKNOWN");

const originalFetch = globalThis.fetch;
globalThis.fetch = async (input) => {
  const url = String(input);
  if (url.includes("push2his.eastmoney.com")) {
    return new Response(JSON.stringify({ data: { klines: history().map(row => row.join(",")) } }), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  return new Response(JSON.stringify({ data: { diff: [] } }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
};
try {
  const response = await onRequestGet({
    request: new Request("https://local.test/api/scan?codes=600001"),
  });
  const result = await response.json();
  assert.equal(response.status, 200);
  assert.equal(result.coverage.type, "watchlist_only");
  assert.equal(result.trackedItems[0].code, "600001");
  assert.equal(result.trackedItems[0].boxDays, 250);
  assert.ok(result.warnings.some(warning => warning.includes("强势板块扫描失败")));
} finally {
  globalThis.fetch = originalFetch;
}

console.log("PASS scan supplies 250-session bases and watchlist tracking/exit-review signals");
