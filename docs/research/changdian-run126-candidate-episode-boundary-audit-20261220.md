# Run 126: candidate-episode boundary audit (2026-12-20)

## Scope and safety

- Instrument: Changdian Technology (600584.SH)
- Source: Run 126 full-history replay artifact, existing BaoStock daily history
- Window: 2013-01-04 through 2026-12-08, 3,159 sessions, 5,716 bars
- This is an evaluation-only audit. It does not change candidate generation, signal status, or trading behavior.
- No forward return or retrospective pivot label is used to define an episode.

## Run 126 baseline

| Driver lookback | Candidate days | Candidate clusters |
|---|---:|---:|
| 126 sessions | 234 | 21 |
| 252 sessions | 391 | 36 |
| 504 sessions | 406 | 38 |

No candidate was classified as a confirmed launch point; trade_signal remained NONE.

## Newly found boundary problem

The baseline cluster summary can combine distinct bursts separated by long periods with no candidate observations.

Two concrete examples from the 126-session daily replay:

1. Baseline cluster 6: 2014-07-31 through 2015-01-20, 49 candidate sessions. The actual candidate dates form separate bursts: 2014-07-31 through 2014-10-31, then 2015-01-15 through 2015-01-20. The gap between the last candidate date in the first burst and the next burst is 76 calendar days.
2. Baseline cluster 9: 2015-02-27 through 2015-05-22, 26 candidate sessions. The candidate observations occur in a February-April burst and a separate May 21-22 burst, with a 48-calendar-day gap.

This matters because the outcome audit anchors forward returns to the first date of the merged cluster. A single long cluster can therefore hide multiple distinct market regimes and make a continuation/re-ignition episode look like one event.

## Sensitivity-only segmentation

A simple candidate-date gap audit was performed on the 126-session daily states. It is not a proposed final rule; it is a diagnostic sensitivity test.

For candidate observations from 2014-05-01 through 2015-06-30:

- 106 candidate days were present.
- Splitting whenever the gap between candidate dates exceeded 5 calendar days produced 12 episodes.
- Splitting at 10 calendar days produced 8 episodes.
- Splitting at 15 calendar days produced 3 episodes.

The sensitivity is large, so a fixed calendar-gap threshold must not be adopted as a production rule. The next implementation should use trading-session gaps and state transitions, and should separately label:
- initial ignition,
- trend continuation,
- pullback / cooling,
- re-acceleration,
- structural failure / invalidation.

## Candidate evidence around the first 2014 transition

The 2014-05-28 observation already had a useful causal/technical combination:
- Publicly available 2014-04-18 disclosure evidence included order activity and utilization improvement, FC-LF mass production, and FCBGA reliability qualification.
- On 2014-05-28 the close was above MA20 and MA60; 20-session return was +12.31%, while 60-session return was still -3.94%.
- The unified observation remained an unconfirmed early-transition candidate, not a confirmed launch or trade signal.

This is a more meaningful early-transition hypothesis than simply treating a later large price advance as proof. However, the PIT registry remains sparse across later years, so causal completeness is not established.

## Required next research

1. Add an evaluation-only episode splitter based on trading-session candidate gaps and state transitions; retain the original clusters for compatibility.
2. Re-run 126/252/504-session audits and compare episode counts and forward paths without using outcomes to choose boundaries.
3. Manually audit PIT event coverage around each candidate burst, including negative/counter evidence and the exact first-public trading session.
4. Only after boundary stability is demonstrated, consider connecting episode lifecycle labels to the unified main-wave output. Do not promote any episode to confirmed launch without independent PIT and executable T+1 validation.

## Current integration status

The four driver types and early-transition/recovery routes are present in the research branch's unified observation path, but Run 126 still reports no confirmed launch and no trade signal. This audit does not merge or deploy the research branch.
