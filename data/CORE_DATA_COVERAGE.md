# Core data coverage ledger

This ledger is an evidence-oriented inventory, not a claim that all datasets have been collected.

## Rules
- A dataset is complete only after its artifacts, hashes, requested/actual ranges, universe counts and record counts have been checked.
- Null means unknown/not measured; it must never be interpreted as zero.
- `verified` requires independent coverage checks. A green CI job or a successful probe alone is insufficient.
- `first_public_at`, `known_at`, and `captured_at` are separate timestamps. Reporting period and query date are not substitutes.
- Current listed securities do not represent the historical A-share universe.
- Strategy live approval remains false until the strict research gate independently passes.

## Current snapshot
The JSON records the observed run IDs and known limitations as of 2026-12-23. Update it only from actual run artifacts and source-backed measurements. Do not fill unknown counts with estimates.

## Status meanings
- `not_implemented`: no verified collector/data pipeline exists.
- `blocked_credentials`: a required credential or permission prevents collection.
- `running`: a real collection run is executing.
- `partial`: a probe or partial dataset exists, but required coverage is incomplete.
- `verified`: artifact and coverage checks passed.
- `not_pit_ready`: data exists but historical knowledge-time admission is not satisfied.
- `not_verified`: evidence is insufficient to make a coverage claim.
- `failed`: a real collection or validation attempt failed.
