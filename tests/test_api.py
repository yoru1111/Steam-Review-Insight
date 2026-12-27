from fastapi.testclient import TestClient

from backend.data_adapter import UnavailableDataAdapter, create_default_adapter
from backend.main import app, create_app
from src.data_pipeline import ReviewPipeline


class EmptyCatalog:
    def games(self):
        return {}


class MockAdapter:
    def __init__(self, frame):
        self.frame = frame

    def search_games(self, query):
        return [{"app_id": 999, "name": "Fixture Game"}]

    def get_reviews(self, app_id, limit, refresh, sample_mode="recent"):
        return self.frame.head(limit), {"game_name": "Fixture Game", "cache_used": not refresh,
                                        "data_source": "mock", "sample_mode": sample_mode,
                                        "sampling": ({"mode": "balanced", "is_population_representative": False}
                                                     if sample_mode == "balanced" else None)}


def test_health():
    with TestClient(create_app()) as client:
        assert client.get("/api/health").json()["status"] == "ok"


def test_search_and_analyze(reviews_df):
    with TestClient(create_app(MockAdapter(reviews_df))) as client:
        assert client.get("/api/games/search", params={"query": "fixture"}).status_code == 200
        response = client.post("/api/analyze", json={"app_id": 999, "limit": 12, "k": 4, "refresh": False})
        assert response.status_code == 200, response.text
        assert response.json()["metadata"]["cache_used"] is True
        assert isinstance(response.json()["positive_aspects"], list)
        cluster = response.json()["clusters"][0]
        assert {"issue_type", "label_kind", "dominant_issue_type", "representative_label"} <= cluster.keys()
        priority = response.json()["priorities"][0]
        assert {"negative_ratio", "negative_sentiment_severity", "priority_score",
                "legacy_priority_score", "scoring_version", "legacy_rank", "priority_rank",
                "ranking_reason"} <= priority.keys()
        assert {"baseline_negative_review_ratio", "baseline_negative_sentiment_severity",
                "raw_negative_review_ratio", "raw_negative_sentiment_severity", "prior_strength",
                "adjusted_negative_review_ratio", "adjusted_negative_sentiment_severity",
                "weighted_contributions"} <= priority["score_basis"].keys()
        assert priority["score_basis"]["negative_review_ratio"] == priority["negative_ratio"]
        assert priority["score_basis"]["negative_sentiment_severity"] == priority["negative_sentiment_severity"]


def test_analyze_accepts_balanced_sample_mode(reviews_df):
    with TestClient(create_app(MockAdapter(reviews_df))) as client:
        response = client.post(
            "/api/analyze",
            json={"app_id": 999, "limit": 12, "k": 4, "sample_mode": "balanced"},
        )
    assert response.status_code == 200, response.text
    assert response.json()["metadata"]["sample_mode"] == "balanced"
    assert response.json()["metadata"]["sampling"]["is_population_representative"] is False
    priority = response.json()["priorities"][0]
    assert priority["score_basis"]["baseline_negative_review_ratio"] == response.json()["summary"]["negative_ratio"]
    assert response.json()["metadata"]["config"]["priority_prior_strength"] == 20.0


def test_recent_priority_baseline_uses_analyzed_sample(reviews_df):
    with TestClient(create_app(MockAdapter(reviews_df))) as client:
        payload = client.post("/api/analyze", json={"app_id": 999, "limit": 12, "k": 4}).json()

    assert payload["metadata"]["sample_mode"] == "recent"
    assert payload["priorities"][0]["score_basis"]["baseline_negative_review_ratio"] == payload["summary"]["negative_ratio"]


def test_invalid_app_id():
    with TestClient(create_app()) as client:
        assert client.post("/api/analyze", json={"app_id": 0}).status_code == 422


def test_unconnected_adapter_and_status():
    with TestClient(create_app(UnavailableDataAdapter())) as client:
        assert client.get("/api/games/search", params={"query": "game"}).status_code == 503
        assert client.post("/api/analyze", json={"app_id": 10}).status_code == 503
        assert client.get("/api/analyze/status/not-real").status_code == 404


def test_frontend_served_without_shadowing_api():
    with TestClient(create_app()) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Steam Review Insight" in page.text
        assert client.get("/app.js").status_code == 200
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/docs").status_code == 200


def test_default_app_uses_data_pipeline_for_game_search():
    assert create_default_adapter().__class__ is ReviewPipeline
    with TestClient(create_app(ReviewPipeline(steam_catalog=EmptyCatalog()))) as client:
        response = client.get("/api/games/search", params={"query": "portal"})
        assert response.status_code == 200
        assert response.json()["games"] == [
            {"app_id": 400, "name": "Portal"},
            {"app_id": 620, "name": "Portal 2"},
        ]


def test_game_search_finds_integration_examples():
    expected = {
        "Elden Ring": 1245620,
        "Terraria": 105600,
        "Stardew Valley": 413150,
        "Portal": 400,
        "Cyberpunk 2077": 1091500,
    }
    with TestClient(create_app(ReviewPipeline(steam_catalog=EmptyCatalog()))) as client:
        for query, app_id in expected.items():
            response = client.get("/api/games/search", params={"query": query})
            assert response.status_code == 200
            assert response.json()["games"][0]["app_id"] == app_id


def test_preprocessed_reviews_flow_through_fastapi_analysis(tmp_path, reviews_df):
    source = tmp_path / "reviews.csv"
    reviews_df.assign(app_id=620, game_name="Portal 2").to_csv(source, index=False)
    pipeline = ReviewPipeline(tmp_path, steam_catalog=EmptyCatalog())
    result = pipeline.preprocess_csv(source)
    assert result["clean_rows"] == len(reviews_df)

    with TestClient(create_app(pipeline)) as client:
        response = client.post(
            "/api/analyze",
            json={"app_id": 620, "limit": len(reviews_df), "k": 4, "refresh": False},
        )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["summary"]["review_count"] == len(reviews_df)
    assert payload["metadata"]["data_source"] == "csv"
    assert payload["clustering"]["requested_k"] == 4


def test_auto_k_is_separate_from_fixed_k(reviews_df):
    with TestClient(create_app(MockAdapter(reviews_df))) as client:
        payload = {"app_id": 999, "limit": 12, "k": 4}
        fixed = client.post("/api/analyze", json=payload).json()["clustering"]
        assert fixed["selected_k"] == 4 and fixed["candidates"] == []
        auto = client.post("/api/analyze", json={**payload, "auto_k": True}).json()["clustering"]
        assert [row["k"] for row in auto["candidates"]] == list(range(2, 9))
        assert auto["selected_k"] == max(auto["candidates"], key=lambda row: row["score"])["k"]
        assert auto["formed_clusters"] == auto["selected_k"]
