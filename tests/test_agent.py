import json

import httpx
import pytest
from fastapi.testclient import TestClient

from agent import server, solar
from agent.api_client import AnalysisAPIError, AnalysisClient
from agent.core import MAX_STEPS, ask
from agent.tools import SCHEMAS, TOOLS
from agent.verify import verify


def priority(issue, count, rank, sufficient=True):
    return {"issue_type": issue, "review_count": count, "review_ratio": count / 1000, "negative_ratio": 0.25,
            "priority_score": 0.12345, "priority_rank": rank, "legacy_rank": rank, "sufficient_evidence": sufficient,
            "representative_reviews": [{"review_id": 1, "text": "It crashes at launch"}]}


ANALYSIS = {
    "game": {"app_id": 1091500, "name": "Cyberpunk 2077"},
    "summary": {"review_count": 996, "positive_ratio": 0.9498},
    "priorities": [priority("Bugs / Crashes", 77, 1), priority("UI / Usability", 1, None, sufficient=False)],
    "warnings": [],
}


def api(request):
    if request.url.path == "/api/games/search":
        return httpx.Response(200, json={"games": [ANALYSIS["game"]]})
    if request.url.path == "/api/analyze":
        return httpx.Response(200, json=ANALYSIS)
    return httpx.Response(503, text="no adapter")


@pytest.fixture
def client():
    return AnalysisClient(transport=httpx.MockTransport(api))


def call(name, **arguments):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}]}


def say(text):
    return {"role": "assistant", "content": text}


def script(*messages):
    """A fake Solar that plays back messages and records what it was sent."""
    queue, sent = list(messages), []

    def chat(history, tools=None):
        sent.append((list(history), tools))
        return queue.pop(0)

    chat.sent = sent
    return chat


def test_schemas_match_tools():
    assert [schema["function"]["name"] for schema in SCHEMAS] == list(TOOLS)


def test_top_complaints_separates_thin_evidence(client):
    result = TOOLS["top_complaints"](client, 1091500)
    assert [item["issue_type"] for item in result["ranked"]] == ["Bugs / Crashes"]
    assert result["ranked"][0]["share_of_reviews_pct"] == 7.7
    assert [item["issue_type"] for item in result["insufficient_evidence"]] == ["UI / Usability"]


def test_issue_reviews_are_numbered(client):
    assert TOOLS["issue_reviews"](client, 1091500, "Bugs / Crashes")["reviews"] == [
        {"review_no": 1, "text": "It crashes at launch"}]


def test_unknown_issue_lists_available_types(client):
    assert "Bugs / Crashes" in TOOLS["issue_reviews"](client, 1091500, "Nope")["available"]


def test_api_failure_is_reported(client):
    with pytest.raises(AnalysisAPIError, match="503"):
        TOOLS["compare_periods"](client, 1091500, "2026-11-01")


@pytest.mark.parametrize(("answer", "unsupported"), [
    ("버그 불만은 77건이고 7.73%입니다.", []),
    ("약 7.7%입니다.", []),
    ("약 7.8%입니다.", ["7.8"]),
    ("리뷰 1,996건 중 78건입니다.", ["78"]),
    ("Cyberpunk 2077의 문제는 3가지입니다.\n1. 버그\n2. 성능", []),
    ("숫자가 없습니다.", []),
])
def test_verify_numbers(answer, unsupported):
    results = [{"name": "Cyberpunk 2077", "reviews": 1996, "count": 77, "pct": 7.73}]
    assert verify(answer, "Cyberpunk 2077?", results)["unsupported"] == unsupported


@pytest.mark.parametrize(("answer", "unsupported"), [
    ("불만이 +3.2%p 늘었습니다.", ["+3.2"]),
    ("불만이 3.2%p 늘었습니다.", ["3.2"]),
    ("불만이 -3.2%p 줄었습니다.", []),
    ("불만이 − 3.2%p 줄었습니다.", []),
    ("불만이 -3%p 줄었습니다.", []),
])
def test_verify_percentage_point_change_preserves_sign(answer, unsupported):
    results = [{"change_pct_point": -3.2}]
    assert verify(answer, "기간별 불만 변화는?", results)["unsupported"] == unsupported


@pytest.mark.parametrize(("answer", "unsupported"), [
    ("상위 3개입니다.\n1. Gameplay - 28건, 비추천 비율 53.57%", []),
    ("Gameplay는 28건으로 2위보다 적습니다.", []),
    ("Gameplay는 28건으로 5위보다 적습니다.", ["5"]),
    ("Gameplay - 74건", ["74"]),
    ("전체 비추천 비율은 98.19%입니다.", ["98.19"]),
])
def test_verify_reads_ranking_sentences(answer, unsupported):
    results = [{"recommended_pct": 98.19, "ranked": [
        {"issue_type": "Gameplay", "rank": 1, "review_count": 28, "not_recommended_pct": 53.57},
        {"issue_type": "Bugs / Crashes", "rank": 2, "review_count": 74, "not_recommended_pct": 24.32}]}]
    assert verify(answer, "", results)["unsupported"] == unsupported


def test_verify_rejects_negative_answer_for_positive_change():
    results = [{"change_pct_point": 3.2}]
    assert verify("불만이 -3.2%p 줄었습니다.", "", results)["unsupported"] == ["-3.2"]
    assert verify("불만이 +3.2%p 늘었습니다.", "", results)["passed"]


def test_verify_rounding_does_not_cross_zero():
    results = [{"change_pct_point": -0.04}]
    assert verify("불만이 +0.0%p 늘었습니다.", "", results)["unsupported"] == ["+0.0"]


def test_ask_uses_tools_and_passes(client):
    chat = script(call("search_games", query="Cyberpunk"), call("top_complaints", app_id=1091500), say("버그 77건"))
    result = ask("먼저 볼 불만은?", client, chat)
    assert [tool["name"] for tool in result["tools"]] == ["search_games", "top_complaints"]
    assert result["verification"] == {"checked": ["77"], "unsupported": [], "passed": True,
                                      "retried": False, "first_unsupported": []}


def test_ask_retries_once_when_a_number_is_unsupported(client):
    chat = script(call("top_complaints", app_id=1091500), say("버그 500건"), say("버그 77건"))
    check = ask("먼저 볼 불만은?", client, chat)["verification"]
    assert check["passed"] and check["retried"] and check["first_unsupported"] == ["500"]


def test_ask_reports_failure_after_the_retry(client):
    check = ask("불만은?", client, script(say("500건"), say("600건")))["verification"]
    assert not check["passed"] and check["unsupported"] == ["600"]


@pytest.mark.parametrize("bad", [call("delete_everything"), call("top_complaints", wrong=1),
                                 call("compare_periods", app_id=1, reference_date="2026-11-01")])
def test_bad_tool_calls_become_tool_errors(client, bad):
    chat = script(bad, say("확인하지 못했습니다."))
    ask("불만은?", client, chat)
    assert "error" in json.loads(chat.sent[1][0][-1]["content"])


def test_ask_stops_offering_tools_at_the_limit(client):
    chat = script(*[call("search_games", query="x")] * MAX_STEPS, say("끝"))
    assert ask("불만은?", client, chat)["answer"] == "끝"
    assert chat.sent[-1][1] is None


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("UPSTAGE_API_KEY", raising=False)
    with pytest.raises(solar.SolarError, match="UPSTAGE_API_KEY"):
        solar.chat([])
    response = TestClient(server.app).post("/api/ask", json={"question": "불만은?"})
    assert response.status_code == 502 and "UPSTAGE_API_KEY" in response.json()["detail"]


@pytest.mark.parametrize("answer, passed", [
    ("버그 30건(3%), 성능 7건(0.7%)", True),
    ("버그 3건", False),
    ("버그 7건", False),
    ("버그 30건, 성능 30건", False),
    ("버그 비추천 비율 40%", True),
    ("버그 언급 비율 40%", False),
    ("버그 77건", False),
    ("버그 20건", False),
    ("추천 비율 90%", True),
    ("버그 1위, 성능 2위", True),
    ("버그 2위", False),
])
def test_metric_and_issue_scope(answer, passed):
    data = {"analyzed_reviews": 1000, "recommended_pct": 90,
            "ranked": [
                {"issue_type": "Bugs / Crashes", "review_count": 30, "share_of_reviews_pct": 3,
                 "not_recommended_pct": 40, "rank": 1},
                {"issue_type": "Performance / Optimization", "review_count": 7,
                 "share_of_reviews_pct": 0.7, "rank": 2}],
            "warnings": ["20건 제외"]}
    assert verify(answer, "버그가 77건인가요?", [data])["passed"] is passed


@pytest.mark.parametrize("answer, passed", [
    ("버그 +3.2%p 증가", False),
    ("버그 -3.2%p 증가", False),
    ("버그 -3.2%p 상승", False),
    ("버그 3.2%p 감소", True),
    ("버그 3.2퍼센트포인트 하락", True),
    ("버그 -3.2%p 줄었습니다. 성능 +3.2%p 늘었습니다.", True),
    ("버그 +3.2%p 감소", False),
    ("버그 이전 3.2%, 이후 0%", True),
    ("버그 이후 3.2%", False),
    ("성능 +3.2%p 하락", False),
])
def test_direction_and_period_scope(answer, passed):
    changes = [{"issue_type": "Bugs / Crashes", "before_pct": 3.2, "after_pct": 0, "change_pct_point": -3.2},
               {"issue_type": "Performance / Optimization", "change_pct_point": 3.2}]
    assert verify(answer, "", [{"largest_changes": changes}])["passed"] is passed


def test_question_alone_never_verifies_a_claim():
    assert not verify("77건입니다.", "77건인가요?", [])["passed"]


def test_question_value_triggers_retry_against_actual_count(client):
    chat = script(call("top_complaints", app_id=1091500), say("버그 10건"), say("버그 77건"))
    result = ask("버그가 10건인가요?", client, chat)
    assert result["verification"]["first_unsupported"] == ["10"]
    assert result["verification"]["passed"]


@pytest.mark.parametrize("answer, passed", [
    ("상승폭은 -3.2%p", False),
    ("하락폭은 3.2%p", True),
    ("불만이 3.2%p 상승했습니다.", False),
    ("불만이 3.2%p 줄었습니다.", True),
    ("불만이 3.2%p 증가했습니다.", False),
])
def test_direction_words_around_the_change(answer, passed):
    result = {"before_pct": 3.2, "after_pct": 0, "change_pct_point": -3.2}
    assert verify(answer, "", [result])["passed"] is passed


def test_no_numbers_from_reviews_or_errors():
    rows = [{"reviews": [{"review_no": 1, "text": "77 crashes"}]}, {"error": "HTTP 503"}]
    assert verify("버그 77건, 성능 503건", "", rows)["unsupported"] == ["77", "503"]


@pytest.mark.parametrize("answer, passed", [
    ("전체 리뷰 28건", False),
    ("분석한 리뷰 수는 28건입니다.", False),
    ("분석한 리뷰 수는 995건입니다.", True),
    ("전체 리뷰 건수: 28건", False),
    ("전체 리뷰 건수: 995건", True),
    ("Gameplay 28건, 총 리뷰 수는 995건입니다.", True),
    ("Gameplay 28건, 총 리뷰 수는 28건입니다.", False),
    ("전체 리뷰 수: 28", False),
    ("전체 리뷰 수: 995", True),
    ("전체 비추천 비율 53.57%", False),
    ("전체 비추천 비율 5.02%", True),
    ("Gameplay 28건, 전체 리뷰 995건", True),
    ("Gameplay 총 28건", True),
    ("1위 버그 74건", False),
    ("1위 Gameplay, 2위 버그", True),
    ("1위 Gameplay, 2위 Gameplay", False),
])
def test_verify_overall_metrics_and_leading_ranks(answer, passed):
    result = {"analyzed_reviews": 995, "overall_not_recommended_pct": 5.02, "ranked": [
        {"issue_type": "Gameplay", "rank": 1, "review_count": 28, "not_recommended_pct": 53.57},
        {"issue_type": "Bugs / Crashes", "rank": 2, "review_count": 74}]}
    assert verify(answer, "", [result])["passed"] is passed


def test_explicit_review_totals_respect_period():
    result = {"analyzed_reviews": 995, "before": {"review_count": 70}, "after": {"review_count": 80}}
    assert verify("이전 전체 리뷰 수는 70건, 이후 전체 리뷰 수는 80건", "", [result])["passed"]
    assert verify("이전 전체 리뷰 수는 995건", "", [result])["unsupported"] == ["995"]
