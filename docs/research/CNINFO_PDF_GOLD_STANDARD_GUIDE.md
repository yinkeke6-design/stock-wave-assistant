# CNINFO PDF Gold-Standard Annotation Guide (v1)

This guide is for the 36-row queue in `cninfo_pdf_gold_standard_template.csv`.

## 1. Do not use title as the final label

Read the PDF body. A title match only creates a candidate. Record the actual event described in the body and cite page number plus a short verbatim quote. If the PDF is ambiguous, use `UNCERTAIN`; do not force a class.

## 2. Controlled semantic labels

### BID_WIN
- `PREQUALIFIED_CANDIDATE`: 入围、第一中标候选人、预中标，尚未收到正式中标通知。
- `FORMAL_AWARD_NOTICE`: 已收到正式中标通知/确认中标。
- `CONTRACT_SIGNED_AFTER_AWARD`: 中标后另行签署正式合同。
- `PROJECT_EXECUTION_UPDATE`: 项目开工、交付、履约进展。
- `FAILED_OR_WITHDRAWN`: 未中标、流标、撤销或终止。
- `UNCERTAIN`.

### ORDER_CONTRACT
- `FRAMEWORK_ONLY`: 框架协议/意向协议，尚无确定订单义务。
- `MATERIAL_CONTRACT_SIGNED`: 已签署具有明确交易内容的合同。
- `CONTRACT_PROGRESS`: 已签合同的履行进展、阶段确认或收款。
- `CONTRACT_CHANGE_OR_TERMINATION`: 变更、解除、违约、终止。
- `BID_RELATED_NOT_CONTRACT`: 仅涉及招投标/中标，尚非合同签署。
- `LEGAL_MENTION_ONLY`: 仅法律意见、审计/核查材料提及合同。
- `UNCERTAIN`.

### EARNINGS_FORECAST
- `FIRST_FORECAST`: 首次业绩预告。
- `FORECAST_REVISION`: 业绩预告修正。
- `EARNINGS_FLASH`: 业绩快报。
- `FORMAL_REPORT`: 定期报告正式披露。
- `UNCERTAIN`.

## 3. Economic materiality

Use `HIGH`, `MEDIUM`, `LOW`, `NOT_STATED`, or `UNCERTAIN`. Do not infer materiality from headline wording alone.

- HIGH: PDF provides a quantified, plausibly material revenue/profit/order impact with a defensible denominator or explicit company statement.
- MEDIUM: quantified project/order exists but contribution, margin, execution, or denominator remains uncertain.
- LOW: small, routine, non-binding, or immaterial disclosure supported by the document.
- NOT_STATED: document does not provide enough information.
- UNCERTAIN: conflicting or ambiguous evidence.

## 4. Amount, counterparty and profit impact

Transcribe exact values and units. Keep original currency/unit and distinguish:
- contract amount vs bid price vs project total investment vs annual revenue;
- company itself vs subsidiary vs consortium share;
- total contract value vs the listed company's attributable portion;
- forecast net profit vs deducted non-recurring net profit.

Never convert or annualize unless the source supports it. Record `NOT_STATED` when absent.

## 5. Time and tradability

- `DATE_ONLY`: date is known but release time is not; earliest eligible price session is the next exchange trading session after the announcement date.
- `CLOCK_TIME_UNVERIFIED`: clock time exists but is not independently authenticated; treat exactly like DATE_ONLY.
- Only separately verified official release-time evidence can permit same-day eligibility. Record source and proof before changing the default.
- Weekends and exchange holidays are not trading sessions. Use the actual exchange calendar, not calendar-day offsets.
- This annotation file does not itself calculate an eligible trading date.

## 6. Review protocol

1. Reviewer 1 and reviewer 2 label independently without seeing the other's labels.
2. Preserve disagreements; adjudication records the final label and reason.
3. For a single-reviewer pilot, use a second blind pass after a delay and explicitly mark it as same-reviewer, not independent double review.
4. Report TP/FP/FN for every automated field against the adjudicated labels. Coverage is not precision or recall.
5. Keep all original snippets and source PDF references. No unsupported inference.

## 7. Expectation-gap interpretation (not a label shortcut)

An earnings forecast is a forward-looking catalyst, but positive year-over-year growth is not automatically a positive expectation surprise.

For every event, keep these concepts separate:
- **Baseline expectation**: the latest verifiable company guidance or timestamped analyst-consensus estimate that was public before the event. Preserve source, publication time, metric, forecast period, accounting basis, and estimate range.
- **New information**: first forecast, forecast revision, earnings flash, formal report, contract/order evidence, product-price change, or policy/industry evidence.
- **Expectation surprise**: compare new information with the baseline only when period, metric, consolidation scope, and accounting basis are comparable. If the baseline is unavailable, record `BASELINE_UNKNOWN`; never manufacture a consensus or use realized future data as the baseline.
- **Price already discounted**: measure pre-event return/relative strength and market response separately. A strong result after a large prior run may be good news but not an unpriced surprise.
- **Quality and durability**: separate recurring profit from non-recurring gains, operating cash flow, margin/price effects, order execution, capacity constraints, and one-off reversals.

Use independent event states such as `EXPECTATION_FORMING`, `EXPECTATION_STRENGTHENING`, `EXPECTATION_BROADENING`, `REALIZATION`, `REVERSAL`, and `UNKNOWN`. These are research descriptors, not a mandatory linear sequence and not trade signals.

A later event study must use the conservative PIT eligible session, compare treated events with matched controls, report pre-event lead effects and post-event lag effects separately, and control for prior trend, industry, size, liquidity, and market regime. Include placebo tests, multiple-testing correction, time-split OOS, and Top3/Top5 contribution removal. Do not equate event count, forecast growth, or rule-classifier confidence with predictive edge.

## 8. Research boundary

These 36 rows are a narrow-window, stratified exploratory sample, not a probability sample of all CNINFO disclosures. Use them to debug taxonomy and extraction. Do not estimate population accuracy or event-return effects from this sample. No scoring, buy/sell signal, or causal claim is authorized.
