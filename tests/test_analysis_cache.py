import json

from fastapi.testclient import TestClient

from backend.analysis_cache import AnalysisResultCache
from backend.main import create_app


class CacheAdapter:
    def __init__(self, frame, *, language="english", period=None):
        self.frame = frame
        self.language = language
        self.period = period

    def search_games(self, query):
        return []

    def get_reviews(self, app_id, limit, refresh, sample_mode="recent"):
        metadata = {
            "game_name": f"Game {app_id}", "data_source": "mock", "cache_used": not refresh,
            "sample_mode": sample_mode, "language": self.language,
        }
        if self.period is not None:
            metadata["review_period"] = self.period
        return self.frame.head(limit).copy(), metadata


class AnalyzerSpy:
    def __init__(self, *, fail=False):
        self.calls = 0
        self.fail = fail

    def __call__(self, frame, config, metadata):
        self.calls += 1
        if self.fail:
            raise RuntimeError("analysis failed")
        return {
            "game": {"app_id": metadata["app_id"], "name": metadata["game_name"]},
            "summary": {"review_count": len(frame)}, "sentiment": {}, "clustering": {},
            "clusters": [], "priorities": [],
            "positive_aspects": [], "metadata": {
                "cache_used": metadata["cache_used"], "sample_mode": metadata["sample_mode"],
                "config": config.to_dict(), "analyzed_at_utc": f"call-{self.calls}",
            }, "warnings": [],
        }


def _post(client, **overrides):
    payload = {"app_id": 999, "limit": 12, "k": 4, **overrides}
    return client.post("/api/analyze", json=payload)


def test_second_identical_request_reuses_persistent_result(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    cache = AnalysisResultCache(tmp_path)
    with TestClient(create_app(CacheAdapter(reviews_df), analysis_cache=cache, analyzer=spy)) as client:
        first = _post(client).json()
        second = _post(client).json()

    assert spy.calls == 1
    assert first["metadata"]["analysis_cache_hit"] is False
    assert second["metadata"]["analysis_cache_hit"] is True
    assert second["metadata"]["analyzed_at_utc"] == first["metadata"]["analyzed_at_utc"]
    assert second["metadata"]["cache_used"] is True
    assert second["metadata"]["analysis_snapshot_id"].startswith("sha256:")


def test_omitted_and_explicit_defaults_share_key(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path), analyzer=spy,
    )) as client:
        first = client.post("/api/analyze", json={"app_id": 999})
        second = client.post("/api/analyze", json={
            "app_id": 999, "limit": 1000, "k": 5, "refresh": False, "sample_mode": "recent",
        })
    assert first.status_code == second.status_code == 200
    assert spy.calls == 1
    assert second.json()["metadata"]["analysis_cache_hit"] is True


def test_cache_key_separates_analysis_inputs(tmp_path, reviews_df):
    cache = AnalysisResultCache(tmp_path)
    config = {"clustering": {"k": 4}}
    common = dict(limit=12, sample_mode="recent", k=4, config=config,
                  metadata={"language": "english", "game_name": "Fixture"})
    original = cache.build_key(reviews_df, app_id=1, **common)
    assert cache.build_key(reviews_df, app_id=2, **common).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{**common, "limit": 11}).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{**common, "sample_mode": "balanced"}).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{**common, "k": 3}).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{
        **common, "config": {"clustering": {"k": 4}, "priority_prior_strength": 50},
    }).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{
        **common, "metadata": {**common["metadata"], "language": "koreana"},
    }).digest != original.digest
    assert cache.build_key(reviews_df, app_id=1, **{
        **common, "metadata": {**common["metadata"], "review_period": {"start": "2026-01-01"}},
    }).digest != original.digest

    changed = reviews_df.copy()
    changed.loc[0, "review_text"] = "changed review contents"
    assert cache.build_key(changed, app_id=1, **common).digest != original.digest


def test_recent_balanced_k_and_language_do_not_reuse_api_result(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    cache = AnalysisResultCache(tmp_path)
    adapter = CacheAdapter(reviews_df)
    with TestClient(create_app(adapter, analysis_cache=cache, analyzer=spy)) as client:
        assert _post(client).status_code == 200
        assert _post(client, sample_mode="balanced").status_code == 200
        assert _post(client, k=3).status_code == 200
        adapter.language = "koreana"
        assert _post(client).status_code == 200
    assert spy.calls == 4


def test_refresh_bypasses_result_cache_and_preserves_review_cache_meaning(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path), analyzer=spy,
    )) as client:
        first = _post(client).json()
        refreshed = _post(client, refresh=True).json()
        reused = _post(client).json()
    assert spy.calls == 2
    assert first["metadata"]["cache_used"] is True
    assert refreshed["metadata"]["cache_used"] is False
    assert refreshed["metadata"]["analysis_cache_hit"] is False
    assert reused["metadata"]["analysis_cache_hit"] is True
    assert reused["metadata"]["cache_used"] is True
    assert reused["metadata"]["analyzed_at_utc"] == refreshed["metadata"]["analyzed_at_utc"]


def test_corrupt_file_is_ignored_and_replaced(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    cache = AnalysisResultCache(tmp_path)
    with TestClient(create_app(CacheAdapter(reviews_df), analysis_cache=cache, analyzer=spy)) as client:
        first = _post(client).json()
        path = cache._path(first["metadata"]["analysis_cache_key"])
        path.write_text("not-json", encoding="utf-8")
        second = _post(client).json()
    assert spy.calls == 2
    assert second["metadata"]["analysis_cache_hit"] is False
    assert isinstance(json.loads(path.read_text(encoding="utf-8")), dict)


def test_result_survives_cache_and_app_recreation(tmp_path, reviews_df):
    first_spy = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path), analyzer=first_spy,
    )) as client:
        assert _post(client).status_code == 200
    second_spy = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path), analyzer=second_spy,
    )) as client:
        result = _post(client).json()
    assert first_spy.calls == 1
    assert second_spy.calls == 0
    assert result["metadata"]["analysis_cache_hit"] is True


def test_algorithm_and_schema_versions_invalidate_cache(tmp_path, reviews_df):
    first = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path), analyzer=first,
    )) as client:
        _post(client)
    algorithm = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df),
        analysis_cache=AnalysisResultCache(tmp_path, algorithm_version="next-algorithm"),
        analyzer=algorithm,
    )) as client:
        _post(client)
    schema = AnalyzerSpy()
    with TestClient(create_app(
        CacheAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path, schema_version="2"),
        analyzer=schema,
    )) as client:
        _post(client)
    assert first.calls == algorithm.calls == schema.calls == 1


def test_failed_analysis_is_not_cached(tmp_path, reviews_df):
    failing = AnalyzerSpy(fail=True)
    cache = AnalysisResultCache(tmp_path)
    with TestClient(create_app(CacheAdapter(reviews_df), analysis_cache=cache, analyzer=failing)) as client:
        assert _post(client).status_code == 500
        assert _post(client).status_code == 500
    assert failing.calls == 2
    assert list(tmp_path.glob("*/*.json")) == []


def test_expired_result_is_not_reused(tmp_path, reviews_df):
    spy = AnalyzerSpy()
    cache = AnalysisResultCache(tmp_path, ttl_seconds=-1)
    with TestClient(create_app(CacheAdapter(reviews_df), analysis_cache=cache, analyzer=spy)) as client:
        assert _post(client).status_code == 200
        second = _post(client).json()
    assert spy.calls == 2
    assert second["metadata"]["analysis_cache_hit"] is False
