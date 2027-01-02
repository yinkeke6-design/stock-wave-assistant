# Pledge, shareholder reduction and restricted-share unlock history

Uses documented AkShare feeds: `stock_gpzy_pledge_ratio_detail_em()` for pledge detail records, `stock_ggcg_em(symbol='股东减持')` for shareholder reductions, and `stock_restricted_release_detail_em(start_date,end_date)` for restricted-share unlock details. The pledge detail endpoint returns a large all-records response at the time of collection; it is not a historical daily snapshot series and must not be treated as point-in-time state history.

Pledge start/end dates, reduction period/announcement dates and unlock event dates remain distinct raw fields. None is promoted to verified first-public time. Empty results are `empty_unverified`. Strict PIT remains false until source filing links, timestamp validation, corrections and coverage reconciliation are completed.
