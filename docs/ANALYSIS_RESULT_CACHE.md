# Completed Analysis Result Cache

## Scope and storage choice

The completed-result cache is separate from the collection and preprocessing cache. The latter avoids Steam
requests or repeated CSV preprocessing and is reported by `metadata.cache_used`; the former avoids TF-IDF,
clustering, sentiment, issue detection, and summary construction and is reported by
`metadata.analysis_cache_hit`.

The service uses content-addressed JSON files under `data/analysis_cache/<digest-prefix>/<digest>.json`.
This matches the current single-service, local-data deployment, survives a process restart, is inspectable,
and needs no external database. Atomic same-directory replacement prevents incomplete writes from becoming
visible. This design is not intended to replace a shared database when multiple hosts need a common cache.

## Key and invalidation

The normalized key contains:

- `app_id`, review `limit`, `sample_mode`, language, and cluster `k`;
- available period and collection conditions;
- every field in `AnalysisConfig`, including TF-IDF, clustering, sentiment, and priority settings;
- an ordered SHA-256 fingerprint of review ID, raw/clean text, recommendation label, app ID, and game name;
- explicit analysis algorithm and result schema versions.

Pydantic expands omitted request defaults before key construction, so an omitted default and the same explicit
default share a key. Request timestamps, current cache-hit flags, credentials, and environment variables are
excluded. Review text contributes to the fingerprint but is not stored in the key descriptor.

An entry is invalid when any key input changes, its 30-day TTL expires, its envelope is malformed or incomplete,
or its result checksum, cache, algorithm, or schema version differs. Lazy maintenance keeps no more than 256
entries or 512 MiB, removing expired and then oldest entries. `refresh: true` bypasses a completed-result read and publishes a new
successful result. Exceptions are returned through the existing API error handling and are never cached.

## Concurrency and future job integration

Writes are atomic and file operations are protected inside one process. Two simultaneous misses may still run
the same analysis twice; in-flight deduplication belongs to the later asynchronous Job API. That layer can build
the same `CacheKey`, check `AnalysisResultCache`, coordinate work, and call `put()` only after successful job
completion.

## Limitations

- Manual analysis behavior changes must bump `ANALYSIS_ALGORITHM_VERSION`; response compatibility changes must
  bump `ANALYSIS_RESULT_SCHEMA_VERSION`.
- The cache is local to one filesystem and has no cross-host locking or replication.
- A hit still calls the review adapter because current input content must be fingerprinted and the current
  review-cache metadata must remain accurate.
- Cached response JSON contains the same representative review text as a normal analysis response. It does not
  contain API keys or environment variables, but the cache directory therefore requires the same local access
  controls as processed review data.

## Local timing sample

On 2026-11-29, one local App 1245620 processed snapshot supplied 997 reviews under the same `recent`, `k=5`
condition. One measured run, including input fingerprinting, analysis, and atomic cache write, took 0.747672 s.
Rebuilding the fingerprint and reading the completed result took 0.006687 s (111.8x for that run). This is a
single local development measurement, not a production latency guarantee; collection was intentionally excluded
and no result is claimed for other games, review counts, hardware, or concurrent load.
