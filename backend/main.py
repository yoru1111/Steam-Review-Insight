from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.analysis import AnalysisConfig, analyze_reviews, compare_period_complaints
from src.analysis.exceptions import AnalysisError

from .analysis_cache import AnalysisResultCache
from .data_adapter import (
    DataPipelineUnavailable,
    ReviewDataAdapter,
    UnavailableDataAdapter,
    create_default_adapter,
)
from .schemas import AnalyzeRequest, PeriodAnalysisRequest

FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


def create_app(adapter: ReviewDataAdapter | None = None, *, analysis_cache: AnalysisResultCache | None = None,
               analyzer=analyze_reviews) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.data_adapter = adapter or UnavailableDataAdapter()
        app.state.analysis_cache = analysis_cache or AnalysisResultCache()
        app.state.analyzer = analyzer
        yield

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
            frame, metadata = request.app.state.data_adapter.get_reviews(
                payload.app_id, payload.limit, payload.refresh, payload.sample_mode
            )
            config = AnalysisConfig()
            config.clustering.k = payload.k
            metadata = {**metadata, "app_id": payload.app_id}
            cache = request.app.state.analysis_cache
            key = cache.build_key(
                frame, app_id=payload.app_id, limit=payload.limit, sample_mode=payload.sample_mode,
                k=payload.k, config=config.to_dict(), metadata=metadata,
            )
            if not payload.refresh:
                cached = cache.get(key)
                if cached is not None:
                    cached_metadata = cached.setdefault("metadata", {})
                    cached_metadata.update({
                        "cache_used": bool(metadata.get("cache_used", False)),
                        "data_source": metadata.get("data_source", "in_memory_dataframe"),
                        "sample_mode": metadata.get("sample_mode", payload.sample_mode),
                        "sampling": metadata.get("sampling"),
                    })
                    cached_metadata["analysis_cache_hit"] = True
                    return cached
            result = request.app.state.analyzer(frame, config, metadata)
            try:
                return cache.put(key, result)
            except OSError:
                result_metadata = result.setdefault("metadata", {})
                result_metadata.update({
                    "analysis_cache_hit": False,
                    "analysis_cache_stored": False,
                    "analysis_algorithm_version": cache.algorithm_version,
                    "analysis_result_schema_version": cache.schema_version,
                    "analysis_snapshot_id": key.snapshot_id,
                })
                return result
        except DataPipelineUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AnalysisError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Analysis failed: {exc}") from exc

    @app.get("/api/analyze/status/{job_id}")
    def analysis_status(job_id: str) -> dict[str, str]:
        raise HTTPException(status_code=501, detail="Background analysis jobs are not implemented; /api/analyze is synchronous")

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

    # Mounted last so /api/* and /docs keep priority; serves frontend/index.html at "/".
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
    return app


app = create_app(create_default_adapter())
