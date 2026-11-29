"""Persistent, content-addressed cache for completed analysis results."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import threading
from typing import Any
from uuid import uuid4

import pandas as pd

ANALYSIS_ALGORITHM_VERSION = "analysis-a1-a2-a3-v1"
ANALYSIS_RESULT_SCHEMA_VERSION = "1"
ANALYSIS_CACHE_FORMAT_VERSION = 1
DEFAULT_TTL_SECONDS = 30 * 24 * 60 * 60
DEFAULT_MAX_ENTRIES = 256
DEFAULT_MAX_BYTES = 512 * 1024 * 1024
REVIEW_FINGERPRINT_COLUMNS = (
    "review_id", "review_text", "review_clean", "voted_up", "app_id", "game_name",
)
CONDITION_METADATA_FIELDS = (
    "game_name", "data_source", "language", "sample_mode", "review_period", "period",
    "collection_conditions",
)


@dataclass(frozen=True, slots=True)
class CacheKey:
    digest: str
    snapshot_id: str
    conditions: dict[str, Any]


class AnalysisResultCache:
    """JSON file cache with atomic replacement and lazy TTL/capacity pruning.

    This class deliberately does not coordinate in-flight analyses. A later job
    layer can reuse it while providing that separate concern.
    """

    def __init__(self, root: Path | str | None = None, *, ttl_seconds: int = DEFAULT_TTL_SECONDS,
                 max_entries: int = DEFAULT_MAX_ENTRIES, max_bytes: int = DEFAULT_MAX_BYTES,
                 algorithm_version: str = ANALYSIS_ALGORITHM_VERSION,
                 schema_version: str = ANALYSIS_RESULT_SCHEMA_VERSION):
        project_root = Path(__file__).resolve().parents[1]
        self.root = Path(root or project_root / "data/analysis_cache").resolve()
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self.algorithm_version = algorithm_version
        self.schema_version = schema_version
        self._lock = threading.RLock()

    def build_key(self, frame: pd.DataFrame, *, app_id: int, limit: int, sample_mode: str,
                  k: int, config: dict[str, Any], metadata: dict[str, Any]) -> CacheKey:
        snapshot_id = fingerprint_reviews(frame)
        metadata_conditions = {
            key: _redact(metadata[key]) for key in CONDITION_METADATA_FIELDS if metadata.get(key) is not None
        }
        conditions = _canonical({
            "app_id": app_id,
            "limit": limit,
            "sample_mode": sample_mode,
            "language": metadata.get("language"),
            "k": k,
            "collection": metadata_conditions,
            "input_snapshot_id": snapshot_id,
            "analysis_config": config,
            "algorithm_version": self.algorithm_version,
            "result_schema_version": self.schema_version,
        })
        digest = sha256(_json_bytes(conditions)).hexdigest()
        return CacheKey(digest=digest, snapshot_id=snapshot_id, conditions=conditions)

    def get(self, key: CacheKey) -> dict[str, Any] | None:
        path = self._path(key.digest)
        with self._lock:
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError):
                return None
            if not self._valid(record, key):
                return None
            return deepcopy(record["result"])

    def put(self, key: CacheKey, result: dict[str, Any]) -> dict[str, Any]:
        created = datetime.now(timezone.utc)
        expires = created + timedelta(seconds=self.ttl_seconds)
        cached_result = deepcopy(result)
        metadata = cached_result.setdefault("metadata", {})
        metadata.update({
            "analysis_cache_hit": False,
            "analysis_cache_stored": True,
            "analysis_cache_version": ANALYSIS_CACHE_FORMAT_VERSION,
            "analysis_algorithm_version": self.algorithm_version,
            "analysis_result_schema_version": self.schema_version,
            "analysis_snapshot_id": key.snapshot_id,
            "analysis_cache_key": key.digest,
            "analysis_cached_at_utc": created.isoformat(),
            "analysis_cache_expires_at_utc": expires.isoformat(),
        })
        record = {
            "cache_format_version": ANALYSIS_CACHE_FORMAT_VERSION,
            "algorithm_version": self.algorithm_version,
            "result_schema_version": self.schema_version,
            "key": key.digest,
            "snapshot_id": key.snapshot_id,
            "conditions": key.conditions,
            "created_at_utc": created.isoformat(),
            "expires_at_utc": expires.isoformat(),
            "result_sha256": sha256(_json_bytes(cached_result)).hexdigest(),
            "result": cached_result,
        }
        path = self._path(key.digest)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
            try:
                with temporary.open("w", encoding="utf-8", newline="\n") as output:
                    json.dump(record, output, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
            self._prune(exclude=path)
        return cached_result

    def _path(self, digest: str) -> Path:
        return self.root / digest[:2] / f"{digest}.json"

    def _valid(self, record: Any, key: CacheKey) -> bool:
        if not isinstance(record, dict) or not isinstance(record.get("result"), dict):
            return False
        expected = (
            record.get("cache_format_version") == ANALYSIS_CACHE_FORMAT_VERSION,
            record.get("algorithm_version") == self.algorithm_version,
            record.get("result_schema_version") == self.schema_version,
            record.get("key") == key.digest,
            record.get("snapshot_id") == key.snapshot_id,
            record.get("conditions") == key.conditions,
            all(field in record["result"] for field in (
                "game", "summary", "sentiment", "clustering", "clusters", "priorities",
                "positive_aspects", "metadata", "warnings",
            )),
            record.get("result_sha256") == sha256(_json_bytes(record["result"])).hexdigest(),
        )
        if not all(expected):
            return False
        try:
            return datetime.fromisoformat(record["expires_at_utc"]) > datetime.now(timezone.utc)
        except (KeyError, TypeError, ValueError):
            return False

    def _prune(self, *, exclude: Path) -> None:
        files = []
        now = datetime.now(timezone.utc)
        for path in self.root.glob("*/*.json"):
            try:
                stat = path.stat()
                record = json.loads(path.read_text(encoding="utf-8"))
                expires = datetime.fromisoformat(record["expires_at_utc"])
                if expires <= now and path != exclude:
                    path.unlink(missing_ok=True)
                    continue
                files.append((path, stat.st_mtime, stat.st_size))
            except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError):
                if path != exclude:
                    path.unlink(missing_ok=True)
        files.sort(key=lambda item: item[1], reverse=True)
        total = 0
        for index, (path, _mtime, size) in enumerate(files):
            total += size
            if path != exclude and (index >= self.max_entries or total > self.max_bytes):
                path.unlink(missing_ok=True)


def fingerprint_reviews(frame: pd.DataFrame) -> str:
    """Hash ordered, analysis-relevant review values without persisting review text."""
    columns = [column for column in REVIEW_FINGERPRINT_COLUMNS if column in frame.columns]
    digest = sha256()
    digest.update(_json_bytes({"columns": columns, "row_count": len(frame)}))
    for row in frame.loc[:, columns].itertuples(index=False, name=None):
        digest.update(b"\n")
        digest.update(_json_bytes([_scalar(value) for value in row]))
    return f"sha256:{digest.hexdigest()}"


def _scalar(value: Any) -> Any:
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _canonical(value: Any) -> Any:
    return json.loads(json.dumps(value, default=_scalar, ensure_ascii=False, sort_keys=True))


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[redacted]" if any(word in key.casefold() for word in ("key", "token", "secret", "password"))
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return _scalar(value)


def _json_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
