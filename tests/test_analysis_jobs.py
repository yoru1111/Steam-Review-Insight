from concurrent.futures import ThreadPoolExecutor
import threading
import time

from fastapi.testclient import TestClient

from backend.analysis_cache import AnalysisResultCache
from backend.main import create_app
from backend.schemas import AnalyzeRequest


class MutableAdapter:
    def __init__(self, frame):
        self.frame = frame

    def search_games(self, query):
        return []

    def get_reviews(self, app_id, limit, refresh, sample_mode="recent"):
        return self.frame.head(limit).copy(), {
            "game_name": f"Game {app_id}", "cache_used": not refresh,
            "data_source": "mock", "sample_mode": sample_mode, "language": "english",
        }


class ControlledAnalyzer:
    def __init__(self, *, blocked=False, fail=False):
        self.release = threading.Event()
        if not blocked:
            self.release.set()
        self.started = threading.Event()
        self.fail = fail
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def __call__(self, frame, config, metadata):
        with self._lock:
            self.calls += 1
            call = self.calls
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.started.set()
        try:
            assert self.release.wait(timeout=5)
            if self.fail:
                raise RuntimeError("secret traceback detail must not escape")
            return {
                "game": {"app_id": metadata["app_id"], "name": metadata["game_name"]},
                "summary": {"review_count": len(frame)}, "sentiment": {}, "clustering": {},
                "clusters": [], "priorities": [], "positive_aspects": [], "warnings": [],
                "metadata": {
                    "cache_used": metadata["cache_used"], "sample_mode": metadata["sample_mode"],
                    "config": config.to_dict(), "analyzed_at_utc": f"call-{call}",
                },
            }
        finally:
            with self._lock:
                self.active -= 1


def wait_for_status(client, job_id, expected, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/analyze/status/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["status"] in expected:
            return payload
        time.sleep(0.01)
    raise AssertionError(f"Job {job_id} did not reach {expected}")


def make_client(tmp_path, reviews_df, analyzer, **limits):
    return TestClient(create_app(
        MutableAdapter(reviews_df), analysis_cache=AnalysisResultCache(tmp_path),
        analyzer=analyzer, **limits,
    ))


def test_job_created_and_transitions_running_to_completed(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        created = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4})
        assert created.status_code == 202
        payload = created.json()
        assert payload["status"] in {"queued", "running"}
        assert payload["deduplicated"] is False
        assert payload["created_at_utc"]
        assert payload["conditions"]["request"]["sample_mode"] == "recent"
        running = wait_for_status(client, payload["job_id"], {"running"})
        assert running["started_at_utc"]
        assert running["completed_at_utc"] is None
        analyzer.release.set()
        completed = wait_for_status(client, payload["job_id"], {"completed"})
        assert completed["completed_at_utc"]
        assert completed["result"]["summary"]["review_count"] == 12
        assert completed["analysis_cache_hit"] is False
        assert completed["review_cache_used"] is True


def test_overlapping_identical_requests_return_one_job_and_run_once(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        barrier = threading.Barrier(3)

        def submit():
            barrier.wait()
            return client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit) for _ in range(2)]
            barrier.wait()
            responses = [future.result(timeout=5) for future in futures]
        assert responses[0]["job_id"] == responses[1]["job_id"]
        assert sorted(item["deduplicated"] for item in responses) == [False, True]
        assert analyzer.started.wait(timeout=2)
        assert analyzer.calls == 1
        analyzer.release.set()
        wait_for_status(client, responses[0]["job_id"], {"completed"})


def test_omitted_and_explicit_defaults_deduplicate(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999}).json()
        second = client.post("/api/analyze/jobs", json={
            "app_id": 999, "limit": 1000, "k": 5, "refresh": False, "sample_mode": "recent",
        }).json()
        assert first["job_id"] == second["job_id"]
        assert second["deduplicated"] is True
        analyzer.release.set()
        wait_for_status(client, first["job_id"], {"completed"})


def test_different_conditions_are_independent_and_worker_limit_is_enforced(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer, max_analysis_workers=2) as client:
        jobs = [
            client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": k}).json()
            for k in (2, 3, 4)
        ]
        assert len({job["job_id"] for job in jobs}) == 3
        deadline = time.monotonic() + 2
        while analyzer.calls < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert analyzer.calls == 2
        assert analyzer.max_active == 2
        assert sum(client.get(f"/api/analyze/status/{job['job_id']}").json()["status"] == "queued"
                   for job in jobs) == 1
        analyzer.release.set()
        for job in jobs:
            wait_for_status(client, job["job_id"], {"completed"})
        assert analyzer.max_active == 2


def test_failed_job_is_sanitized_and_can_be_retried(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(fail=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        failed = wait_for_status(client, first["job_id"], {"failed"})
        assert failed["error"] == {"code": "internal_error", "message": "The analysis job failed."}
        assert "secret" not in str(failed)
        analyzer.fail = False
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        assert second["job_id"] != first["job_id"]
        wait_for_status(client, second["job_id"], {"completed"})
    assert analyzer.calls == 2


def test_completed_cache_hit_skips_analyzer(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        wait_for_status(client, first["job_id"], {"completed"})
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        assert second["job_id"] != first["job_id"]
        completed = wait_for_status(client, second["job_id"], {"completed"})
        assert completed["analysis_cache_hit"] is True
    assert analyzer.calls == 1


def test_refresh_bypasses_cache_and_uses_distinct_active_key(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer) as client:
        normal = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        wait_for_status(client, normal["job_id"], {"completed"})
        refreshed = client.post("/api/analyze/jobs", json={
            "app_id": 999, "limit": 12, "k": 4, "refresh": True,
        }).json()
        completed = wait_for_status(client, refreshed["job_id"], {"completed"})
        assert completed["analysis_cache_hit"] is False
        assert completed["review_cache_used"] is False
    assert analyzer.calls == 2


def test_changed_input_snapshot_does_not_reuse_completed_result(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    adapter = MutableAdapter(reviews_df)
    app = create_app(adapter, analysis_cache=AnalysisResultCache(tmp_path), analyzer=analyzer)
    with TestClient(app) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        first_done = wait_for_status(client, first["job_id"], {"completed"})
        adapter.frame = reviews_df.copy()
        adapter.frame.loc[0, "review_text"] = "snapshot changed"
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        second_done = wait_for_status(client, second["job_id"], {"completed"})
        assert first_done["result"]["metadata"]["analysis_snapshot_id"] != second_done["result"]["metadata"]["analysis_snapshot_id"]
    assert analyzer.calls == 2


def test_sync_and_async_requests_share_active_job(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        async_job = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        with ThreadPoolExecutor(max_workers=1) as pool:
            sync_future = pool.submit(
                client.post, "/api/analyze", json={"app_id": 999, "limit": 12, "k": 4},
            )
            assert analyzer.started.wait(timeout=2)
            time.sleep(0.05)
            assert not sync_future.done()
            assert analyzer.calls == 1
            analyzer.release.set()
            sync_response = sync_future.result(timeout=5)
        assert sync_response.status_code == 200
        wait_for_status(client, async_job["job_id"], {"completed"})
    assert analyzer.calls == 1


def test_missing_job_and_retention_cleanup(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer, job_retention_seconds=-1) as client:
        assert client.get("/api/analyze/status/missing").status_code == 404
        job = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        deadline = time.monotonic() + 5
        status = 200
        while status != 404 and time.monotonic() < deadline:
            status = client.get(f"/api/analyze/status/{job['job_id']}").status_code
            time.sleep(0.01)
        client.app.state.job_manager.cleanup()
        assert status == 404


def test_active_queue_limit_returns_503(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer(blocked=True)
    with make_client(tmp_path, reviews_df, analyzer, max_active_jobs=1) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 3})
        assert first.status_code == 202
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4})
        assert second.status_code == 503
        analyzer.release.set()
        wait_for_status(client, first.json()["job_id"], {"completed"})


def test_terminal_record_count_is_bounded(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer, max_job_records=1) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 3}).json()
        wait_for_status(client, first["job_id"], {"completed"})
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        wait_for_status(client, second["job_id"], {"completed"})
        client.app.state.job_manager.cleanup()
        assert client.get(f"/api/analyze/status/{first['job_id']}").status_code == 404
        assert client.get(f"/api/analyze/status/{second['job_id']}").status_code == 200


def test_sync_internal_error_does_not_expose_exception_details(tmp_path, reviews_df, monkeypatch):
    secret = "API_KEY=do-not-leak /home/internal/traceback.py"
    monkeypatch.setenv("PRIVATE_ANALYSIS_TOKEN", secret)
    analyzer = ControlledAnalyzer(fail=True)
    with make_client(tmp_path, reviews_df, analyzer) as client:
        response = client.post("/api/analyze", json={"app_id": 999, "limit": 12, "k": 4})
    assert response.status_code == 500
    assert response.json() == {"detail": "Analysis failed due to an internal server error"}
    assert secret not in response.text
    assert "traceback" not in response.text.casefold()
    assert "PRIVATE_ANALYSIS_TOKEN" not in response.text


def test_result_byte_budget_evicts_oldest_terminal_job(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer) as client:
        first = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 3}).json()
        first_done = wait_for_status(client, first["job_id"], {"completed"})
        second = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        second_done = wait_for_status(client, second["job_id"], {"completed"})
        manager = client.app.state.job_manager
        manager.max_result_bytes = max(first_done["result_size_bytes"], second_done["result_size_bytes"])
        manager.cleanup()
        assert client.get(f"/api/analyze/status/{first['job_id']}").status_code == 404
        assert client.get(f"/api/analyze/status/{second['job_id']}").status_code == 200


def test_waiting_result_is_protected_from_concurrent_get_and_cleanup(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    with make_client(tmp_path, reviews_df, analyzer, max_job_result_bytes=1) as client:
        manager = client.app.state.job_manager
        submitted, _ = manager.submit(
            AnalyzeRequest(app_id=999, limit=12, k=4), wait_for_result=True,
        )
        job_id = submitted["job_id"]
        manager._futures[job_id].result(timeout=5)

        def read_repeatedly():
            return [manager.get(job_id)["status"] for _ in range(20)]

        def clean_repeatedly():
            for _ in range(20):
                manager.cleanup()

        with ThreadPoolExecutor(max_workers=3) as pool:
            readers = [pool.submit(read_repeatedly) for _ in range(2)]
            cleaner = pool.submit(clean_repeatedly)
            assert all(status == "completed" for future in readers for status in future.result())
            cleaner.result()
        completed = manager.wait(job_id)
        assert completed["status"] == "completed"
        assert completed["result"]["summary"]["review_count"] == 12
        assert client.get(f"/api/analyze/status/{job_id}").status_code == 404


def test_job_result_survives_cache_write_failure(tmp_path, reviews_df, monkeypatch):
    analyzer = ControlledAnalyzer()
    cache = AnalysisResultCache(tmp_path)
    monkeypatch.setattr(cache, "put", lambda key, result: (_ for _ in ()).throw(OSError("disk secret")))
    app = create_app(MutableAdapter(reviews_df), analysis_cache=cache, analyzer=analyzer)
    with TestClient(app) as client:
        job = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        completed = wait_for_status(client, job["job_id"], {"completed"})
        assert completed["result"]["metadata"]["analysis_cache_stored"] is False
        assert completed["result"]["summary"]["review_count"] == 12
        assert completed["result_size_bytes"] > 0


def test_job_result_survives_immediately_expired_cache_entry(tmp_path, reviews_df):
    analyzer = ControlledAnalyzer()
    cache = AnalysisResultCache(tmp_path, ttl_seconds=-1)
    app = create_app(MutableAdapter(reviews_df), analysis_cache=cache, analyzer=analyzer)
    with TestClient(app) as client:
        job = client.post("/api/analyze/jobs", json={"app_id": 999, "limit": 12, "k": 4}).json()
        completed = wait_for_status(client, job["job_id"], {"completed"})
        assert completed["result"]["metadata"]["analysis_cache_stored"] is True
        assert completed["result"]["summary"]["review_count"] == 12
        assert client.get(f"/api/analyze/status/{job['job_id']}").status_code == 200
