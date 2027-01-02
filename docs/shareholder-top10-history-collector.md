# Quarterly top-10 shareholder history

Uses documented AkShare `stock_gdfx_top_10_em(symbol, date)` and `stock_gdfx_free_top_10_em(symbol, date)` feeds. Input security identifiers must include market prefix (`sh`, `sz`, `bj`); quarter dates are supplied explicitly. Both feeds are stored separately.

Report quarter is not publication time. Original filings, announcement version history, beneficial-owner linkage and PIT timestamps are not supplied by this collector; `strict_pit_ready` is false. Empty responses remain `empty_unverified`.
