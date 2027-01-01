import { createHash } from "node:crypto";
import { writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { spawnSync } from "node:child_process";

const code = process.argv[2] || "002594";
const asOf = process.argv[3] || "2012-07-09";
const outputPath = process.argv[4] || "/tmp/cninfo-business-probe.json";
const result = {
  case: "historical issuer business evidence probe",
  code,
  asOf,
  source: "CNINFO",
  status: "FETCH_FAILED",
  documents: [],
  limitations: [
    "A filing title and extracted text are source leads, not independently verified claims.",
    "A human must review the original document, correction history, policy scope, and earnings transmission.",
  ],
};

function disclosedAt(value) {
  const numeric = Number(value);
  if (Number.isFinite(numeric) && numeric > 0) return new Date(numeric).toISOString();
  const parsed = Date.parse(String(value || ""));
  return Number.isFinite(parsed) ? new Date(parsed).toISOString() : null;
}

try {
  if (!/^\d{6}$/.test(code) || !/^\d{4}-\d{2}-\d{2}$/.test(asOf)) {
    throw new Error("Expected a six-digit code and YYYY-MM-DD as-of date");
  }
  const listingResponse = await fetch("https://www.cninfo.com.cn/new/data/szse_stock.json", {
    headers: { "User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/" },
    signal: AbortSignal.timeout(15000),
  });
  if (!listingResponse.ok) throw new Error(`CNINFO issuer-list HTTP ${listingResponse.status}`);
  const listing = await listingResponse.json();
  const issuer = (listing.stockList || []).find(item => String(item.code) === code);
  if (!issuer?.orgId) throw new Error(`CNINFO issuer list has no orgId for ${code}`);
  const year = Number(asOf.slice(0, 4));
  const startDate = `${year - 2}-01-01`;
  const form = new URLSearchParams({
    tabName: "fulltext",
    column: "szse",
    plate: "",
    stock: `${code},${issuer.orgId}`,
    seDate: `${startDate}~${asOf}`,
    pageNum: "1",
    pageSize: "50",
    isHLtitle: "true",
    searchkey: "",
    secid: "",
    category: "",
    trade: "",
    sortName: "",
    sortType: "",
  });
  const response = await fetch("https://www.cninfo.com.cn/new/hisAnnouncement/query", {
    method: "POST",
    headers: {
      "User-Agent": "Mozilla/5.0",
      "Referer": "https://www.cninfo.com.cn/",
      "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    },
    body: form,
    signal: AbortSignal.timeout(20000),
  });
  if (!response.ok) throw new Error(`CNINFO HTTP ${response.status}`);
  const payload = await response.json();
  const rows = Array.isArray(payload.announcements) ? payload.announcements : [];
  const reports = rows.filter(row => /年度报告|半年度报告|年报|半年报/.test(String(row.announcementTitle || "")));
  result.status = reports.length ? "DOCUMENTS_FOUND" : "NO_ANNUAL_REPORT_MATCH";
  result.totalRecords = Number(payload.totalAnnouncement) || rows.length;
  for (const row of reports.slice(0, 5)) {
    const publishedAt = disclosedAt(row.announcementTime);
    const adjunctUrl = String(row.adjunctUrl || "");
    const document = {
      title: String(row.announcementTitle || ""),
      code: String(row.secCode || code),
      publishedAt,
      knownByAsOf: !!publishedAt && publishedAt.slice(0, 10) <= asOf,
      sourceUrl: adjunctUrl.startsWith("http")
        ? adjunctUrl
        : adjunctUrl ? `https://static.cninfo.com.cn/${adjunctUrl.replace(/^\/+/, "")}` : null,
      textStatus: "NOT_DOWNLOADED",
    };
    if (document.sourceUrl && document.knownByAsOf) {
      const pdfResponse = await fetch(document.sourceUrl, {
        headers: { "User-Agent": "Mozilla/5.0", "Referer": "https://www.cninfo.com.cn/" },
        signal: AbortSignal.timeout(30000),
      });
      if (pdfResponse.ok) {
        const pdf = Buffer.from(await pdfResponse.arrayBuffer());
        document.bytes = pdf.length;
        document.sha256 = createHash("sha256").update(pdf).digest("hex");
        const pdfPath = `/tmp/cninfo-${code}-${document.publishedAt.slice(0, 10)}.pdf`;
        await writeFile(pdfPath, pdf);
        document.textStatus = existsSync("/usr/bin/pdftotext") ? "PARSER_PENDING" : "PARSER_UNAVAILABLE";
        if (document.textStatus === "PARSER_PENDING") {
          const extracted = spawnSync("/usr/bin/pdftotext", ["-layout", pdfPath, "-"], {
            encoding: "utf8",
            maxBuffer: 8 * 1024 * 1024,
          });
          if (extracted.status === 0) {
            const pages = extracted.stdout.split("\f");
            const terms = /(主营业务|主要产品|客户|产能|订单|供应商|汽车|电池|新能源)/;
            document.textStatus = "EXTRACTED";
            document.excerpts = pages.flatMap((page, index) => {
              const lines = page.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
              return lines.flatMap((line, lineIndex) => terms.test(line)
                ? [{ page: index + 1, text: lines.slice(Math.max(0, lineIndex - 1), lineIndex + 2).join(" ").slice(0, 600) }]
                : []);
            }).slice(0, 12);
          } else {
            document.textStatus = "PDF_TEXT_EXTRACTION_FAILED";
            document.textError = (extracted.stderr || "").slice(0, 200);
          }
        }
      } else {
        document.textStatus = `PDF_HTTP_${pdfResponse.status}`;
      }
    }
    result.documents.push(document);
  }
} catch (error) {
  result.error = String(error?.message || "CNINFO request failed").slice(0, 240);
}

await writeFile(outputPath, `${JSON.stringify(result, null, 2)}\n`, "utf8");
console.log(JSON.stringify({
  code: result.code,
  asOf: result.asOf,
  status: result.status,
  documents: result.documents.map(({ title, publishedAt, knownByAsOf, textStatus }) =>
    ({ title, publishedAt, knownByAsOf, textStatus })),
  error: result.error || null,
  outputPath,
}, null, 2));
