# Daily market breadth and sentiment proxy collector

Uses documented AkShare Eastmoney pools for limit-up (`stock_zt_pool_em`), limit-down (`stock_zt_pool_dtgc_em`), broken-board (`stock_zt_pool_zbgc_em`), previous-day limit-up (`stock_zt_pool_previous_em`), and SSE daily turnover (`stock_sse_deal_daily`). Supply a list of YYYYMMDD dates.

This is a partial proxy, not full-market advancing/declining breadth: limit-pool feeds are recent-only, and SSE turnover is Shanghai-only from 2021-12-27. Complete breadth still requires complete all-A daily bars with listing/suspension/limit-rule controls. Empty results are `empty_unverified`; strict PIT is false.
