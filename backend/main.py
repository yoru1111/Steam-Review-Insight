from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.analysis import analyze_reviews, compare_period_complaints
from src.analysis.exceptions import AnalysisError

from .analysis_cache import AnalysisResultCache
from .analysis_service import AnalysisExecutionService
from .data_adapter import (
    DataPipelineUnavailable,
    ReviewDataAdapter,
    UnavailableDataAdapter,
    create_default_adapter,
)
from .schemas import AnalyzeRequest, CompareRequest, PeriodAnalysisRequest
from .jobs import AnalysisJobManager, JobNotFound, JobQueueFull

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"
LOG = logging.getLogger(__name__)


def create_app(adapter: ReviewDataAdapter | None = None, *, analysis_cache: AnalysisResultCache | None = None,
               analyzer=analyze_reviews, max_analysis_workers: int = 2,
               max_active_jobs: int = 100, max_job_records: int = 1000,
               job_retention_seconds: int = 3600,
               max_job_result_bytes: int = 64 * 1024 * 1024) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.data_adapter = adapter or UnavailableDataAdapter()
        app.state.analysis_cache = analysis_cache or AnalysisResultCache()
        app.state.analyzer = analyzer
        app.state.analysis_service = AnalysisExecutionService(
            app.state.data_adapter, app.state.analysis_cache, analyzer,
        )
        app.state.job_manager = AnalysisJobManager(
            app.state.analysis_service, max_workers=max_analysis_workers,
            max_active_jobs=max_active_jobs, max_records=max_job_records,
            retention_seconds=job_retention_seconds, max_result_bytes=max_job_result_bytes,
        )
        try:
            yield
        finally:
            app.state.job_manager.shutdown()

    app = FastAPI(title="Steam Review Insight API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
                       allow_credentials=True, allow_methods=["GET", "POST"], allow_headers=["*"])

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "analysis": "ready"}

    @app.get("/api/games/search")
    def search_games(request: Request, query: str = Query(min_length=1, max_length=100)) -> dict[str, Any]:
        try:
            return {"games": request.app.state.data_adapter.search_games(query.strip())}
        except DataPipelineUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Game search failed: {exc}") from exc

    @app.post("/api/analyze")
    def analyze(payload: AnalyzeRequest, request: Request) -> dict[str, Any]:
        try:
            submitted, _deduplicated = request.app.state.job_manager.submit(payload, wait_for_result=True)
            completed = request.app.state.job_manager.wait(submitted["job_id"])
            return completed["result"]
        except DataPipelineUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AnalysisError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except JobQueueFull as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            LOG.exception("Synchronous analysis failed")
            raise HTTPException(
                status_code=500, detail="Analysis failed due to an internal server error"
            ) from exc

    @app.post("/api/analyze/jobs", status_code=202)
    def create_analysis_job(payload: AnalyzeRequest, request: Request) -> dict[str, Any]:
        try:
            submitted, _deduplicated = request.app.state.job_manager.submit(payload)
            return submitted
        except JobQueueFull as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/analyze/status/{job_id}")
    def analysis_status(job_id: str, request: Request) -> dict[str, Any]:
        try:
            return request.app.state.job_manager.get(job_id)
        except JobNotFound as exc:
            raise HTTPException(status_code=404, detail="Analysis job not found") from exc

    @app.post("/api/analysis/compare-periods")
    def compare_periods(payload: PeriodAnalysisRequest, request: Request) -> dict[str, Any]:
        adapter = request.app.state.data_adapter
        operation = getattr(adapter, "get_comparison_reviews", None)
        if operation is None:
            raise HTTPException(
                status_code=503,
                detail="Data adapter does not provide get_comparison_reviews; integrate the period data adapter first",
            )
        try:
            collected = operation(**payload.model_dump())
            return compare_period_complaints(
                collected.before.frame,
                collected.after.frame,
                before_metadata=collected.before.metadata,
                after_metadata=collected.after.metadata,
                conditions=collected.conditions,
                source_status=collected.status,
                source_comparison_ready=collected.comparison_ready,
                source_comparable_conditions=collected.comparable_conditions,
                source_warnings=collected.warnings,
                minimum_required_count=payload.minimum_required_count,
            )
        except DataPipelineUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (AnalysisError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (AttributeError, OSError) as exc:
            raise HTTPException(status_code=502, detail=f"Period comparison data failed: {exc}") from exc

    def data_operation(request, name, *args, **kwargs):
        from src.data_pipeline.collector import CollectionError
        method = getattr(request.app.state.data_adapter, name, None)
        if method is None:
            raise HTTPException(status_code=503, detail="Data adapter does not support this operation")
        try:
            return method(*args, **kwargs)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except (CollectionError, OSError) as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/games/details/{app_id}")
    def game_details(request: Request, app_id: int, refresh: bool = False):
        return data_operation(request, "get_game_details", app_id, refresh=refresh)

    @app.get("/api/games/popular")
    def popular(request: Request, type: str = Query(default="top_sellers"), limit: int = Query(default=20, ge=1, le=100),
                refresh: bool = False):
        return data_operation(request, "get_popular_games", type, limit=limit, refresh=refresh)

    @app.post("/api/reviews/compare")
    def compare_reviews(payload: CompareRequest, request: Request):
        result = data_operation(request, "get_comparison_reviews", **payload.model_dump())
        return result.summary()

    # Mounted last so /api/* and /docs keep priority; serves frontend/index.html at "/".
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app(create_default_adapter())
