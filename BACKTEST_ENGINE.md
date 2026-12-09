# Contraction-breakout baseline backtest engine

This is the first executable research baseline, not a claim that the strategy is profitable. It uses only Python's standard library.

## Input contracts

### Daily bars CSV
Required columns:
`date,code,open,high,low,close,volume,tradestatus,limit_up,limit_down`

- One row per security per exchange session, including suspension rows (`tradestatus=0`) where available.
- `limit_up` and `limit_down` must be the verified historical price limits for every tradable row. The engine fails closed if they are absent/invalid; it does not infer today's rules for old dates.
- Dates must be present in the explicit exchange calendar. Duplicate security/date rows are rejected.
- Raw, unadjusted OHLC prices are used for fills. Corporate actions and delisting cash-out handling are not yet implemented; this baseline must not be treated as a complete full-market backtest until those are handled.

### Exchange calendar CSV
One ascending `date` column, one row per actual exchange session. Do not synthesize dates from calendar weekdays.

### Dated fee schedule CSV
Required columns:
`start_date,commission_bps,stamp_tax_bps,transfer_bps,slippage_bps`

Each row defines the rates from that date until the next row. Rates are basis points (1 bp = 0.01%). Supply historically verified rate changes; the engine refuses to backtest dates before the first schedule row. Commission minimum defaults to RMB 5 per order and can be overridden.

## Baseline signal

For a signal on session t:
1. Require 2 x N prior exchange sessions with valid tradable bars.
2. The most recent N sessions' average normalized intraday range must be at least the configured percentage narrower than the preceding N sessions.
3. Session t closes above the highest high of the recent N-session box.
4. Session t volume is at least the configured multiple of the recent N-session average volume.

The signal is known only after session t closes. Entry is attempted at session t+1 open, never at t close. A missing/suspended next-session bar or an open locked at the historical upper limit is skipped rather than delayed.

## Execution and portfolio assumptions

- Fixed initial-capital slot sizing, equal-weight slots, board lot 100 by default.
- Buy and sell slippage applied to both sides; commission and transfer fees both sides; stamp tax on sells.
- T+1: scheduled exit is no earlier than the next exchange session after entry.
- Exit is attempted at the scheduled session close. If the close is locked at the historical lower limit, exit is delayed until a later executable close.
- Missing/suspended bars do not create fills. Holdings retain the last observed close for mark-to-market during missing/suspended sessions.
- Positions still open at the end are marked to the last observed close and reported separately; they are not silently liquidated.
- No intraday queue model, stop-loss, take-profit, delisting settlement, corporate-action share adjustment, point-in-time index membership, sector filter or benchmark is included yet. These are known limitations, not assumed solved.

## Run

```bash
python scripts/backtest_contraction_breakout.py \
  --bars data/daily.csv \
  --calendar data/calendar.csv \
  --fees data/fees.csv \
  --out backtest-output
```

Outputs: `report.json`, `trades.csv`, `equity_curve.csv`.

## Interpretation guardrails

Do not publish a strategy win rate or return as evidence of an edge until:
- the security universe includes delisted securities and is point-in-time correct;
- price-limit history, fee schedule, exchange calendar and suspension data are independently validated;
- corporate actions, delisting outcomes and board-specific rules are implemented;
- training/validation/test periods are time-ordered and a final untouched test period is retained;
- costs, slippage, participation and portfolio assumptions survive sensitivity tests.
