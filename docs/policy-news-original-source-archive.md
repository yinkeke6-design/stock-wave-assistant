# Policy/news original-source feed archive

Dataset: `policy_news_original_source_archive`.

This collector archives operator-configured HTTPS RSS/Atom feeds from official
government domains (`.gov.cn`, `.gov`, `.gov.hk`, `.gov.mo`). It stores
the original XML payload byte-for-byte under a SHA-256 filename and preserves
source-provided publication/update fields separately from capture time.

```bash
python scripts/collect_policy_news_original_source_archive.py --feeds-file config/official_policy_feeds.txt --output-dir artifacts/policy-news
```

One HTTPS URL per line is required in the feed file.

## Acceptance limits

This is a feed snapshot collector, not a complete policy archive. Configure
and validate the official feed inventory; compare each feed item with its
original notice page/PDF; monitor feed truncation and edits; retain recurring
snapshots. A feed publication field is preserved verbatim but strict PIT remains
false until its semantics and original-publication evidence are verified.
