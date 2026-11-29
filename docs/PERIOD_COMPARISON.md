# Period Complaint Comparison

## Scope and data ownership

The analysis module compares two already collected and preprocessed review DataFrames. It does not
calculate date windows, call Steam, cache pages, or preprocess reviews. Those responsibilities remain
with the data pipeline extension's `get_comparison_reviews()` implementation. The integration consumes
its `ComparisonReviews.before.frame`, `after.frame`, period metadata, conditions, status, readiness,
comparability flag, and warnings without copying the collection implementation.

Until that extension is merged, the module is independently testable with DataFrames and adapter test
doubles. The current default `ReviewPipeline` does not yet expose `get_comparison_reviews()`, so the
HTTP integration returns 503 rather than fabricating period data.

## Counting rules

Both periods use the existing complaint detector and multi-label issue classifier unchanged.

- A complaint is counted independently of `voted_up`; recommended reviews may contain complaints.
- Each review contributes at most once to each issue type, even if a label appears repeatedly.
- A multi-label complaint contributes once to every matching issue type.
- Duplicate non-null `review_id` values within one period are deduplicated, keeping the last row.
- An issue present in only one period is still returned with zero counts for the other period.
- The denominator is all analyzed reviews in that same period, not complaint reviews.
- A non-empty period with no matching issue returns count 0 and ratio 0 for that issue.
- An empty period has null issue ratios because no denominator exists.

For issue `i` and period `p`:

```text
issue_ratio[p, i] = issue_review_count[p, i] / analyzed_review_count[p]
count_change[i] = after_count[i] - before_count[i]
ratio_change[i] = after_ratio[i] - before_ratio[i]
percentage_point_change[i] = 100 * ratio_change[i]
relative_ratio_change[i] = ratio_change[i] / before_ratio[i]
```

`relative_ratio_change` is null when the before ratio is zero or either period has no denominator.

## Readiness and interpretation

The result is ready only when both periods meet the minimum count, their data status is usable, their
conditions are comparable, the source comparison is ready, and no cross-period review ID overlap is
found. Query comparison covers App ID, language, sampling mode, requested count, review type, purchase
type, sort, off-topic filtering, and preprocessing policy when those fields are available. The before
end boundary must equal the after start boundary when both are supplied.

Statuses such as `failed`, `partial`, `period_incomplete`, `empty`, and `insufficient_data` are
preserved. A non-ready result must not be presented as an ordinary reduction in complaints. Differences
are associations between review periods; they do not establish that an update caused the change.

## Data-pipeline integration point

The backend calls the following method when it exists:

```python
comparison = adapter.get_comparison_reviews(
    app_id=620,
    reference_date=date(2026, 11, 1),
    window_days=7,
    timezone="Asia/Seoul",
    language="english",
    limit_per_period=1000,
    sample_mode="recent",
    minimum_required_count=30,
    refresh=False,
)
```

The returned object must provide:

```text
comparison.before.frame
comparison.before.metadata
comparison.after.frame
comparison.after.metadata
comparison.conditions
comparison.status
comparison.comparison_ready
comparison.comparable_conditions
comparison.warnings
```

This matches `origin/feat/data-pipeline-extension` at the time of implementation. If that contract
changes before integration, only the adapter call and object extraction in `backend/main.py` should be
updated; the analysis module remains DataFrame-based.
