# API Contract

## `GET /api/health`

분석 서버 생존 여부를 반환합니다. 수집 Adapter 연결 여부와는 별개입니다.

## `GET /api/games/search?query=...`

성공 응답은 `{"games": [{"app_id": 1091500, "name": "..."}]}` 형태입니다. 현재 Adapter가
없으면 `503`, upstream 검색 실패는 `502`, 파라미터 오류는 `422`입니다.

## `POST /api/analyze`

요청:

```json
{"app_id": 1091500, "limit": 1000, "k": 5, "refresh": false, "sample_mode": "balanced"}
```

`sample_mode`는 기존 동작인 `recent`가 기본값이며 `balanced`를 선택하면 추천·비추천 목표를
절반씩 나눕니다. `app_id > 0`, `2 <= limit <= 10000`, `2 <= k <= 50`입니다. 동기 요청이며 응답 최상위에는
`game`, `summary`, `sentiment`, `clustering`, `clusters`, `priorities`, `positive_aspects`, `metadata`, `warnings`가
있습니다. 분석 입력 오류는 `422`, Adapter 미연결은 `503`, 예상하지 못한 오류는 `500`입니다.

동기 분석과 작업 제출 API에서 선택 필드 `auto_k`의 기본값은 `false`입니다. 웹은 기본적으로
`true`를 보냅니다. 이때 `k`는 요청 기록에 남고 실제 군집 수는 자동 선택합니다.
`clustering`의 `requested_k`, `selected_k`, `formed_clusters`는 각각 요청값, 선택값, 실제 형성 수입니다.
`auto_k`와 `candidates`도 반환합니다. 각 후보에는 `k`와 실루엣 `score`가 있습니다.
수동 모드이거나 유효한 후보가 없으면 빈 배열입니다. 자동 모드에서 비교할 수 없으면 2개로 시도합니다.

### Completed analysis result cache

`POST /api/analyze` reuses a completed result only when the normalized analysis request and the actual
ordered review input are identical. Omitted request defaults and the same explicitly supplied defaults
produce the same key. The key is a SHA-256 digest over `app_id`, `limit`, `sample_mode`, language, `k`,
period/collection conditions when present, the complete `AnalysisConfig`, the analysis algorithm version,
the result schema version, and a SHA-256 fingerprint of analysis-relevant review values. Review text is
hashed but is not copied into the key descriptor. Volatile timestamps, the request-local review-cache flag,
API credentials, and environment variables are not key inputs.

Completed results are stored as one JSON envelope per digest under `data/analysis_cache`. A temporary file
in the same directory is flushed and atomically replaced, so a partial write is never published. Each read
checks the key, snapshot fingerprint, cache format, algorithm version, schema version, expiry, complete result
shape, result checksum, and normalized conditions. A malformed, incomplete, expired, or version-mismatched entry is a miss. Failed
analyses are never written. The default retention is 30 days, with lazy pruning to at most 256 entries and
512 MiB; the oldest files are removed first. These process-local settings may be overridden when constructing
`AnalysisResultCache`.

`refresh: true` continues to refresh the review data and also bypasses any completed-result hit. The newly
completed result replaces the entry for its resulting key. This cache is persistent across API process
restarts, but it does not yet deduplicate concurrent in-flight work.

`metadata.cache_used` keeps its original meaning: whether the review collection/preprocessing adapter reused
data for the current request. It must not be used as the completed-analysis cache flag. New metadata fields are:

| Field | Meaning |
| --- | --- |
| `analysis_cache_hit` | `true` only when this response reused a completed analysis result |
| `analysis_cache_stored` | whether the completed result was persisted successfully |
| `analysis_cache_version` | on-disk envelope format version |
| `analysis_algorithm_version` | explicit invalidation version for analysis behavior |
| `analysis_result_schema_version` | explicit invalidation version for the response schema |
| `analysis_snapshot_id` | SHA-256 fingerprint of the ordered analysis input reviews |
| `analysis_cache_key` | SHA-256 digest of all normalized key inputs |
| `analysis_cached_at_utc` | time at which this result was generated and stored |
| `analysis_cache_expires_at_utc` | time after which the entry cannot be reused |

On a hit, `analyzed_at_utc` and `analysis_cached_at_utc` remain the original result-generation times. The
request-local `cache_used`, `data_source`, `sample_mode`, and `sampling` fields are refreshed from the current
adapter response so that final-result reuse cannot turn an old review-cache flag into the current one.

```json
{
  "metadata": {
    "cache_used": true,
    "analysis_cache_hit": true,
    "analysis_cache_stored": true,
    "analysis_cache_version": 1,
    "analysis_algorithm_version": "analysis-a1-a2-a3-v2",
    "analysis_result_schema_version": "1",
    "analysis_snapshot_id": "sha256:...",
    "analysis_cache_key": "...",
    "analysis_cached_at_utc": "2026-11-29T13:00:00+00:00",
    "analysis_cache_expires_at_utc": "2026-12-29T13:00:00+00:00"
  }
}
```

각 cluster는 번호, 개수, 상위 키워드, 참고 이슈 유형, Steam 추천/비추천 비율, VADER 통계와
대표 리뷰를 포함합니다. 각 priority는 이슈 유형, 개수, 전체 대비 비율, 부정 비율, 평균 compound,
부정 강도, 점수, 대표 리뷰와 `score_basis`를 포함합니다. 언급 리뷰 수가 `metadata.config.min_priority_reviews`
(기본 3) 미만인 이슈는 `sufficient_evidence: false`이며, 점수와 관계없이 근거가 충분한 이슈 뒤에 정렬됩니다.
UI는 이 이슈를 순위에서 빼고 '근거 리뷰 부족'으로 따로 보여줍니다.

### Priority score version 2

`priority_score` uses scoring version `2.0-smoothed-ratio-severity`. Frequency and the existing
weights remain unchanged. The issue-local negative-review ratio and negative-sentiment severity are
smoothed towards the corresponding statistics of the analyzed sample:

```text
adjusted_value = (issue_review_count * raw_value + prior_strength * sample_baseline)
                 / (issue_review_count + prior_strength)
priority_score = 0.4 * frequency
               + 0.3 * adjusted_negative_review_ratio
               + 0.3 * adjusted_negative_sentiment_severity
```

The default `prior_strength` is 20. `negative_ratio` and `negative_sentiment_severity` remain raw
observed statistics for backward compatibility. `legacy_priority_score` contains the former unsmoothed
score. `legacy_rank` and `priority_rank` make before/after ordering explicit. Both ranks apply the same
policy: only sufficient-evidence, classified issues receive a rank, then score descending, review
count descending, and `issue_type` ascending. Thin-evidence and `Other / Unclassified` items remain
in the response with both rank fields set to `null`. This matches the existing UI policy that treats
unclassified complaints as reference evidence rather than an actionable ranked issue.

For semantic backward compatibility, `score_basis.negative_review_ratio` and
`score_basis.negative_sentiment_severity` retain their version-1 raw meanings. Their `raw_*` aliases
contain the same values. The values actually used by `priority_score` are explicitly named
`adjusted_negative_review_ratio` and `adjusted_negative_sentiment_severity`. The object also provides
sample baselines, `negative_review_count`, `prior_strength`, weights, and exact
`weighted_contributions`.

Each priority also includes `ranking_reason`. Its `status` is `ranked`,
`excluded_insufficient_evidence`, or `excluded_unclassified`. A ranked reason contains its assigned
rank, actual adjusted score, exact weighted contributions, largest contribution, and score differences
to adjacent ranked issues. The largest contribution explains score composition only; it is not by
itself a claim about why the issue outranked every other issue. Excluded items contain a human-readable
exclusion explanation and a null rank.

```json
{
  "issue_type": "Bugs / Crashes",
  "negative_ratio": 0.35,
  "negative_sentiment_severity": 0.20,
  "legacy_priority_score": 0.4514,
  "priority_score": 0.4494,
  "legacy_rank": 2,
  "priority_rank": 1,
  "scoring_version": "2.0-smoothed-ratio-severity",
  "sufficient_evidence": true,
  "score_basis": {
    "frequency_score": 0.717,
    "negative_review_ratio": 0.3487,
    "negative_sentiment_severity": 0.20,
    "raw_negative_review_ratio": 0.3487,
    "raw_negative_sentiment_severity": 0.20,
    "adjusted_negative_review_ratio": 0.3446,
    "adjusted_negative_sentiment_severity": 0.1973,
    "baseline_negative_review_ratio": 0.20,
    "baseline_negative_sentiment_severity": 0.10,
    "negative_review_count": 250,
    "prior_strength": 20.0,
    "weighted_contributions": {
      "frequency": 0.2868,
      "negative_ratio": 0.1034,
      "negative_severity": 0.0592
    },
    "weights": {"frequency": 0.4, "negative_ratio": 0.3, "negative_severity": 0.3}
  },
  "ranking_reason": {
    "status": "ranked",
    "rank": 1,
    "score": 0.4494,
    "leading_contribution": {"component": "frequency", "value": 0.2868},
    "weighted_contributions": {
      "frequency": 0.2868,
      "negative_ratio": 0.1034,
      "negative_severity": 0.0592
    },
    "ordering": ["adjusted_score_desc", "review_count_desc", "issue_type_asc"],
    "previous_ranked": null,
    "next_ranked": {"issue_type": "UI / Usability", "score_margin": 0.2068},
    "summary": "Ranked #1 by adjusted priority score ..."
  }
}
```

The baselines always describe the analyzed sample. In particular, a baseline near 0.5 from
`sample_mode=balanced` is an intentional sampling condition and is not the Steam population's
negative-review ratio.

### Official cluster representative label

`label_kind` and `dominant_issue_type` are the authoritative fields for displaying a cluster's
representative label. `representative_label` is the backend-resolved display value derived from those
two fields. It is `General / Non-complaint` for `general`, `Mixed / No dominant issue` for `mixed`, and
the value of `dominant_issue_type` for `issue` or `other`. `dominant_issue_type` is non-null only when
complaint reviews outnumber non-complaint reviews and one issue has both a strict majority among
complaint reviews and a unique lead over the next issue.

The existing `issue_type` field is retained for backward compatibility. It is a legacy hint inferred
only from cluster centroid keywords and may differ from the official representative label. New clients
must not use `issue_type` as the cluster title when `label_kind` is present. The cluster representative
label describes the cluster as a whole; `issue_review_counts`, `issue_review_ratios`, and review-level
`issue_types` remain multi-label and must not be interpreted as alternate cluster titles.

`positive_aspects`는 Steam 추천 여부나 VADER 감성 라벨이 아니라, 리뷰 문장에서 구체적인 대상과
긍정 표현이 함께 발견된 결과를 다중 라벨로 집계한 배열입니다. 일반적인 칭찬만 있는 리뷰에는 요소를
추정하지 않습니다. `review_ratio`의 분모는 분석한 전체 리뷰 수입니다. 한 리뷰가 여러 긍정 요소에
포함될 수 있으므로 요소별 `review_count` 또는 `review_ratio`의 합은 전체 리뷰 수 또는 100%를 넘을 수
있습니다. `positive_ratio`는 그 요소를 칭찬한 리뷰 중 Steam에서 추천한 리뷰의 비율로, 집계 이후에
참고용으로 붙이는 값이며 탐지에는 쓰이지 않습니다. 현재 `aspect_type`은 `Gameplay`, `Graphics / Visuals`,
`Sound / Music`, `Story / Narrative`, `Content / Exploration` 중 하나입니다.

각 요소의 `sufficient_evidence`는 `review_count >= metadata.config.min_priority_reviews`를 나타내는
불리언입니다(기본 기준 3건). 기준 미만이면 `false`이며 TOP 3에서 제외하고 '근거 리뷰 부족'으로
따로 보여줍니다. 이 필드와 관계없이 기존 언급 리뷰 수 내림차순, 동률이면 `aspect_type` 오름차순을 유지합니다.

```json
{
  "positive_aspects": [
    {
      "aspect_type": "Sound / Music",
      "review_count": 24,
      "review_ratio": 0.12,
      "positive_ratio": 0.92,
      "sufficient_evidence": true,
      "representative_reviews": [
        {"review_id": 123456789, "text": "The soundtrack is amazing, but combat feels repetitive."}
      ]
    }
  ]
}
```

`positive_aspects`와 `priorities`는 독립적으로 탐지됩니다. 따라서 긍정·부정이 섞인 같은 리뷰가
긍정 요소의 대표 리뷰이면서 동시에 특정 불만 유형 집계에도 포함될 수 있습니다.

균형 모드 응답의 `metadata.sampling`에는 실제 API 조건의 모집단 분포와 분석 표본 분포가 별도로
포함됩니다. `selected_ratios`의 50:50은 분석 설계이며 Steam 전체 평가 비율이 아닙니다.

## `POST /api/analysis/compare-periods`

This endpoint requests two preprocessed period DataFrames from an adapter implementing
`get_comparison_reviews()` and returns complaint-type analysis. It is intentionally separate from the
data extension's `/api/reviews/compare`, which returns collection metadata only.

Request:

```json
{
  "app_id": 620,
  "reference_date": "2026-11-01",
  "window_days": 7,
  "timezone": "Asia/Seoul",
  "language": "english",
  "limit_per_period": 1000,
  "sample_mode": "recent",
  "minimum_required_count": 30,
  "refresh": false
}
```

The date is delegated to the data adapter as a `date`. The analysis backend does not construct the
window or collect reviews. Parameter validation errors return 422. A missing period adapter returns
503. Invalid analysis input returns 422, and an incompatible adapter result returns 502.

Response excerpt:

```json
{
  "status": "complete",
  "comparison_ready": true,
  "comparable_conditions": true,
  "conditions": {
    "reference_date": "2026-11-01",
    "window_days": 7,
    "language": "english"
  },
  "before": {
    "status": "complete",
    "analysis_ready": true,
    "review_count": 1000,
    "complaint_review_count": 120,
    "complaint_review_ratio": 0.12,
    "duplicate_reviews_removed": 0,
    "minimum_required_count": 30
  },
  "after": {
    "status": "complete",
    "analysis_ready": true,
    "review_count": 800,
    "complaint_review_count": 80,
    "complaint_review_ratio": 0.10,
    "duplicate_reviews_removed": 0,
    "minimum_required_count": 30
  },
  "issue_comparisons": [
    {
      "issue_type": "Bugs / Crashes",
      "before": {
        "review_count": 50,
        "review_ratio": 0.05,
        "recommended_review_count": 10,
        "not_recommended_review_count": 40
      },
      "after": {
        "review_count": 24,
        "review_ratio": 0.03,
        "recommended_review_count": 6,
        "not_recommended_review_count": 18
      },
      "review_count_change": -26,
      "review_ratio_change": -0.02,
      "review_ratio_percentage_point_change": -2.0,
      "relative_review_ratio_change": -0.4
    }
  ],
  "limitations": [
    "Observed changes are associations between review periods and do not establish that an update caused them."
  ]
}
```

The period ratio denominator is that period's complete analyzed review count. A type found in only one
period remains in `issue_comparisons`. An existing denominator with no matches yields 0 and 0.0; an
empty period yields a null ratio. `relative_review_ratio_change` is null when the before ratio is zero.
Recommended and not-recommended complaint counts are descriptive splits and do not change complaint
detection. Multi-label reviews count once per matching type.

Clients must check `comparison_ready`, `comparable_conditions`, both period statuses, and
`limitations` before presenting a change as comparable. Collection failures, shortages, future or
partial periods, condition mismatches, and overlapping review IDs must not be displayed as ordinary
complaint decreases. The response never claims that an update caused a measured change.

## `POST /api/analyze/jobs`

This asynchronous endpoint accepts the same request body and validation rules as `POST /api/analyze` and
returns `202 Accepted` without waiting for collection or analysis to finish.

```json
{
  "app_id": 1091500,
  "limit": 1000,
  "k": 5,
  "refresh": false,
  "sample_mode": "recent"
}
```

```json
{
  "job_id": "a89f99cd1c31487e857f28c903f6647b",
  "status": "queued",
  "created_at_utc": "2026-11-29T14:00:00+00:00",
  "started_at_utc": null,
  "completed_at_utc": null,
  "conditions": {
    "request": {
      "app_id": 1091500,
      "limit": 1000,
      "k": 5,
      "refresh": false,
      "sample_mode": "recent"
    },
    "analysis_config": {
      "tfidf": {"max_features": 5000, "min_df": 1, "max_df": 0.95, "ngram_range": [1, 2]},
      "clustering": {
        "k": 5, "random_state": 42, "top_keywords": 10, "representative_reviews": 3,
        "silhouette_sample_size": 2000, "minibatch_threshold": 10000
      },
      "sentiment": {"positive_threshold": 0.05, "negative_threshold": -0.05},
      "priority_weights": {"frequency": 0.4, "negative_ratio": 0.3, "negative_severity": 0.3},
      "min_priority_reviews": 3,
      "priority_prior_strength": 20.0
    },
    "algorithm_version": "analysis-a1-a2-a3-v2",
    "result_schema_version": "1"
  },
  "analysis_cache_hit": null,
  "review_cache_used": null,
  "result": null,
  "result_size_bytes": null,
  "error": null,
  "deduplicated": false
}
```

The active-request key is a SHA-256 digest of the Pydantic-normalized request, the complete effective
`AnalysisConfig`, and the analysis/result versions. Consequently omitted defaults and identical explicit
defaults deduplicate. `refresh` is part of this key, so a refresh request does not attach to a non-refresh job.
`app_id`, `limit`, `sample_mode`, and `k` are independently distinguished. The current `/api/analyze` request
contract does not expose language or period inputs; adapter-resolved language and period/collection metadata
are included later in the final A-4-1 cache key. If those request fields are added later, they must also remain
in the normalized request key.

Lookup and registration of a `queued` or `running` request happen under one process-local lock. An identical
active request returns the existing `job_id` and `deduplicated: true`. Terminal jobs never block a new request.
Before the adapter returns, the active-request key cannot contain a review fingerprint. After collection, the
shared `AnalysisExecutionService` builds the content-aware A-4-1 cache key. This separation avoids pretending
that an unresolved input snapshot is known. A later request always reads the adapter again; changed review
content therefore cannot reuse an old completed result. The synchronous endpoint uses the same manager and
waits for the shared active job, preventing duplicate synchronous/asynchronous analysis in this process.

The default manager uses two worker threads, accepts at most 100 active jobs, and retains terminal records for
at most one hour, 1,000 records, and 64 MiB of compact UTF-8 result JSON in total. These are simultaneous limits:
expired and then oldest terminal jobs are removed until all limits are met. A removed ID returns `404`; its
persisted A-4-1 cache entry is independent and may still serve a new job. `result_size_bytes` is the compact JSON
measurement used for this budget and must not be interpreted as Python heap usage. A synchronous waiter protects
its terminal result from cleanup until the response has copied it. A full active queue returns `503`. Collection,
fingerprinting, cache I/O, and CPU analysis run in worker threads rather than on the FastAPI event loop. No
synthetic percentage or estimated progress is returned.

## `GET /api/analyze/status/{job_id}`

Returns one of `queued`, `running`, `completed`, or `failed`. Unknown and expired job IDs return `404`.

```json
{
  "job_id": "a89f99cd1c31487e857f28c903f6647b",
  "status": "completed",
  "created_at_utc": "2026-11-29T14:00:00+00:00",
  "started_at_utc": "2026-11-29T14:00:00.010000+00:00",
  "completed_at_utc": "2026-11-29T14:00:00.710000+00:00",
  "conditions": {"request": {"app_id": 1091500, "limit": 1000, "k": 5, "refresh": false, "sample_mode": "recent"}},
  "analysis_cache_hit": true,
  "review_cache_used": true,
  "result": {"game": {}, "summary": {}, "metadata": {}},
  "result_size_bytes": 86755,
  "error": null
}
```

`analysis_cache_hit` reports reuse of the completed analysis result. `review_cache_used` mirrors the result's
existing `metadata.cache_used` meaning. On failure, `result` remains null and `error` contains only a stable code
and safe generic message, for example `{"code":"internal_error","message":"The analysis job failed."}`.
Exception strings, tracebacks, API keys, and environment variables are not exposed.

State transitions are `queued -> running -> completed` or `queued/running -> failed`. A failed job releases its
active key, so retrying creates a new job. Graceful application shutdown stops accepting submissions and waits
for current work. The registry itself is in memory: after a hard stop or restart, old job IDs return `404`, while
successfully persisted A-4-1 results remain reusable by a new job. Deduplication and concurrency limits apply to
one application process only. Multiple uvicorn workers or servers have independent registries and can execute
the same request; this deployment must use one worker unless a future shared queue/lock is introduced.

Steam HTTP calls currently use a 15-second per-attempt transport timeout, at most three retries, bounded retry
delays, and a request-count budget. This is not an end-to-end Job deadline: a collection can make many bounded
requests, and CPU analysis has no safe thread cancellation point. The synchronous endpoint waits for the actual
worker completion and has no separate server-side response deadline. A client/proxy timeout does not cancel the
worker or release its active deduplication key. Graceful shutdown can therefore wait for slow work. The service
does not claim cancellation until a cooperative process/job architecture is introduced.

### UI polling and migration

The UI should submit once, store `job_id`, then poll the status endpoint at a modest fixed interval such as
500 ms to 2 s. It should stop on `completed` or `failed`, render `result` only for `completed`, handle `404` as an
expired/restarted job, and allow a retry after failure. Do not derive a progress bar from elapsed time. Disable
the button for user feedback, but rely on backend `deduplicated` behavior for correctness.

To migrate from the synchronous API, replace `POST /api/analyze` with `POST /api/analyze/jobs`, then render the
same analysis response from the terminal `result` field. Request JSON and completed result JSON are unchanged.
The original synchronous endpoint remains supported for backward compatibility.

## 2차 확장 메타데이터

기존 분석 응답의 `summary`, `sentiment`, `clustering`, `clusters`, `priorities`,
`positive_aspects`와 기존 metadata 필드를 유지한다. `summary.positive_ratio`는 표본 추천율이다.
UI는 실제 Steam 조건의 추천율을 표시할 때 `metadata.sampling.matching_population.positive_ratio`를
사용하며 객체나 비율이 null이면 미확인으로 표시한다.

| metadata 객체 | 주요 필드 |
| --- | --- |
| sampling | mode, matching_population, population_conditions, selected_counts, selected_ratios, is_population_representative, sampling_method_known, population_observed_at_utc, sample_collected_at_utc |
| data_quality | language, requested_review_count, raw_received_count, unique_collected_count, collection_duplicate_count, filter_mismatch_count, preprocessing_input_count, preprocessing_excluded_count, preprocessing_excluded_by_reason, processed_review_count, analyzed_review_count, analysis_limit_excluded_count, excluded_total_count, accounting_verified |
| review_period | requested_start_utc, requested_end_exclusive_utc, actual_start_utc, actual_end_utc |
| 실행 및 캐시 | collection_started_at_utc, collection_finished_at_utc, processed_at_utc, analyzed_at_utc, cache_age_seconds, cache_stale, cache_used, collection_status, latest_attempt, warnings |

비율은 0~1이며 통계가 없는 과거 캐시의 건수는 null이다. 표본과 모집단의 관측 시각을 구분한다.
제외 사유별 건수와 등식, 상세 Python 반환 타입은 [확장 계약](DATA_PIPELINE_EXTENSION.md)에 정의했다.

## `POST /api/reviews/compare`

데이터 준비 상태와 메타데이터를 반환하는 동기 API다.

```json
{
  "app_id": 1091500,
  "reference_date": "2026-11-01",
  "window_days": 7,
  "timezone": "Asia/Seoul",
  "language": "english",
  "limit_per_period": 100,
  "sample_mode": "recent",
  "minimum_required_count": 30,
  "refresh": false
}
```

기본값은 window_days=14, timezone=Asia/Seoul, language=english, limit_per_period=1000,
sample_mode=recent, minimum_required_count=30, refresh=false다.
window_days는 1~365, limit_per_period는 2~10000, App ID는 양의 uint32 범위다.

최상위 응답 키는 `before`, `after`, `conditions`, `status`, `comparison_ready`,
`comparable_conditions`, `warnings`다. before와 after는 각 기간의 메타데이터 dict다.
각 기간에는 sampling, data_quality, review_period와 다음 준비 상태 필드가 들어간다.

| 필드 | 타입 | 의미 |
| --- | --- | --- |
| status | str | complete / insufficient_data / partial / period_incomplete / empty / failed |
| requested_count | int | 기간당 목표 수 |
| collected_count | int 또는 null | 실제 스냅샷 원본의 고유 리뷰 ID 수 |
| processed_count | int | 비교에 반환할 유효 DataFrame의 행 수 |
| minimum_required_count | int | 프로젝트 최소 입력 정책 |
| missing_count | int | 목표까지 부족한 건수 |
| minimum_missing_count | int | 최소 정책까지 부족한 건수 |
| shortage_reason | str 또는 null | 부족·중단 사유 |
| comparison_ready | bool | 해당 기간이 최소 정책과 검증 조건을 만족하는지 여부 |
| conditions_verified | bool | 작성 시각, 언어, App ID 및 라벨 검증 결과 |
| query | object | 해당 기간의 전체 수집·정제 조건 |
| query_hash | str | 조건별 캐시 식별자 |
| requested_period_start_utc | str | 요청 시작 시각 포함 |
| requested_period_end_exclusive_utc | str | 요청 종료 시각 미포함 |

`conditions`는 App ID, 언어, sample_mode, 요청 건수, 정렬·구매·off-topic 정책,
전처리 버전 및 요청 제한, 기준일, timezone, window_days와 UTC 양쪽 경계를 포함한다.
DST로 실제 UTC 기간 길이가 다르면 equal_elapsed_duration=false다.

HTTP 200에서도 데이터 준비 상태가 failed, partial 또는 insufficient_data일 수 있다.
UI는 `comparison_ready`와 status를 함께 표시한다. 잘못된 날짜·시간대·옵션은 422,
새 기능을 지원하지 않는 어댑터는 503, 로컬 데이터 접근 오류 등은 502다.
리뷰 원문이나 전체 DataFrame은 HTTP 응답에 넣지 않는다. 시스템 팀은 Python의
`ReviewPipeline.get_comparison_reviews(...).before.frame`과 `after.frame`을 사용한다.

## `GET /api/games/details/{app_id}?refresh=false`

| 필드 | 타입 |
| --- | --- |
| app_id | int |
| name, header_image, release_date, release_date_raw | str 또는 null |
| genres | list[str] |
| coming_soon | bool 또는 null |
| store_url, source, source_url | str |
| fetched_at_utc | UTC 문자열 또는 null |
| cache_used | bool |
| cache_stale | bool 또는 null |
| metadata_status | complete / partial / unavailable |
| missing_fields | list[str] |
| error | str 또는 null |

성공한 상세 응답에는 region, response_language, cache_age_seconds와 short_description,
developers, publishers, is_free, game_type, supported_languages도 포함한다.
정확한 출시일이 없으면 release_date는 null이며 release_date_raw를 함께 표시할 수 있다.
조회 불가 게임은 HTTP 200과 metadata_status=unavailable로 반환하며, 잘못된 ID는 422다.

## `GET /api/games/popular?type=top_sellers&limit=20&refresh=false`

type은 top_sellers 또는 most_played, limit은 1~100이다.
top_sellers는 revenue, most_played는 current_concurrent_players를 기준으로 하는 글로벌 목록이다.
응답은 ranking_type, ranking_metric, ranking_scope, source, source_url, fetched_at_utc,
cache_used, cache_stale, status, error, games를 포함한다.

games 항목은 rank, app_id, name, header_image, genres, release_date, current_players,
peak_today_players, ranking_source, ranking_fetched_at_utc, details_fetched_at_utc,
metadata_status, game_type을 포함한다. 판매 목록의 접속자 수는 null이다.
순위와 상세 메타데이터 갱신 시각이 다를 수 있다.
status는 available / stale / unavailable이다. 캐시도 없는 unavailable의 games는 빈 배열이다.
기본 TTL은 판매 30분, 접속자 10분, 상세 24시간이다. UI는 source와 실제 갱신 시각을 같이 표시한다.
