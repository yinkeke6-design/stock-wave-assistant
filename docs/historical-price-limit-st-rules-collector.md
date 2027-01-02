# Historical price-limit and ST status collector

Uses Tushare Pro `stk_limit` for per-security daily upper/lower prices and BaoStock daily `isST`/`tradestatus` flags for positive and negative ST-status observations. BaoStock ST history does not require a token. Tushare price-limit rows require `TUSHARE_TOKEN` from the GitHub Actions secret; if missing, only the price-limit feed is `blocked_credentials`, while BaoStock ST collection still runs.

The first workflow probes one supplied trading date. Full history requires a complete exchange trading-date file; the collector paginates each Tushare date request in 5,000-row batches. `stk_limit` is actual daily band prices, not a complete narrative rulebook; ST rows are positive evidence only, and missing rows are not interpreted as normal status. Official rule-change documents, board/IPO effective dates and PIT timestamps remain separate validation work.
