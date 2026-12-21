# Changdian Run 147 ignition review (research only)

- Run: https://github.com/yinkeke6-design/stock-wave-assistant/actions/runs/50640179205
- Commit replayed: `38cba5377aa2fcc58355161b02d3e3e9d94b4ef7`
- Artifact: `CHANGDIAN-FOUR-TYPE-PIT-REPLAY-MATRIX-50640179205` (63,849,852 bytes)
- Scope: `sh.600584`, 2013-01-04 through 2026-12-08, 3,159 sessions, 126/252/504-session driver windows.
- All replay jobs and the 5/28-vs-5/13 assertions completed successfully. Research-only; no production or trade signal changes.

## Findings from the actual daily snapshots

1. 2014-05-19 through 2014-05-27 are consistently blocked by `BEARISH_TREND_DETERIORATION`. On 2014-05-19, 20/60-session returns were -17.43%/-21.28%; by 2014-05-27 they had improved to -1.15%/-11.99%, but the model still correctly withheld an ignition candidate while the trend gate remained bearish.
2. 2014-05-28 is the first early-transition/launch-point *candidate* in that sequence: 20-session return +12.31%, 60-session return -3.94%, status `DRIVER_CATALYST_EXPECTATION_CANDIDATE`, causal evidence only partial, technical status `PIT_DRIVER_EARLY_TREND_RECLAIM`. It is explicitly unconfirmed and emits no trade.
3. 2014-06-06 is a stronger observation: status `DRIVER_BACKED_MAINWAVE_CANDIDATE`, causal status `VERIFIED_CAUSAL_TYPE`, qualified type `TECHNICAL_BREAKTHROUGH`; still no confirmed launch or trade.
4. 2014-06-12 falls back to partial causal confirmation because 60-session return is -0.36%; it remains a candidate, not a confirmation.
5. 2014-07-22 classifies a compound main wave with both `TECHNICAL_BREAKTHROUGH` and `EARNINGS_ACCELERATION` qualified. However, technical status is `WATCH_ONLY`, launch-point candidate is false, and trade signal is NONE. This is a useful continuation/compound classification, not the first ignition.
6. Outcome audit clusters show 2014-05-28..2014-06-06 and 2014-06-12..2014-07-08 in all three lookback windows. Their 120-session close-to-close returns are +63.08% and +81.93%, respectively. These are descriptive paths, not next-open executable backtests.

## Data and interpretation limits

- The PIT registry has 40 events on 23 dates, across 25 source URLs. It has no event records in 2016, 2018, 2021, 2022, 2023, or 2026; the largest date gap is 1,493 calendar days (2020-02-03 to 2024-03-06).
- Industry-cycle event count is zero. Asset pillar count is one. This is a coverage gap, not proof that those drivers did not exist.
- The artifact contains daily model snapshots and close-to-close outcome audits, but not the raw per-day OHLC fields needed to prove next-session open fills, limit-up/down execution, costs and slippage. Do not call these results a trading backtest.
- The retrospective price label dated 2014-05-19 is seven sessions before the first model candidate on 2014-05-28. It is an evaluation label only and must never be fed back into the model. It warns that the model may still be late relative to the earliest price turn.

## Follow-up gates

- Add regression checks that 2014-05-19..2014-05-27 remain bearish-blocked, 2014-05-28 remains an unconfirmed early-transition candidate, and 2014-07-22 remains a qualified compound continuation/watch rather than a launch signal.
- Build a separate OHLCV-based T+1 next-open replay for candidate dates, with price-limit, suspension, fees and slippage handling; report executable outcomes separately from descriptive close-to-close paths.
- Expand the PIT company-event ledger and add historical industry-cycle and asset-repricing evidence before claiming four-driver coverage.
- Do not loosen bearish-trend guards merely to move the candidate date earlier. Any new reversal route must be tested against false bottoms and the full historical sample.
