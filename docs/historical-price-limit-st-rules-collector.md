# Historical price-limit and ST status collector

Uses Tushare Pro `stk_limit` for per-security daily upper/lower prices and BaoStock daily `isST`/`tradestatus` flags for positive and negative ST-status observations. A Tushare token is required and is read only from the `TUSHARE_TOKEN` environment variable / GitHub Actions secret. If missing, the manifest says `blocked_credentials`, never `empty_unverified`.

The first workflow probes one supplied trading date. Full history requires a complete exchange trading-date file; the collector paginates each Tushare date request in 5,000-row batches. `stk_limit` is actual daily band prices, not a complete narrative rulebook; ST rows are positive evidence only, and missing rows are not interpreted as normal status. Official rule-change documents, board/IPO effective dates and PIT timestamps remain separate validation work.
