# Institutional and fund holdings history collector

Dataset: `institutional_fund_holdings`.

Collects quarterly snapshots for six categories using documented AkShare
`stock_report_fund_hold(symbol, date)`: fund, QFII, social-security,
brokerage, insurance, and trust holdings.

```bash
python scripts/collect_institutional_fund_holdings_history.py --start-year 2010 --end-year 2026 --output-dir artifacts/institutional-holdings
```

Every report-period/category pair has an independent task result. Raw source
rows are retained with report period and capture time. Report period must not
be used as known-at/publication time: link original quarterly filings and
resolve their actual publication timestamps before PIT acceptance. The
summary endpoint does not represent complete fund-by-fund position detail.
