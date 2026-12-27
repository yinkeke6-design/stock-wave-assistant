# CNINFO security lifecycle and issuer control event collector

Searches CNINFO announcement full text for candidate issuer control/asset events, company/security name and listing/delisting events, security-code crosswalk events, and ST/risk-warning status events. Downloads original PDF candidates and preserves raw announcement metadata, SHA-256 and task coverage.

This does not establish legal entity identity, effective status intervals, code predecessor/successor links or control-transfer completion. Candidate search hits require full-document review and official registry/exchange cross-checks. Raw source publication time is not promoted to first-public/known-at; strict PIT remains false.


## 2026-12-27 reliability correction
- Failed PDF downloads and malformed announcement rows leave the current page pending; they no longer advance the durable page checkpoint.
- PDF artifacts and task checkpoints are flushed and fsynced before progress is recorded.
- A short page does not override CNINFO's positive totalpages; only a verified terminal page or declared page boundary ends pagination.
- query_tasks_complete is limited to the requested keyword windows. coverage_complete remains false because keyword discovery cannot prove exhaustive issuer/lifecycle history.
