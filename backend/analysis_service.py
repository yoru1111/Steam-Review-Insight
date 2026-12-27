"""Shared synchronous analysis execution used by HTTP and background jobs."""

from __future__ import annotations

from typing import Any, Callable

from src.analysis import AnalysisConfig, analyze_reviews

from .analysis_cache import AnalysisResultCache
from .data_adapter import ReviewDataAdapter
from .schemas import AnalyzeRequest


class AnalysisExecutionService:
    def __init__(self, adapter: ReviewDataAdapter, cache: AnalysisResultCache,
                 analyzer: Callable[..., dict[str, Any]] = analyze_reviews):
        self.adapter = adapter
        self.cache = cache
        self.analyzer = analyzer

    @staticmethod
    def config_for(payload: AnalyzeRequest) -> AnalysisConfig:
        config = AnalysisConfig()
        config.clustering.k = payload.k
        config.clustering.auto_k = payload.auto_k
        return config

    def execute(self, payload: AnalyzeRequest) -> dict[str, Any]:
        frame, metadata = self.adapter.get_reviews(
            payload.app_id, payload.limit, payload.refresh, payload.sample_mode,
        )
        config = self.config_for(payload)
        metadata = {**metadata, "app_id": payload.app_id}
        key = self.cache.build_key(
            frame, app_id=payload.app_id, limit=payload.limit, sample_mode=payload.sample_mode,
            k=payload.k, config=config.to_dict(), metadata=metadata,
        )
        if not payload.refresh:
            cached = self.cache.get(key)
            if cached is not None:
                cached_metadata = cached.setdefault("metadata", {})
                cached_metadata.update({
                    "cache_used": bool(metadata.get("cache_used", False)),
                    "data_source": metadata.get("data_source", "in_memory_dataframe"),
                    "sample_mode": metadata.get("sample_mode", payload.sample_mode),
                    "sampling": metadata.get("sampling"),
                    "analysis_cache_hit": True,
                })
                return cached
        result = self.analyzer(frame, config, metadata)
        try:
            return self.cache.put(key, result)
        except OSError:
            result_metadata = result.setdefault("metadata", {})
            result_metadata.update({
                "analysis_cache_hit": False,
                "analysis_cache_stored": False,
                "analysis_algorithm_version": self.cache.algorithm_version,
                "analysis_result_schema_version": self.cache.schema_version,
                "analysis_snapshot_id": key.snapshot_id,
            })
            return result
