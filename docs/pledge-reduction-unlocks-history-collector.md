# Shareholder reductions and restricted-share unlocks

Uses documented AkShare `stock_ggcg_em(symbol='股东减持')` and `stock_restricted_release_detail_em(start_date,end_date)`. This implements reduction and unlock candidates only. Pledge creation/release history is explicitly still missing and is not represented as collected.

Reduction event-period and announcement date remain raw source fields; unlock date is an event date, not first-public time. Empty results are `empty_unverified`. Strict PIT remains false until source filings, disclosure timestamps, correction versions and full coverage are reconciled.
