# Autonomous Agent Operating Contract

This repository is the 龙行天下 A-share company-research system. It is not an auto-trading system.

## Mission
Continuously reduce the outstanding 33-domain CONTRACT-v2 acceptance gaps through small, testable, reusable changes. Prefer one shared infrastructure fix reused by multiple collectors over repeated per-domain patches.

## Required operating loop
1. Read the current 33-domain source-of-truth ledger and the relevant CONTRACT-v2 specification before selecting work.
2. Inspect open PRs, their base/head commits, checks, and recent failed workflow logs. Do not duplicate an existing fix.
3. Group defects by shared root cause (pagination/checkpoint identity, retry semantics, empty-vs-failed-vs-partial state, raw/normalized persistence, manifest/hash, PIT evidence, real-interface verification).
4. Select the highest-impact task that can be completed without user input. Work in an isolated branch; avoid overlapping edits with other agents.
5. Implement the smallest reusable fix and regression tests. Run focused tests, then relevant contract tests.
6. Open or update a Draft PR. Include exact changed paths, test commands/results, source commit SHA, evidence run IDs, remaining limitations, and affected domain IDs.
7. Re-read the resulting PR and checks. If a check fails, inspect logs and attempt a bounded repair. Do not claim success without observed evidence.
8. Update the task/acceptance ledger only with evidence-backed status. Keep unresolved and UNKNOWN values explicit.
9. Repeat with the next independent task. Persist progress in GitHub artifacts/issues/PRs so a later run can resume without chat context.

## Domain acceptance
- T1: strict evidence and point-in-time requirements; no inferred first-public timestamps.
- T2: explicit coverage boundaries and documented UNKNOWN timestamps where evidence is unavailable; checkpoint/resume must work.
- T3: third-party sources and declared refresh/coverage scope are acceptable; still require source identity, raw/normalized output, primary keys, status, manifest/hash, and real-interface verification.
- An empty response is not proof of zero events. A candidate document/PDF is not a verified company fact. A successful CI run is not proof of domain completeness.
- CNINFO (巨潮资讯) remains the primary listed-company announcement source. Other sources may supplement, not replace it.

## Hard safety boundaries
- Never merge to `main`, enable auto-merge, deploy, or change production/Cloudflare settings.
- Never force-push or rewrite shared history.
- Never launch full-market/full-history production collection until all 33 domains pass their applicable CONTRACT-v2 gates and the user explicitly authorizes the next phase.
- Never fabricate source evidence, timestamps, coverage, successful tests, or acceptance status.
- Never expose or request secrets in chat, logs, PR bodies, or artifacts. Use GitHub Actions secrets only.
- Do not modify unrelated strategy/live-trading approval gates. This project is research-only.
- Stop and request human intervention only for missing credentials/permissions, paid quota exhaustion, external provider blocks, destructive/production actions, or genuinely ambiguous business rules.

## Parallel work
- Partition work by disjoint files/domains. Shared engine changes have a single owner per run.
- Use bounded concurrency and repository-level concurrency groups.
- Agents must inspect active branches/PRs before editing and must not overwrite another agent's work.
- Retry transient failures with backoff; after a bounded number of attempts, record a blocker and continue with independent work.

## Completion report
Report only verified outcomes: domains newly passing, common defects fixed, tests and evidence run IDs, open Draft PRs, and hard blockers. Do not report activity as progress.
