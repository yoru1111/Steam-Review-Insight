from typing import Any

import pandas as pd

from .config import PriorityWeights
from .issue_detection import group_by_issue

SCORING_VERSION = "2.0-smoothed-ratio-severity"


def calculate_priorities(df: pd.DataFrame, weights: PriorityWeights | None = None,
                         representative_count: int = 3, min_reviews: int = 3,
                         prior_strength: float = 20.0) -> list[dict[str, Any]]:
    weights = weights or PriorityWeights()
    weights.validate()
    if prior_strength <= 0:
        raise ValueError("prior_strength must be positive")
    total = len(df)
    baseline_negative_ratio = float((~df["voted_up"].astype(bool)).mean())
    baseline_negative_severity = float((-df["sentiment_score"].clip(upper=0)).mean())
    priorities = []
    for issue, positions in group_by_issue(df).items():
        group = df.iloc[positions]
        count = len(group)
        frequency = count / total  # multi-label: issue counts can sum to more than total
        negative_ratio = float((~group["voted_up"].astype(bool)).mean())
        negative_severity = float((-group["sentiment_score"].clip(upper=0)).mean())
        negative_count = int((~group["voted_up"].astype(bool)).sum())
        adjusted_negative_ratio = float(
            (negative_count + prior_strength * baseline_negative_ratio) / (count + prior_strength)
        )
        adjusted_negative_severity = float(
            (count * negative_severity + prior_strength * baseline_negative_severity) / (count + prior_strength)
        )
        legacy_score = _score(frequency, negative_ratio, negative_severity, weights)
        contributions = {
            "frequency": float(weights.frequency * frequency),
            "negative_ratio": float(weights.negative_ratio * adjusted_negative_ratio),
            "negative_severity": float(weights.negative_severity * adjusted_negative_severity),
        }
        score = sum(contributions.values())
        worst = group.sort_values("sentiment_score").head(representative_count)
        examples = [{"review_id": _native(row.get("review_id")), "text": str(row["review_text"])} for _, row in worst.iterrows()]
        priorities.append({
            "issue_type": issue, "review_count": int(count), "review_ratio": float(frequency),
            "negative_ratio": negative_ratio, "average_sentiment_score": float(group["sentiment_score"].mean()),
            "negative_sentiment_severity": negative_severity, "priority_score": float(min(1.0, max(0.0, score))),
            "legacy_priority_score": float(min(1.0, max(0.0, legacy_score))),
            "scoring_version": SCORING_VERSION,
            "sufficient_evidence": bool(count >= min_reviews),
            "representative_reviews": examples,
            "score_basis": {"scoring_version": SCORING_VERSION, "frequency_score": float(frequency),
                            # Preserve the v1 meaning of these fields for existing consumers.
                            "negative_review_ratio": negative_ratio,
                            "negative_sentiment_severity": negative_severity,
                            "raw_negative_review_ratio": negative_ratio,
                            "raw_negative_sentiment_severity": negative_severity,
                            "adjusted_negative_review_ratio": adjusted_negative_ratio,
                            "adjusted_negative_sentiment_severity": adjusted_negative_severity,
                            "baseline_negative_review_ratio": baseline_negative_ratio,
                            "baseline_negative_sentiment_severity": baseline_negative_severity,
                            "negative_review_count": negative_count,
                            "prior_strength": float(prior_strength),
                            "weighted_contributions": contributions,
                            "weights": {"frequency": weights.frequency, "negative_ratio": weights.negative_ratio,
                                        "negative_severity": weights.negative_severity}},
        })
    # Thin-evidence issues remain visible but always rank after well-supported issues. Explicit
    # count and name tie-breakers make ordering reproducible across multi-label group insertion order.
    legacy_order = sorted(priorities, key=lambda item: _rank_key(item, "legacy_priority_score"))
    _assign_evidence_ranks(legacy_order, "legacy_rank")
    ordered = sorted(priorities, key=lambda item: _rank_key(item, "priority_score"))
    _assign_evidence_ranks(ordered, "priority_rank")
    _add_ranking_reasons(ordered)
    return ordered


def _score(frequency: float, negative_ratio: float, negative_severity: float,
           weights: PriorityWeights) -> float:
    return (weights.frequency * frequency + weights.negative_ratio * negative_ratio
            + weights.negative_severity * negative_severity)


def _rank_key(item: dict[str, Any], score_field: str) -> tuple[Any, ...]:
    is_other = item["issue_type"] == "Other / Unclassified"
    if item["sufficient_evidence"]:
        group = 1 if is_other else 0
    else:
        group = 3 if is_other else 2
    return (group, -item[score_field], -item["review_count"], item["issue_type"])


def _assign_evidence_ranks(items: list[dict[str, Any]], field: str) -> None:
    rank = 0
    for item in items:
        if item["sufficient_evidence"] and item["issue_type"] != "Other / Unclassified":
            rank += 1
            item[field] = rank
        else:
            item[field] = None


def _add_ranking_reasons(items: list[dict[str, Any]]) -> None:
    ranked = [item for item in items if item["priority_rank"] is not None]
    for item in items:
        contributions = item["score_basis"]["weighted_contributions"]
        leading_component = max(contributions, key=lambda name: (contributions[name], name))
        reason: dict[str, Any] = {
            "status": "ranked",
            "summary": "",
            "score": item["priority_score"],
            "rank": item["priority_rank"],
            "leading_contribution": {
                "component": leading_component,
                "value": contributions[leading_component],
            },
            "weighted_contributions": contributions.copy(),
            "ordering": ["adjusted_score_desc", "review_count_desc", "issue_type_asc"],
            "previous_ranked": None,
            "next_ranked": None,
        }
        if not item["sufficient_evidence"]:
            reason["status"] = "excluded_insufficient_evidence"
            reason["summary"] = (
                f"Excluded from ranking because {item['review_count']} reviews are below the minimum evidence threshold."
            )
        elif item["issue_type"] == "Other / Unclassified":
            reason["status"] = "excluded_unclassified"
            reason["summary"] = "Excluded from ranking because the complaint has no actionable classified issue type."
        else:
            index = item["priority_rank"] - 1
            if index > 0:
                previous = ranked[index - 1]
                reason["previous_ranked"] = {
                    "issue_type": previous["issue_type"],
                    "score_margin": item["priority_score"] - previous["priority_score"],
                }
            if index + 1 < len(ranked):
                following = ranked[index + 1]
                reason["next_ranked"] = {
                    "issue_type": following["issue_type"],
                    "score_margin": item["priority_score"] - following["priority_score"],
                }
            comparison = ""
            if reason["next_ranked"] is not None:
                comparison = (
                    f"; score margin to the next ranked issue is {reason['next_ranked']['score_margin']:.6f}"
                )
            reason["summary"] = (
                f"Ranked #{item['priority_rank']} by adjusted priority score {item['priority_score']:.6f}{comparison}. "
                f"The largest weighted component is {leading_component} ({contributions[leading_component]:.6f}); "
                "this component describes score composition, not the rank by itself."
            )
        item["ranking_reason"] = reason


def _native(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else value
