import { writeFile } from "node:fs/promises";
import { onRequestGet } from "../functions/api/financial.js";

const code = "002594";
const asOf = "2012-07-09";
const request = new Request(`https://local.test/api/financial?code=${code}&asOf=${asOf}`);
const response = await onRequestGet({ request });
const body = await response.json();
if (!response.ok) throw new Error(`PIT financial probe returned HTTP ${response.status}`);

const result = {
  case: "financial-only historical sample",
  code,
  asOf,
  collectedAt: new Date().toISOString(),
  endpointStatus: response.status,
  financial: body,
  chainStatus: "PARTIAL_NOT_END_TO_END",
  chainGaps: [
    "This probe does not establish a policy-to-company beneficiary relationship.",
    "No historical technical or capital observations are joined by this probe.",
  ],
};
const outputPath = process.argv[2] || "/tmp/financial-pit-probe.json";
await writeFile(outputPath, `${JSON.stringify(result, null, 2)}\n`, "utf8");
console.log(JSON.stringify({
  case: result.case,
  code,
  asOf,
  providerStatus: body.status,
  tables: Object.fromEntries(Object.entries(body.tables || {}).map(([key, table]) => [key, table.status])),
  outputPath,
}, null, 2));
