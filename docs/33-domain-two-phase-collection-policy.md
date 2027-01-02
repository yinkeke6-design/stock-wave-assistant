# 33-domain two-phase collection and acceptance policy

## Purpose

Prevent the circular gate that required full-history evidence before collection could start.

## Phase A — collector capability preflight

The 33-domain preflight checks collector entrypoints, live bounded source probes, raw/normalized parity, durable checkpoints, unit tests, and forced-kill/resume evidence.

A result of 33/33 READY authorizes entry into Phase B. It does not claim full-history coverage, strict PIT readiness, or CONTRACT-v2 acceptance.

### Phase A acceptance boundary: collection is not PIT readiness

Phase A is a collector-capability gate, not a strict-PIT gate. A source-native
publication timestamp is retained when supplied. If a source does not expose
historical `source_public_at` or `known_at`, the normalized row may omit the
field or mark it `UNKNOWN`; this is a PIT limitation/warning, not a reason to
block acquisition readiness. `captured_at`, raw/normalized identity parity,
source reachability, durable checkpoint/resume, and truthful task status remain
required. The formal CONTRACT-v2.1 validator separately decides whether the
result is STRICT_READY, LIMITED, or NOT_READY for point-in-time research.

## Phase B — staged historical acquisition

Historical acquisition is allowed only after Phase A is 33/33 READY. It runs in isolated GitHub Actions jobs and artifact namespaces, in resumable bounded shards. It must:

- retain immutable raw records and normalized records;
- persist task-level checkpoints and retry only failed/incomplete tasks;
- record provider pagination/end-of-stream evidence and universe reconciliation;
- preserve source timestamps as supplied; do not infer publication time from report/signature/web timestamps;
- publish one CONTRACT-v2 package per domain only when its evidence is complete;
- keep partial, empty-unverified, failed, and credential-blocked states distinct.

This is validation acquisition on feature branches / Actions artifacts only. It does not merge main, deploy, or publish production data. No single shard may mark a domain complete unless the source's full expected universe/window has been reconciled.

## Contract interpretation amendment

Read `docs/33-domain-contract-v2-pragmatic-amendment.md` together with this workflow policy. The amendment replaces one-size-fits-all evidence mechanics with source-appropriate evidence and separates collection acceptance from strict PIT readiness. It does not permit bounded smoke or partial coverage to be reported as full-history PASS. The validator must be updated to implement the amendment before the revised standard is considered active.

## Phase C — formal CONTRACT-v2 acceptance

The unified validator consumes only dedicated full-history CONTRACT-v2 packages. It checks complete coverage, pagination termination, raw/normalized lineage, PIT evidence, hashes, and forced-kill/resume evidence. Bounded smoke packages remain ineligible.

A domain that fails remains resumable and is re-collected; no gate is waived and no synthetic evidence is allowed.

## Gate transition

The correct dependency is:

33/33 READY -> staged historical acquisition -> CONTRACT-v2 validation

Never:

CONTRACT-v2 PASS -> permission to begin historical acquisition

## Operational safety

Do not merge, deploy, or expose the artifacts as production research data as part of this workflow. Keep API credentials in GitHub Actions Secrets only.
