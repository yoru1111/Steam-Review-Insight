"""Bounded in-process background jobs with atomic active-request deduplication."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import threading
from typing import Any
from uuid import uuid4

from src.analysis.exceptions import AnalysisError

from .analysis_service import AnalysisExecutionService
from .data_adapter import DataPipelineUnavailable
from .schemas import AnalyzeRequest

TERMINAL_STATUSES = {"completed", "failed"}
ACTIVE_STATUSES = {"queued", "running"}
DEFAULT_MAX_WORKERS = 2
DEFAULT_MAX_ACTIVE_JOBS = 100
DEFAULT_MAX_RECORDS = 1000
DEFAULT_RETENTION_SECONDS = 60 * 60
DEFAULT_MAX_RESULT_BYTES = 64 * 1024 * 1024


class JobNotFound(KeyError):
    pass


class JobQueueFull(RuntimeError):
    pass


@dataclass(slots=True)
class JobRecord:
    job_id: str
    request_key: str
    conditions: dict[str, Any]
    status: str = "queued"
    created_at_utc: str = field(default_factory=lambda: _now().isoformat())
    started_at_utc: str | None = None
    completed_at_utc: str | None = None
    analysis_cache_hit: bool | None = None
    review_cache_used: bool | None = None
    result: dict[str, Any] | None = None
    result_size_bytes: int = 0
    error: dict[str, str] | None = None

    def public(self, *, deduplicated: bool | None = None) -> dict[str, Any]:
        payload = {
            "job_id": self.job_id,
            "status": self.status,
            "created_at_utc": self.created_at_utc,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "conditions": self.conditions,
            "analysis_cache_hit": self.analysis_cache_hit,
            "review_cache_used": self.review_cache_used,
            "result": self.result,
            "result_size_bytes": self.result_size_bytes if self.result is not None else None,
            "error": self.error,
        }
        if deduplicated is not None:
            payload["deduplicated"] = deduplicated
        return payload


class AnalysisJobManager:
    def __init__(self, service: AnalysisExecutionService, *, max_workers: int = DEFAULT_MAX_WORKERS,
                 max_active_jobs: int = DEFAULT_MAX_ACTIVE_JOBS,
                 max_records: int = DEFAULT_MAX_RECORDS,
                 retention_seconds: int = DEFAULT_RETENTION_SECONDS,
                 max_result_bytes: int = DEFAULT_MAX_RESULT_BYTES):
        if min(max_workers, max_active_jobs, max_records, max_result_bytes) < 1:
            raise ValueError("Job limits must be positive")
        self.service = service
        self.max_workers = max_workers
        self.max_active_jobs = max_active_jobs
        self.max_records = max_records
        self.retention_seconds = retention_seconds
        self.max_result_bytes = max_result_bytes
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="analysis-job")
        self._lock = threading.RLock()
        self._jobs: dict[str, JobRecord] = {}
        self._active_by_key: dict[str, str] = {}
        self._futures: dict[str, Future] = {}
        self._waiters: dict[str, int] = {}
        self._closed = False

    def submit(self, payload: AnalyzeRequest, *, wait_for_result: bool = False) -> tuple[dict[str, Any], bool]:
        conditions = normalized_job_conditions(payload, self.service)
        request_key = _digest(conditions)
        with self._lock:
            self._prune_locked()
            existing_id = self._active_by_key.get(request_key)
            if existing_id is not None:
                existing = self._jobs.get(existing_id)
                if existing is not None and existing.status in ACTIVE_STATUSES:
                    if wait_for_result:
                        self._waiters[existing_id] = self._waiters.get(existing_id, 0) + 1
                    return existing.public(deduplicated=True), True
                self._active_by_key.pop(request_key, None)
            if self._closed:
                raise JobQueueFull("Analysis job manager is shutting down")
            if len(self._active_by_key) >= self.max_active_jobs:
                raise JobQueueFull("The analysis queue is full; retry later")
            job = JobRecord(job_id=uuid4().hex, request_key=request_key, conditions=conditions)
            self._jobs[job.job_id] = job
            self._active_by_key[request_key] = job.job_id
            if wait_for_result:
                self._waiters[job.job_id] = self._waiters.get(job.job_id, 0) + 1
            future = self._executor.submit(self._run, job.job_id, payload.model_copy(deep=True))
            self._futures[job.job_id] = future
            return job.public(deduplicated=False), False

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFound(job_id)
            return job.public()

    def wait(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            future = self._futures.get(job_id)
            job = self._jobs.get(job_id)
            if future is not None and job is not None and self._waiters.get(job_id, 0) == 0:
                self._waiters[job_id] = 1
        if future is None or job is None:
            raise JobNotFound(job_id)
        try:
            future.result()
            with self._lock:
                return self._jobs[job_id].public()
        finally:
            with self._lock:
                waiters = self._waiters.get(job_id, 0)
                if waiters <= 1:
                    self._waiters.pop(job_id, None)
                else:
                    self._waiters[job_id] = waiters - 1
                self._prune_locked()

    def cleanup(self) -> None:
        with self._lock:
            self._prune_locked()

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
        # Graceful application shutdown lets running jobs finish and cancels none.
        self._executor.shutdown(wait=True, cancel_futures=False)

    def _run(self, job_id: str, payload: AnalyzeRequest) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.status = "running"
            job.started_at_utc = _now().isoformat()
        try:
            result = self.service.execute(payload)
        except Exception as exc:
            with self._lock:
                job = self._jobs[job_id]
                job.status = "failed"
                job.error = safe_job_error(exc)
                job.completed_at_utc = _now().isoformat()
            raise
        else:
            with self._lock:
                job = self._jobs[job_id]
                job.status = "completed"
                job.result = result
                job.result_size_bytes = _serialized_size(result)
                metadata = result.get("metadata", {})
                job.analysis_cache_hit = bool(metadata.get("analysis_cache_hit", False))
                job.review_cache_used = bool(metadata.get("cache_used", False))
                job.completed_at_utc = _now().isoformat()
                self._prune_locked()
        finally:
            with self._lock:
                job = self._jobs[job_id]
                if self._active_by_key.get(job.request_key) == job_id:
                    self._active_by_key.pop(job.request_key, None)

    def _prune_locked(self) -> None:
        cutoff = _now() - timedelta(seconds=self.retention_seconds)
        terminal = []
        for job_id, job in self._jobs.items():
            if job.status not in TERMINAL_STATUSES or job.completed_at_utc is None:
                continue
            try:
                completed = datetime.fromisoformat(job.completed_at_utc)
            except ValueError:
                completed = datetime.min.replace(tzinfo=timezone.utc)
            terminal.append((job_id, completed))
        terminal.sort(key=lambda item: item[1], reverse=True)
        protected = {job_id for job_id, count in self._waiters.items() if count > 0}
        remove = {job_id for job_id, completed in terminal
                  if completed <= cutoff and job_id not in protected}
        retained_count = 0
        retained_bytes = sum(
            self._jobs[job_id].result_size_bytes for job_id in protected if job_id in self._jobs
        )
        for job_id, _completed in terminal:
            if job_id in remove or job_id in protected:
                continue
            size = self._jobs[job_id].result_size_bytes
            if retained_count >= self.max_records or retained_bytes + size > self.max_result_bytes:
                remove.add(job_id)
            else:
                retained_count += 1
                retained_bytes += size
        for job_id in remove:
            self._jobs.pop(job_id, None)
            self._futures.pop(job_id, None)
            self._waiters.pop(job_id, None)


def normalized_job_conditions(payload: AnalyzeRequest, service: AnalysisExecutionService) -> dict[str, Any]:
    """Pre-snapshot key: normalized request plus every currently known analysis setting."""
    return {
        "request": payload.model_dump(mode="json"),
        "analysis_config": service.config_for(payload).to_dict(),
        "algorithm_version": service.cache.algorithm_version,
        "result_schema_version": service.cache.schema_version,
    }


def safe_job_error(exc: Exception) -> dict[str, str]:
    if isinstance(exc, DataPipelineUnavailable):
        return {"code": "data_unavailable", "message": "Review data is currently unavailable."}
    if isinstance(exc, AnalysisError):
        return {"code": "analysis_error", "message": "The review input could not be analyzed."}
    if isinstance(exc, ValueError):
        return {"code": "invalid_input", "message": "The analysis input was invalid."}
    return {"code": "internal_error", "message": "The analysis job failed."}


def _digest(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return sha256(encoded).hexdigest()


def _serialized_size(value: dict[str, Any]) -> int:
    """Return compact UTF-8 JSON bytes; this is not Python heap usage."""
    return len(json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False).encode("utf-8"))


def _now() -> datetime:
    return datetime.now(timezone.utc)
