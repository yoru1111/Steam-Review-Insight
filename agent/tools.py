"""Read-only tools that Solar can call. Each returns a small dict built from the analysis API."""

import textwrap

from .api_client import AnalysisClient


def _pct(ratio):
    return None if ratio is None else round(ratio * 100, 2)


def search_games(client: AnalysisClient, query: str) -> dict:
    return {"games": client.search_games(query)["games"][:5]}


def top_complaints(client: AnalysisClient, app_id: int) -> dict:
    result = client.analyze(app_id)

    def brief(item):
        return {
            "issue_type": item["issue_type"],
            "review_count": item["review_count"],
            "share_of_reviews_pct": _pct(item["review_ratio"]),
            "not_recommended_pct": _pct(item["negative_ratio"]),
        }

    ranked = [item for item in result["priorities"] if item["priority_rank"] is not None]
    return {
        "game": result["game"],
        "sample": "가장 최근 영어 리뷰",
        "analyzed_reviews": result["summary"]["review_count"],
        "recommended_pct": _pct(result["summary"]["positive_ratio"]),
        "overall_not_recommended_pct": _pct(result["summary"].get("negative_ratio")),
        "ranked": [
            {"rank": item["priority_rank"], "priority_score": round(item["priority_score"], 4),
             "rank_before_smoothing": item["legacy_rank"], **brief(item)}
            for item in ranked[:5]
        ],
        "insufficient_evidence": [brief(i) for i in result["priorities"] if not i["sufficient_evidence"]],
        "warnings": result["warnings"],
    }


def issue_reviews(client: AnalysisClient, app_id: int, issue_type: str) -> dict:
    priorities = client.analyze(app_id)["priorities"]
    for item in priorities:
        if item["issue_type"] == issue_type:
            return {
                "issue_type": issue_type,
                "review_count": item["review_count"],
                # Numbered so the model does not split one long review into two.
                "reviews": [{"review_no": number, "text": textwrap.shorten(review["text"], 600, placeholder=" ...")}
                            for number, review in enumerate(item["representative_reviews"], 1)],
            }
    return {"error": "이 유형은 결과에 없습니다.", "available": [item["issue_type"] for item in priorities]}


def compare_periods(client: AnalysisClient, app_id: int, reference_date: str, window_days: int = 14) -> dict:
    result = client.compare_periods(app_id, reference_date, window_days)

    def period(name):
        side = result[name]
        return {"status": side["status"], "review_count": side["review_count"],
                "complaint_pct": _pct(side["complaint_review_ratio"])}

    changes = sorted(result["issue_comparisons"], key=lambda i: -abs(i["review_ratio_change"] or 0))
    return {
        "reference_date": reference_date,
        "window_days": window_days,
        "comparison_ready": result["comparison_ready"],
        "before": period("before"),
        "after": period("after"),
        "largest_changes": [
            {"issue_type": item["issue_type"],
             "before_count": item["before"]["review_count"], "before_pct": _pct(item["before"]["review_ratio"]),
             "after_count": item["after"]["review_count"], "after_pct": _pct(item["after"]["review_ratio"]),
             "change_pct_point": _pct(item["review_ratio_change"])}
            for item in changes[:5]
        ],
        "limitations": result["limitations"],
    }


TOOLS = {
    "search_games": search_games,
    "top_complaints": top_complaints,
    "issue_reviews": issue_reviews,
    "compare_periods": compare_periods,
}


def _schema(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required,
                       "additionalProperties": False},
    }}


_APP_ID = {"type": "integer", "description": "search_games로 확인한 Steam App ID"}

SCHEMAS = [
    _schema("search_games", "게임 이름(영어)으로 Steam App ID를 찾는다.",
            {"query": {"type": "string", "description": "영어 게임 이름"}}, ["query"]),
    _schema("top_complaints", "게임의 최신 리뷰를 분석해 먼저 살펴볼 불만 순위와 건수, 비율을 돌려준다.",
            {"app_id": _APP_ID}, ["app_id"]),
    _schema("issue_reviews", "특정 불만 유형에 속한 실제 리뷰 원문을 최대 3건 돌려준다.",
            {"app_id": _APP_ID,
             "issue_type": {"type": "string", "description": "top_complaints가 돌려준 issue_type 그대로"}},
            ["app_id", "issue_type"]),
    _schema("compare_periods", "기준 날짜 전후 같은 길이의 기간에서 불만 비율이 어떻게 달라졌는지 비교한다.",
            {"app_id": _APP_ID,
             "reference_date": {"type": "string", "description": "YYYY-MM-DD"},
             "window_days": {"type": "integer", "description": "전후 각각의 일수. 기본 14"}},
            ["app_id", "reference_date"]),
]
