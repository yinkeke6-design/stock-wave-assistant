# CNINFO company operating evidence collector

Queries CNINFO full-text announcement search for three candidate evidence domains: product/technology/patent/certification; customer/supplier/order; production capacity/mass production/yield. It downloads original PDF files, stores source metadata and SHA-256, and records each domain/keyword/market/date task. Empty queries are `empty_unverified`.

This is an evidence-discovery collector, not a fact verifier. Keyword hits do not prove a patent grant, customer relationship, order, production start, capacity or yield. CNINFO announcement timestamp is retained as raw source metadata and is not promoted to `first_public_at` or `known_at`. Full-text extraction, issuer identity resolution, correction linkage and PIT validation remain required.

    
## 2026-12-27 completion semantics and durable artifacts
- `query_tasks_complete` reports only whether the requested keyword/market windows reached terminal pages without task errors.
- `coverage_complete` is hard-coded false for this keyword-discovery collector: keyword pagination is not proof of complete company-fact or historical-domain coverage.
- PDF and extracted-text files are flushed and fsynced before the task checkpoint advances; candidate JSONL and checkpoints retain their existing durable writes.
- This does not upgrade candidate announcements into verified product/customer/order/capacity facts, nor satisfy full-history or strict-PIT acceptance.


## 2026-12-27 raw-page audit trail
- Each CNINFO query page payload is retained as a raw JSONL record with dataset, keyword, market, date range, page number, capture time and source.
- The raw-page file is flushed and fsynced per record; its SHA-256 is included in the manifest separately from the normalized candidate JSONL hash.
- Raw page snapshots preserve the source response for later parser correction and coverage audits; they do not upgrade keyword candidates to verified facts or establish exhaustive historical coverage.
