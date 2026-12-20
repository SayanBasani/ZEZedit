"""Lightweight in-memory HTTP request telemetry and traffic audit middleware (Phase 22)."""

from __future__ import annotations

import logging
import statistics
import threading
import time
import uuid
from collections import Counter, deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger("zezedit.telemetry")

_SENSITIVE_QUERY_KEYS = {
    "token",
    "access_token",
    "refresh_token",
    "code",
    "secret",
    "password",
    "key",
    "api_key",
    "authorization",
    "cookie",
    "state",
}


def sanitize_request_path(path: str, query_string: bytes = b"") -> str:
    """Return request path with sensitive query parameter values stripped."""
    if not query_string:
        return path
    try:
        raw_qs = query_string.decode("latin-1", errors="ignore").strip()
        if not raw_qs:
            return path
        safe_parts: List[str] = []
        for pair in raw_qs.split("&"):
            if not pair:
                continue
            key = pair.split("=", 1)[0].strip()
            if key.lower() in _SENSITIVE_QUERY_KEYS:
                safe_parts.append(f"{key}=[REDACTED]")
            else:
                safe_parts.append(key)
        if not safe_parts:
            return path
        return f"{path}?{'&'.join(safe_parts)}"
    except Exception:
        return path


def classify_request_category(path: str) -> str:
    """Classify an HTTP request path into an operational category."""
    p = path.lower()
    if p == "/health" or p.startswith("/api/v1/health") or p.startswith("/api/v1/system/resources") or p.startswith("/api/v1/system/diagnostics") or p.startswith("/api/v1/system-diagnostics") or p.startswith("/api/v1/diagnostics"):
        return "health"
    if p.startswith("/api/v1/jobs") or p.startswith("/api/v1/processes"):
        return "process_polling"
    if p.startswith("/api/v1/setup") or p.startswith("/api/v1/ai-providers"):
        return "setup"
    if "/metadata" in p:
        return "metadata"
    if p.startswith("/api/v1/social"):
        return "social"
    if p.startswith("/api/v1/media") or p.startswith("/api/v1/exports") or p.startswith("/api/v1/voice-studio"):
        return "media"
    if p.startswith("/api/v1/projects") or p.startswith("/api/v1/system/info") or p.startswith("/api/v1/system/storage"):
        return "dashboard"
    return "other"


@dataclass
class RequestRecord:
    timestamp: float
    method: str
    path: str
    raw_path: str
    status_code: int
    duration_ms: float
    response_bytes: int
    client_id: str
    correlation_id: str
    outcome: str
    category: str


class RequestTelemetryStore:
    """Thread-safe bounded in-memory request telemetry store with zero DB writes."""

    def __init__(self, maxlen: int = 5000) -> None:
        self._lock = threading.Lock()
        self._records: Deque[RequestRecord] = deque(maxlen=maxlen)
        self._started_at: float = time.time()

    def reset(self) -> None:
        with self._lock:
            self._records.clear()
            self._started_at = time.time()

    def record(self, rec: RequestRecord) -> None:
        with self._lock:
            self._records.append(rec)

    def snapshot(self, recent_limit: int = 25) -> Dict[str, Any]:
        with self._lock:
            records = list(self._records)
            started_at = self._started_at

        now = time.time()
        window_seconds = max(0.001, now - started_at)
        total = len(records)

        by_endpoint: Counter[str] = Counter()
        by_method: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        by_category: Counter[str] = Counter()
        by_outcome: Counter[str] = Counter()
        per_second_buckets: Counter[int] = Counter()
        durations: List[float] = []
        total_bytes = 0
        failed_requests = 0
        cancelled_requests = 0
        duplicate_repeated = 0
        last_seen_by_sig: Dict[Tuple[str, str], float] = {}

        for rec in records:
            sig = (rec.method, rec.raw_path)
            by_endpoint[f"{rec.method} {rec.raw_path}"] += 1
            by_method[rec.method] += 1
            by_status[str(rec.status_code)] += 1
            by_category[rec.category] += 1
            by_outcome[rec.outcome] += 1
            per_second_buckets[int(rec.timestamp)] += 1
            durations.append(rec.duration_ms)
            total_bytes += rec.response_bytes
            if rec.outcome == "failed" or rec.status_code >= 400:
                failed_requests += 1
            if rec.outcome == "cancelled":
                cancelled_requests += 1
            prev_ts = last_seen_by_sig.get(sig)
            if prev_ts is not None and (rec.timestamp - prev_ts) <= 30.0:
                duplicate_repeated += 1
            last_seen_by_sig[sig] = rec.timestamp

        avg_ms = round(sum(durations) / total, 2) if total else 0.0
        median_ms = round(statistics.median(durations), 2) if total else 0.0
        if durations:
            sorted_d = sorted(durations)
            p95_idx = min(len(sorted_d) - 1, int(round(0.95 * (len(sorted_d) - 1))))
            p95_ms = round(sorted_d[p95_idx], 2)
        else:
            p95_ms = 0.0

        peak_rps = max(per_second_buckets.values()) if per_second_buckets else 0
        avg_rps = round(total / window_seconds, 4)
        rpm = round(total / (window_seconds / 60.0), 2)

        top_endpoints = [
            {"endpoint": k, "count": v}
            for k, v in by_endpoint.most_common(20)
        ]

        recent = [
            {
                "timestamp": r.timestamp,
                "method": r.method,
                "path": r.path,
                "status_code": r.status_code,
                "duration_ms": round(r.duration_ms, 2),
                "response_bytes": r.response_bytes,
                "client_id": r.client_id,
                "correlation_id": r.correlation_id,
                "outcome": r.outcome,
                "category": r.category,
            }
            for r in records[-recent_limit:]
        ]

        return {
            "started_at": started_at,
            "captured_at": now,
            "window_seconds": round(window_seconds, 2),
            "total_requests": total,
            "requests_per_minute": rpm,
            "avg_requests_per_second": avg_rps,
            "peak_requests_per_second": peak_rps,
            "by_endpoint": dict(by_endpoint.most_common()),
            "by_method": dict(by_method),
            "by_status": dict(by_status),
            "by_category": dict(by_category),
            "by_outcome": dict(by_outcome),
            "avg_response_time_ms": avg_ms,
            "median_response_time_ms": median_ms,
            "p95_response_time_ms": p95_ms,
            "total_response_bytes": total_bytes,
            "failed_requests": failed_requests,
            "cancelled_requests": cancelled_requests,
            "duplicate_repeated_requests": duplicate_repeated,
            "most_frequent_endpoints": top_endpoints,
            "recent_events": recent,
        }


_GLOBAL_TELEMETRY_STORE = RequestTelemetryStore(maxlen=5000)


def get_telemetry_store() -> RequestTelemetryStore:
    return _GLOBAL_TELEMETRY_STORE


class RequestTelemetryMiddleware:
    """Pure ASGI middleware collecting bounded request metrics without DB writes."""

    _EXCLUDED_PREFIXES = ("/api/v1/system/traffic-metrics",)

    def __init__(self, app, store: Optional[RequestTelemetryStore] = None) -> None:
        self.app = app
        self.store = store or _GLOBAL_TELEMETRY_STORE

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_path: str = scope.get("path", "")
        if any(raw_path.startswith(p) for p in self._EXCLUDED_PREFIXES):
            await self.app(scope, receive, send)
            return

        method: str = scope.get("method", "GET")
        query_string: bytes = scope.get("query_string", b"")
        safe_path = sanitize_request_path(raw_path, query_string)

        req_headers = dict(scope.get("headers", []))
        corr_raw = req_headers.get(b"x-request-id")
        correlation_id = (
            corr_raw.decode("latin-1", errors="ignore").strip()[:64]
            if corr_raw
            else uuid.uuid4().hex[:12]
        )

        client_tuple = scope.get("client")
        client_id = str(client_tuple[0]) if client_tuple else "unknown"

        start_perf = time.perf_counter()
        status_code = 500
        response_bytes = 0
        outcome = "success"

        async def send_wrapper(message):
            nonlocal status_code, response_bytes, outcome
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 200))
                if status_code >= 400:
                    outcome = "failed"
                headers = list(message.get("headers", []))
                has_corr = any(k.lower() == b"x-request-id" for k, _ in headers)
                if not has_corr:
                    headers.append((b"x-request-id", correlation_id.encode("latin-1")))
                message = {**message, "headers": headers}
            elif message["type"] == "http.response.body":
                body = message.get("body") or b""
                response_bytes += len(body)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            if exc.__class__.__name__ in ("CancelledError", "ClientDisconnect"):
                outcome = "cancelled"
                status_code = 499
            else:
                outcome = "failed"
                status_code = 500
            raise
        finally:
            duration_ms = (time.perf_counter() - start_perf) * 1000.0
            self.store.record(
                RequestRecord(
                    timestamp=time.time(),
                    method=method,
                    path=safe_path,
                    raw_path=raw_path,
                    status_code=status_code,
                    duration_ms=duration_ms,
                    response_bytes=response_bytes,
                    client_id=client_id,
                    correlation_id=correlation_id,
                    outcome=outcome,
                    category=classify_request_category(raw_path),
                )
            )
