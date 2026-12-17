# Earnings expectation baseline review queue

File: `data/research/earnings_expectation_baseline_review_template.csv`

This queue contains the 12 earnings-forecast PDF rows from the current bounded CNINFO sample. It is a manual evidence template, not a populated consensus database and not a gold-standard outcome.

## Non-negotiable rules

1. `baseline_type=UNKNOWN` and `expectation_surprise_status=BASELINE_UNKNOWN` are intentional defaults. Do not replace them unless a verifiable estimate that was public **before** the event is located.
2. Acceptable baseline sources are a timestamped prior company forecast/guidance or an archived analyst-consensus estimate. Record the original source title, URL, publication time, time quality, metric, fiscal period, accounting basis, unit, and range.
3. Do not use the subsequent formal annual/quarterly report, later analyst notes, realized earnings, or any post-event source as the baseline.
4. Compare only like-for-like periods, consolidation scopes, metrics, accounting bases, and units. If any mismatch remains, set `expectation_surprise_status=NOT_COMPARABLE`.
5. A forecast range is not a point estimate. Preserve low/high values and state the calculation method before computing a surprise. Do not silently choose the midpoint.
6. Keep reported net profit, adjusted/deducted net profit, non-recurring gains, and one-off impairment/reversal effects separate.
7. `pre_event_price_discount_status` is a separate review field. Good news after a large pre-event run is not automatically an unpriced positive surprise.
8. All event eligibility dates still follow the conservative PIT mapping: DATE_ONLY and CLOCK_TIME_UNVERIFIED are not intraday ordered and begin at the next eligible exchange session.

## Intended review states

- `BASELINE_UNKNOWN`: no valid pre-event baseline has been verified.
- `COMPARABLE`: baseline and event forecast have the same period, metric, scope, accounting basis, and unit.
- `NOT_COMPARABLE`: the records cannot be compared without an unsupported assumption.

A completed row still requires page-linked PDF evidence and independent or delayed blind review. This file must not feed a score or trade signal until gold-label quality and subsequent matched-control/out-of-sample research pass their gates.
