# CNINFO correction and restatement history collector

Collects CNINFO announcement candidates using correction/supplement/revision keywords and accounting-error/restatement keywords. Downloads original PDFs, stores raw publication timestamps, source URLs, per-task status and SHA-256.

The output is a candidate version archive, not a verified version chain. Original and corrected filings must be linked by issuer, report period and source announcement identifiers; raw publication timestamps are not promoted to first-public/known-at. Empty searches are `empty_unverified`; full historical coverage and strict PIT remain unverified.
