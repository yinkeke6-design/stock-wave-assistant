# BaoStock PIT financial supplement

The main-wave pipeline now supplements mutable Eastmoney financial tables with BaoStock rows selected strictly by `pubDate <= asof_date` and `statDate <= asof_date`. This source contributes selected profit and ratio metrics only. It does not provide complete raw income, balance-sheet, or cash-flow statements, so it never upgrades the full financial layer from PARTIAL to AVAILABLE.

Eastmoney rows whose `UPDATE_DATE` is after the simulated decision date remain quarantined. Their values are not passed into model metrics.
