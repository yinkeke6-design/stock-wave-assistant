# CNINFO company operating evidence collector

Queries CNINFO full-text announcement search for three candidate evidence domains: product/technology/patent/certification; customer/supplier/order; production capacity/mass production/yield. It downloads original PDF files, stores source metadata and SHA-256, and records each domain/keyword/market/date task. Empty queries are `empty_unverified`.

This is an evidence-discovery collector, not a fact verifier. Keyword hits do not prove a patent grant, customer relationship, order, production start, capacity or yield. CNINFO announcement timestamp is retained as raw source metadata and is not promoted to `first_public_at` or `known_at`. Full-text extraction, issuer identity resolution, correction linkage and PIT validation remain required.
