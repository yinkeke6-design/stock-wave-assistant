# Historical price-limit and ST status collector

Uses Tushare Pro `stk_limit` for per-security daily upper/lower prices and `stock_st` for positive ST designation snapshots. A Tushare token is required and is read only from the `TUSHARE_TOKEN` environment variable / GitHub Actions secret. If missing, the manifest says `blocked_credentials`, never `empty_unverified`.

The first workflow probes one supplied trading date. Full history requires a complete exchange trading-date file and endpoint pagination. `stk_limit` is actual daily band prices, not a complete narrative rulebook; ST rows are positive evidence only, and missing rows are not interpreted as normal status. Official rule-change documents, board/IPO effective dates and PIT timestamps remain separate validation work.
