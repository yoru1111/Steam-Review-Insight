"""HTTP client for the project's own analysis API."""

import httpx

BASE_URL = "http://127.0.0.1:8000"


class AnalysisAPIError(RuntimeError):
    pass


class AnalysisClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        # The first analysis of a game collects reviews from Steam, so allow several minutes.
        self._http = httpx.Client(base_url=BASE_URL, timeout=300, transport=transport)

    def search_games(self, query: str) -> dict:
        return self._request("GET", "/api/games/search", params={"query": query})

    def analyze(self, app_id: int) -> dict:
        return self._request("POST", "/api/analyze", json={"app_id": app_id, "limit": 1000, "auto_k": True})

    def compare_periods(self, app_id: int, reference_date: str, window_days: int) -> dict:
        return self._request("POST", "/api/analysis/compare-periods", json={
            "app_id": app_id, "reference_date": reference_date, "window_days": window_days,
        })

    def _request(self, method: str, path: str, **kwargs) -> dict:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            raise AnalysisAPIError(f"분석 서버({BASE_URL})에 연결하지 못했습니다: {exc}") from exc
        if response.is_error:
            raise AnalysisAPIError(f"분석 서버 오류 {response.status_code}: {response.text[:300]}")
        return response.json()
