from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from src.analysis.exceptions import InputValidationError
from src.analysis.period_comparison import compare_period_complaints


def _frame(rows):
    return pd.DataFrame([
        {"review_id": review_id, "review_text": text, "review_clean": text.lower(), "voted_up": voted}
        for review_id, text, voted in rows
    ], columns=["review_id", "review_text", "review_clean", "voted_up"]).astype({"voted_up": bool})


def _metadata(status="complete", *, start=None, end=None, minimum=1, query=None, ready=True):
    return {
        "status": status,
        "comparison_ready": ready,
        "conditions_verified": True,
        "minimum_required_count": minimum,
        "requested_period_start_utc": start,
        "requested_period_end_exclusive_utc": end,
        "query": query or {"language": "english", "sample_mode": "recent", "requested_count": 100},
    }


def _by_issue(result):
    return {item["issue_type"]: item for item in result["issue_comparisons"]}


def test_period_comparison_uses_each_period_denominator_and_recommendation_counts():
    before = _frame([
        (1, "The game crashes constantly", False),
        (2, "Great game but it crashes on launch", True),
        (3, "Low FPS and terrible performance", False),
        (4, "Great game", True),
    ])
    after = _frame([
        (5, "The inventory UI is confusing", True),
        (6, "Bad performance and low FPS", False),
    ])
    result = compare_period_complaints(before, after, minimum_required_count=1)
    issues = _by_issue(result)

    assert result["before"]["review_count"] == 4
    assert result["after"]["review_count"] == 2
    assert result["before"]["complaint_review_count"] == 3
    assert issues["Bugs / Crashes"]["before"] == {
        "review_count": 2, "review_ratio": 0.5,
        "recommended_review_count": 1, "not_recommended_review_count": 1,
    }
    assert issues["Bugs / Crashes"]["after"]["review_count"] == 0
    assert issues["UI / Usability"]["before"]["review_count"] == 0
    assert issues["UI / Usability"]["after"]["recommended_review_count"] == 1


def test_multilabel_review_counts_once_per_issue():
    before = _frame([(1, "Crash and low FPS performance", False)])
    result = compare_period_complaints(before, _frame([]), minimum_required_count=1)
    issues = _by_issue(result)

    assert issues["Bugs / Crashes"]["before"]["review_count"] == 1
    assert issues["Performance / Optimization"]["before"]["review_count"] == 1


def test_new_and_disappearing_issues_include_zero_values_and_changes():
    before = _frame([(1, "The game crashes constantly", False)])
    after = _frame([(2, "The inventory menu is confusing", False), (3, "Great game", True)])
    issues = _by_issue(compare_period_complaints(before, after, minimum_required_count=1))

    bugs = issues["Bugs / Crashes"]
    ui = issues["UI / Usability"]
    assert bugs["review_count_change"] == -1
    assert bugs["review_ratio_percentage_point_change"] == pytest.approx(-100.0)
    assert bugs["relative_review_ratio_change"] == pytest.approx(-1.0)
    assert ui["review_count_change"] == 1
    assert ui["review_ratio_percentage_point_change"] == pytest.approx(50.0)
    assert ui["relative_review_ratio_change"] is None


def test_period_without_complaints_and_empty_period_are_distinct():
    no_complaints = _frame([(1, "Great story and beautiful world", True)])
    empty = _frame([])
    no_issue_result = compare_period_complaints(no_complaints, no_complaints, minimum_required_count=1)
    empty_result = compare_period_complaints(empty, no_complaints, minimum_required_count=1)

    assert no_issue_result["issue_comparisons"] == []
    assert no_issue_result["before"]["complaint_review_count"] == 0
    assert no_issue_result["before"]["complaint_review_ratio"] == 0.0
    assert empty_result["before"]["complaint_review_ratio"] is None
    assert empty_result["comparison_ready"] is False
    assert empty_result["status"] == "insufficient_data"


def test_insufficient_and_failed_periods_are_not_reported_as_normal_decreases():
    before = _frame([(1, "The game crashes", False), (2, "Great game", True)])
    after = _frame([])
    result = compare_period_complaints(
        before, after,
        before_metadata=_metadata("insufficient_data", minimum=30, ready=False),
        after_metadata=_metadata("failed", minimum=30, ready=False),
        source_status="partial", source_comparison_ready=False,
        minimum_required_count=30,
    )

    assert result["comparison_ready"] is False
    assert result["status"] == "partial"
    assert any("must not be interpreted" in warning for warning in result["limitations"])


def test_duplicate_review_id_is_counted_once_within_period():
    before = _frame([
        (1, "The game crashes", False),
        (1, "The game crashes and freezes", False),
        (2, "Great game", True),
    ])
    result = compare_period_complaints(before, _frame([(3, "Great game", True)]), minimum_required_count=1)

    assert result["before"]["review_count"] == 2
    assert result["before"]["duplicate_reviews_removed"] == 1
    assert _by_issue(result)["Bugs / Crashes"]["before"]["review_count"] == 1


def test_condition_boundary_mismatch_and_cross_period_duplicate_disable_comparison():
    before = _frame([(1, "The game crashes", False)])
    after = _frame([(1, "Bad performance", False)])
    before_meta = _metadata(
        start="2026-10-01T00:00:00+00:00", end="2026-10-08T00:00:00+00:00",
        query={"language": "english", "sample_mode": "recent", "requested_count": 100},
    )
    after_meta = _metadata(
        start="2026-10-09T00:00:00+00:00", end="2026-10-20T00:00:00+00:00",
        query={"language": "english", "sample_mode": "balanced", "requested_count": 100},
    )
    result = compare_period_complaints(
        before, after, before_metadata=before_meta, after_metadata=after_meta,
        source_comparison_ready=True, source_comparable_conditions=True,
        minimum_required_count=1,
    )

    assert result["comparable_conditions"] is False
    assert result["comparison_ready"] is False
    assert result["status"] == "partial"
    assert any("sample_mode" in warning for warning in result["limitations"])
    assert any("boundary" in warning for warning in result["limitations"])
    assert any("durations" in warning for warning in result["limitations"])
    assert any("review IDs" in warning for warning in result["limitations"])


def test_invalid_period_frame_is_rejected():
    with pytest.raises(InputValidationError, match="columns missing"):
        compare_period_complaints(pd.DataFrame(), _frame([]))


class ComparisonAdapter:
    def __init__(self, before, after):
        metadata_before = _metadata(
            start="2026-10-24T15:00:00+00:00", end="2026-10-31T15:00:00+00:00",
        )
        metadata_after = _metadata(
            start="2026-10-31T15:00:00+00:00", end="2026-11-07T15:00:00+00:00",
        )
        self.result = SimpleNamespace(
            before=SimpleNamespace(frame=before, metadata=metadata_before),
            after=SimpleNamespace(frame=after, metadata=metadata_after),
            conditions={"reference_date": "2026-11-01", "window_days": 7, "language": "english"},
            status="complete", comparison_ready=True, comparable_conditions=True, warnings=[],
        )
        self.options = None

    def get_comparison_reviews(self, **options):
        self.options = options
        return self.result


def test_period_analysis_api_consumes_data_extension_contract():
    adapter = ComparisonAdapter(
        _frame([(1, "The game crashes", False)]),
        _frame([(2, "The inventory UI is confusing", True)]),
    )
    with TestClient(create_app(adapter)) as client:
        response = client.post("/api/analysis/compare-periods", json={
            "app_id": 620, "reference_date": "2026-11-01", "window_days": 7,
            "limit_per_period": 100, "minimum_required_count": 1,
        })

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["comparison_ready"] is True
    assert {item["issue_type"] for item in payload["issue_comparisons"]} == {
        "Bugs / Crashes", "UI / Usability",
    }
    assert adapter.options["reference_date"].isoformat() == "2026-11-01"
    assert adapter.options["minimum_required_count"] == 1


def test_period_analysis_api_requires_extension_adapter():
    class BasicAdapter:
        pass

    with TestClient(create_app(BasicAdapter())) as client:
        response = client.post("/api/analysis/compare-periods", json={
            "app_id": 620, "reference_date": "2026-11-01",
        })

    assert response.status_code == 503
    assert "get_comparison_reviews" in response.json()["detail"]
