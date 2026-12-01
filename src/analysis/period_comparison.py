"""Complaint-type comparison for two already collected and preprocessed periods."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

import pandas as pd

from .exceptions import InputValidationError
from .issue_detection import add_issue_types

REQUIRED_COLUMNS = {"review_clean", "voted_up"}
COMPARABLE_QUERY_FIELDS = {
    "app_id", "language", "sample_mode", "requested_count", "review_type",
    "purchase_type", "sort", "off_topic_filter", "preprocessing_policy_version",
}


def compare_period_complaints(
    before: pd.DataFrame,
    after: pd.DataFrame,
    *,
    before_metadata: dict[str, Any] | None = None,
    after_metadata: dict[str, Any] | None = None,
    conditions: dict[str, Any] | None = None,
    source_status: str | None = None,
    source_comparison_ready: bool | None = None,
    source_comparable_conditions: bool | None = None,
    source_warnings: list[str] | None = None,
    minimum_required_count: int = 30,
) -> dict[str, Any]:
    """Compare complaint labels without collecting data or changing classifier rules."""
    if type(minimum_required_count) is not int or minimum_required_count < 1:
        raise InputValidationError("minimum_required_count must be a positive integer")
    before_metadata = before_metadata or {}
    after_metadata = after_metadata or {}
    before_working, before_duplicates = _prepare_period(before, "before")
    after_working, after_duplicates = _prepare_period(after, "after")
    before_summary = _summarize_period(
        before_working, before_metadata, before_duplicates, minimum_required_count
    )
    after_summary = _summarize_period(
        after_working, after_metadata, after_duplicates, minimum_required_count
    )

    comparable, limitations = _comparison_limitations(
        before_working, after_working, before_metadata, after_metadata,
        source_comparable_conditions, source_warnings or [],
    )
    periods_ready = before_summary["analysis_ready"] and after_summary["analysis_ready"]
    source_ready = True if source_comparison_ready is None else source_comparison_ready
    comparison_ready = bool(periods_ready and comparable and source_ready)
    status = _comparison_status(
        source_status, before_summary["status"], after_summary["status"], comparison_ready
    )
    if not comparison_ready:
        limitations.append(
            "A non-ready comparison must not be interpreted as a normal decrease in complaints."
        )
    limitations.append(
        "Observed changes are associations between review periods and do not establish that an update caused them."
    )

    before_issues = before_summary.pop("_issues")
    after_issues = after_summary.pop("_issues")
    issues = sorted(before_issues.keys() | after_issues.keys())
    comparisons = [
        _compare_issue(issue, before_issues.get(issue), after_issues.get(issue),
                       len(before_working), len(after_working))
        for issue in issues
    ]
    comparisons.sort(key=lambda item: (
        -item["after"]["review_count"], -item["before"]["review_count"], item["issue_type"]
    ))
    return {
        "status": status,
        "comparison_ready": comparison_ready,
        "comparable_conditions": comparable,
        "conditions": conditions or {},
        "before": before_summary,
        "after": after_summary,
        "issue_comparisons": comparisons,
        "limitations": _unique(limitations),
        "counting_policy": {
            "ratio_denominator": "all analyzed reviews in the same period",
            "multilabel": "one count per review per issue type",
            "recommendation_independent": True,
            "relative_change_when_before_zero": None,
        },
    }


def _prepare_period(frame: pd.DataFrame, name: str) -> tuple[pd.DataFrame, int]:
    if not isinstance(frame, pd.DataFrame):
        raise InputValidationError(f"{name} must be a pandas DataFrame")
    missing = sorted(REQUIRED_COLUMNS - set(frame.columns))
    if missing:
        raise InputValidationError(f"{name} columns missing: {', '.join(missing)}")
    if not pd.api.types.is_bool_dtype(frame["voted_up"]):
        raise InputValidationError(f"{name}.voted_up must be a boolean column")
    working = frame.reset_index(drop=True).copy()
    duplicates = 0
    if "review_id" in working.columns:
        present = working["review_id"].notna()
        duplicates = int(working.loc[present, "review_id"].duplicated(keep="last").sum())
        if duplicates:
            with_id = working.loc[present].drop_duplicates("review_id", keep="last")
            working = pd.concat([working.loc[~present], with_id], ignore_index=True)
    return add_issue_types(working), duplicates


def _summarize_period(frame: pd.DataFrame, metadata: dict[str, Any], duplicates: int,
                      minimum_required_count: int) -> dict[str, Any]:
    issues = _issue_map(frame)
    review_count = len(frame)
    complaint_count = int(frame["is_complaint"].astype(bool).sum()) if review_count else 0
    status = str(metadata.get("status") or ("empty" if not review_count else
                                             "insufficient_data" if review_count < minimum_required_count else "complete"))
    conditions_verified = bool(metadata.get("conditions_verified", True))
    ready = bool(review_count >= minimum_required_count and conditions_verified
                 and status not in {"failed", "partial", "period_incomplete", "empty"})
    if "comparison_ready" in metadata:
        ready = ready and bool(metadata["comparison_ready"])
    return {
        "status": status,
        "analysis_ready": ready,
        "review_count": review_count,
        "complaint_review_count": complaint_count,
        "complaint_review_ratio": complaint_count / review_count if review_count else None,
        "duplicate_reviews_removed": duplicates,
        "minimum_required_count": int(metadata.get("minimum_required_count", minimum_required_count)),
        "shortage_reason": metadata.get("shortage_reason"),
        "requested_period_start_utc": metadata.get("requested_period_start_utc"),
        "requested_period_end_exclusive_utc": metadata.get("requested_period_end_exclusive_utc"),
        "sampling": metadata.get("sampling"),
        "data_quality": metadata.get("data_quality"),
        "_issues": issues,
    }


def _issue_map(frame: pd.DataFrame) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter[str]] = {}
    if frame.empty:
        return counts
    for _, row in frame.loc[frame["is_complaint"].astype(bool)].iterrows():
        for issue in set(row["issue_types"]):
            bucket = counts.setdefault(issue, Counter())
            bucket["review_count"] += 1
            bucket["recommended_count" if bool(row["voted_up"]) else "not_recommended_count"] += 1
    return {issue: dict(values) for issue, values in counts.items()}


def _period_issue(values: dict[str, int] | None, total: int) -> dict[str, Any]:
    values = values or {}
    count = int(values.get("review_count", 0))
    return {
        "review_count": count,
        "review_ratio": count / total if total else None,
        "recommended_review_count": int(values.get("recommended_count", 0)),
        "not_recommended_review_count": int(values.get("not_recommended_count", 0)),
    }


def _compare_issue(issue: str, before_values: dict[str, int] | None,
                   after_values: dict[str, int] | None, before_total: int,
                   after_total: int) -> dict[str, Any]:
    before = _period_issue(before_values, before_total)
    after = _period_issue(after_values, after_total)
    before_ratio, after_ratio = before["review_ratio"], after["review_ratio"]
    ratio_change = (after_ratio - before_ratio) if before_ratio is not None and after_ratio is not None else None
    relative_change = (ratio_change / before_ratio
                       if ratio_change is not None and before_ratio and before_ratio > 0 else None)
    return {
        "issue_type": issue,
        "before": before,
        "after": after,
        "review_count_change": after["review_count"] - before["review_count"],
        "review_ratio_change": ratio_change,
        "review_ratio_percentage_point_change": ratio_change * 100 if ratio_change is not None else None,
        "relative_review_ratio_change": relative_change,
    }


def _comparison_limitations(before: pd.DataFrame, after: pd.DataFrame,
                            before_metadata: dict[str, Any], after_metadata: dict[str, Any],
                            source_comparable: bool | None, source_warnings: list[str]) -> tuple[bool, list[str]]:
    limitations = list(source_warnings)
    comparable = True if source_comparable is None else bool(source_comparable)
    if source_comparable is False:
        limitations.append("The period data source marked the collection conditions as non-comparable.")
    before_query, after_query = before_metadata.get("query") or {}, after_metadata.get("query") or {}
    mismatches = sorted(field for field in COMPARABLE_QUERY_FIELDS
                        if field in before_query and field in after_query
                        and before_query[field] != after_query[field])
    if mismatches:
        comparable = False
        limitations.append(f"Period collection conditions differ: {', '.join(mismatches)}.")
    before_end = before_metadata.get("requested_period_end_exclusive_utc")
    after_start = after_metadata.get("requested_period_start_utc")
    if before_end and after_start and before_end != after_start:
        comparable = False
        limitations.append("The before-period end does not match the after-period start boundary.")
    before_start = before_metadata.get("requested_period_start_utc")
    after_end = after_metadata.get("requested_period_end_exclusive_utc")
    if before_start and before_end and after_start and after_end:
        try:
            before_duration = _timestamp(before_end) - _timestamp(before_start)
            after_duration = _timestamp(after_end) - _timestamp(after_start)
            if before_duration != after_duration:
                comparable = False
                limitations.append("The before and after periods have different elapsed durations.")
        except (TypeError, ValueError):
            comparable = False
            limitations.append("Period boundaries are not valid ISO-8601 timestamps.")
    if "review_id" in before.columns and "review_id" in after.columns:
        overlap = set(before["review_id"].dropna()) & set(after["review_id"].dropna())
        if overlap:
            comparable = False
            limitations.append(f"{len(overlap)} review IDs occur in both periods.")
    return comparable, limitations


def _comparison_status(source_status: str | None, before_status: str, after_status: str,
                       ready: bool) -> str:
    if source_status and source_status != "complete":
        return source_status
    if ready:
        return "complete"
    statuses = {before_status, after_status}
    if "period_incomplete" in statuses:
        return "period_incomplete"
    if statuses == {"failed"}:
        return "failed"
    if "failed" in statuses or "partial" in statuses:
        return "partial"
    if statuses == {"complete"}:
        return "partial"
    if statuses == {"empty"}:
        return "empty"
    return "insufficient_data"


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
