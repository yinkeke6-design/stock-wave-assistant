# Research visits history collector

Uses documented AkShare `stock_jgdy_tj_em(date='YYYYMMDD')`; the date is a query start date and the documentation describes a historical result set. Default starts at 1990-01-01, which is not proof of coverage back to that date.

Run `python scripts/collect_research_visits_history.py --start-date 19900101`. Outputs JSONL and a SHA-256 manifest. Visit date (`接待日期`) and announcement date (`公告日期`) remain separate. Neither is promoted to verified `first_public_at`. Empty results are `empty_unverified`; strict PIT remains false until original announcements and timestamps are reconciled.
