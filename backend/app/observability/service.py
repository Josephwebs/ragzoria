from __future__ import annotations

import hashlib
import json
import logging
import platform
import re
import resource
import sqlite3
import statistics
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult, SpanExporter
from opentelemetry.trace import Status, StatusCode


logger = logging.getLogger("ragzor.observability")
_trace: ContextVar["TraceState | None"] = ContextVar("ragzor_trace", default=None)
_tracer = trace.get_tracer("ragzor.observability", "3.0.0")
_telemetry_configured = False
GENESIS_HASH = "0" * 64


@dataclass
class TraceState:
    trace_id: str
    started_at: str
    started_perf: float
    started_cpu: float
    user_hash: str
    thread_hash: str
    request_fingerprint: str
    spans: list[dict[str, Any]] = field(default_factory=list)
    root_span: Any = None
    context_token: Any = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_duration_ms: float = 0.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def _fingerprint(message: str) -> str:
    normalized = re.sub(r"\d+", "<n>", message.lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return _hash(normalized)


def _rss_mb() -> float:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if platform.system() == "Darwin":
        value /= 1024 * 1024
    else:
        value /= 1024
    return round(float(value), 2)


class JsonFormatter(logging.Formatter):
    _reserved = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        trace = _trace.get()
        if trace:
            payload["trace_id"] = trace.trace_id
        for key, value in record.__dict__.items():
            if key not in self._reserved and key not in {"message", "asctime"}:
                if key in {"user_id", "thread_id"}:
                    payload[f"{key}_hash"] = _hash(str(value))
                elif key not in {"prompt", "content", "raw_message"}:
                    payload[key] = value
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger("ragzor")
    if any(getattr(handler, "_ragzor_json", False) for handler in root.handlers):
        return
    handler = RotatingFileHandler(
        log_path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler._ragzor_json = True  # type: ignore[attr-defined]
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(logging.INFO)


class SQLiteSpanExporter(SpanExporter):
    """Exports canonical OpenTelemetry spans to the local audit database."""

    def __init__(self, path: Path):
        self.path = path

    def export(self, spans: tuple[ReadableSpan, ...]) -> SpanExportResult:
        try:
            with _connect(self.path) as connection:
                for span in spans:
                    context = span.context
                    parent = span.parent
                    connection.execute(
                        """
                        INSERT OR REPLACE INTO otel_spans(
                            trace_id, span_id, parent_span_id, name, start_ns, end_ns,
                            duration_ms, status, attributes_json, events_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            format(context.trace_id, "032x"),
                            format(context.span_id, "016x"),
                            format(parent.span_id, "016x") if parent else None,
                            span.name,
                            span.start_time,
                            span.end_time,
                            round((span.end_time - span.start_time) / 1_000_000, 3),
                            span.status.status_code.name,
                            json.dumps(dict(span.attributes or {}), default=str),
                            json.dumps(
                                [
                                    {"name": event.name, "attributes": dict(event.attributes or {})}
                                    for event in span.events
                                ],
                                default=str,
                            ),
                        ),
                    )
            return SpanExportResult.SUCCESS
        except Exception:
            logger.exception("otel_span_export_failed")
            return SpanExportResult.FAILURE


def configure_telemetry(database_path: Path, log_path: Path) -> None:
    """Configure provider-neutral OTel tracing and structured JSON logging once."""
    global _tracer, _telemetry_configured
    configure_logging(log_path)
    if _telemetry_configured:
        return
    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": "ragzor-assistant", "service.version": "3.0.0"}
        )
    )
    provider.add_span_processor(SimpleSpanProcessor(SQLiteSpanExporter(database_path)))
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer("ragzor.observability", "3.0.0")
    _telemetry_configured = True


def begin_trace(user_id: str, thread_id: str, message: str) -> TraceState:
    root_span = _tracer.start_span(
        "ragzor.request",
        attributes={
            "gen_ai.operation.name": "agent.invoke",
            "gen_ai.system": "ollama",
            "user.id_hash": _hash(user_id),
            "thread.id_hash": _hash(thread_id),
        },
    )
    context_token = otel_context.attach(trace.set_span_in_context(root_span))
    span_context = root_span.get_span_context()
    trace_id = (
        format(span_context.trace_id, "032x")
        if span_context.is_valid
        else uuid4().hex
    )
    state = TraceState(
        trace_id=trace_id,
        started_at=_now(),
        started_perf=time.perf_counter(),
        started_cpu=time.process_time(),
        user_hash=_hash(user_id),
        thread_hash=_hash(thread_id),
        request_fingerprint=_fingerprint(message),
        root_span=root_span,
        context_token=context_token,
    )
    _trace.set(state)
    logger.info(
        "request_started",
        extra={"user_hash": state.user_hash, "thread_hash": state.thread_hash},
    )
    return state


@contextmanager
def observe_span(name: str, attributes: dict[str, Any] | None = None) -> Iterator[None]:
    started = time.perf_counter()
    status = "ok"
    with _tracer.start_as_current_span(name, attributes=attributes or {}) as current_span:
        try:
            yield
        except Exception as exc:
            status = "error"
            current_span.record_exception(exc)
            current_span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
        finally:
            duration = round((time.perf_counter() - started) * 1000, 2)
            if status == "ok":
                current_span.set_status(Status(StatusCode.OK))
            state = _trace.get()
            span_context = current_span.get_span_context()
            if state is not None:
                state.spans.append(
                    {
                        "name": name,
                        "span_id": format(span_context.span_id, "016x"),
                        "duration_ms": duration,
                        "status": status,
                    }
                )
            logger.info(
                "span_finished",
                extra={"span_name": name, "duration_ms": duration, "span_status": status},
            )


def record_gen_ai_usage(data: dict[str, Any]) -> None:
    """Attach Ollama usage using OpenTelemetry GenAI semantic attributes."""
    prompt_tokens = int(data.get("prompt_eval_count", 0) or 0)
    completion_tokens = int(data.get("eval_count", 0) or 0)
    duration_ms = float(data.get("total_duration", 0) or 0) / 1_000_000
    current_span = trace.get_current_span()
    current_span.set_attribute("gen_ai.request.model", str(data.get("model", "unknown")))
    current_span.set_attribute("gen_ai.usage.input_tokens", prompt_tokens)
    current_span.set_attribute("gen_ai.usage.output_tokens", completion_tokens)
    state = _trace.get()
    if state:
        state.prompt_tokens += prompt_tokens
        state.completion_tokens += completion_tokens
        state.llm_duration_ms += duration_ms


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS trace_events (
            trace_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            duration_ms REAL NOT NULL,
            cpu_ms REAL NOT NULL,
            rss_mb REAL NOT NULL,
            status_code INTEGER NOT NULL,
            error_type TEXT,
            user_hash TEXT NOT NULL,
            thread_hash TEXT NOT NULL,
            request_fingerprint TEXT NOT NULL,
            outcome_signature TEXT NOT NULL,
            used_rag INTEGER NOT NULL,
            source_count INTEGER NOT NULL,
            needs_confirmation INTEGER NOT NULL,
            response_chars INTEGER NOT NULL,
            tools_json TEXT NOT NULL,
            spans_json TEXT NOT NULL,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            completion_tokens INTEGER NOT NULL DEFAULT 0,
            token_throughput REAL NOT NULL DEFAULT 0,
            estimated_cost_usd REAL NOT NULL DEFAULT 0,
            prev_hash TEXT NOT NULL DEFAULT '',
            event_hash TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_trace_started ON trace_events(started_at DESC);
        CREATE INDEX IF NOT EXISTS idx_trace_fingerprint ON trace_events(request_fingerprint);
        CREATE TABLE IF NOT EXISTS feedback (
            trace_id TEXT PRIMARY KEY,
            rating TEXT NOT NULL CHECK (rating IN ('positive', 'negative')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS otel_spans (
            span_id TEXT PRIMARY KEY,
            trace_id TEXT NOT NULL,
            parent_span_id TEXT,
            name TEXT NOT NULL,
            start_ns INTEGER NOT NULL,
            end_ns INTEGER NOT NULL,
            duration_ms REAL NOT NULL,
            status TEXT NOT NULL,
            attributes_json TEXT NOT NULL,
            events_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_otel_trace ON otel_spans(trace_id);
        """
    )
    existing = {row[1] for row in connection.execute("PRAGMA table_info(trace_events)")}
    migrations = {
        "prompt_tokens": "INTEGER NOT NULL DEFAULT 0",
        "completion_tokens": "INTEGER NOT NULL DEFAULT 0",
        "token_throughput": "REAL NOT NULL DEFAULT 0",
        "estimated_cost_usd": "REAL NOT NULL DEFAULT 0",
        "prev_hash": "TEXT NOT NULL DEFAULT ''",
        "event_hash": "TEXT NOT NULL DEFAULT ''",
    }
    for column, definition in migrations.items():
        if column not in existing:
            connection.execute(f"ALTER TABLE trace_events ADD COLUMN {column} {definition}")
    return connection


_CHAIN_FIELDS = (
    "trace_id", "started_at", "duration_ms", "cpu_ms", "rss_mb", "status_code",
    "error_type", "user_hash", "thread_hash", "request_fingerprint",
    "outcome_signature", "used_rag", "source_count", "needs_confirmation",
    "response_chars", "tools_json", "spans_json", "prompt_tokens",
    "completion_tokens", "token_throughput", "estimated_cost_usd",
)


def _calculate_event_hash(payload: dict[str, Any], previous_hash: str) -> str:
    canonical = json.dumps(
        {field: payload.get(field) for field in _CHAIN_FIELDS},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256((previous_hash + canonical).encode("utf-8")).hexdigest()


def finish_trace(
    settings,
    state: TraceState,
    *,
    status_code: int,
    error_type: str | None = None,
    used_rag: bool = False,
    sources: int = 0,
    needs_confirmation: bool = False,
    answer: str = "",
    tools: list[str] | None = None,
) -> str:
    duration_ms = round((time.perf_counter() - state.started_perf) * 1000, 2)
    cpu_ms = round((time.process_time() - state.started_cpu) * 1000, 2)
    tools = tools or []
    outcome = json.dumps(
        {
            "status": status_code,
            "rag": used_rag,
            "confirmation": needs_confirmation,
            "tools": tools,
        },
        sort_keys=True,
    )
    total_tokens = state.prompt_tokens + state.completion_tokens
    throughput = round(
        total_tokens / (state.llm_duration_ms / 1000), 2
    ) if total_tokens and state.llm_duration_ms > 0 else 0.0
    event_payload = {
        "trace_id": state.trace_id,
        "started_at": state.started_at,
        "duration_ms": duration_ms,
        "cpu_ms": cpu_ms,
        "rss_mb": _rss_mb(),
        "status_code": status_code,
        "error_type": error_type,
        "user_hash": state.user_hash,
        "thread_hash": state.thread_hash,
        "request_fingerprint": state.request_fingerprint,
        "outcome_signature": outcome,
        "used_rag": int(used_rag),
        "source_count": sources,
        "needs_confirmation": int(needs_confirmation),
        "response_chars": len(answer),
        "tools_json": json.dumps(tools),
        "spans_json": json.dumps(state.spans),
        "prompt_tokens": state.prompt_tokens,
        "completion_tokens": state.completion_tokens,
        "token_throughput": throughput,
        "estimated_cost_usd": 0.0,
    }
    try:
        with _connect(settings.observability_database_path) as connection:
            previous = connection.execute(
                "SELECT event_hash FROM trace_events ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            previous_hash = previous["event_hash"] if previous else GENESIS_HASH
            event_hash = _calculate_event_hash(event_payload, previous_hash)
            connection.execute(
                """
                INSERT OR REPLACE INTO trace_events(
                    trace_id, started_at, duration_ms, cpu_ms, rss_mb, status_code,
                    error_type, user_hash, thread_hash, request_fingerprint,
                    outcome_signature, used_rag, source_count, needs_confirmation,
                    response_chars, tools_json, spans_json, prompt_tokens,
                    completion_tokens, token_throughput, estimated_cost_usd,
                    prev_hash, event_hash
                ) VALUES (
                    :trace_id, :started_at, :duration_ms, :cpu_ms, :rss_mb,
                    :status_code, :error_type, :user_hash, :thread_hash,
                    :request_fingerprint, :outcome_signature, :used_rag,
                    :source_count, :needs_confirmation, :response_chars,
                    :tools_json, :spans_json, :prompt_tokens, :completion_tokens,
                    :token_throughput, :estimated_cost_usd, :prev_hash, :event_hash
                )
                """,
                {**event_payload, "prev_hash": previous_hash, "event_hash": event_hash},
            )
            cutoff = (datetime.now(timezone.utc) - timedelta(
                days=settings.observability_retention_days
            )).isoformat()
            connection.execute("DELETE FROM trace_events WHERE started_at < ?", (cutoff,))
        logger.info(
            "request_finished",
            extra={
                "status_code": status_code,
                "duration_ms": duration_ms,
                "error_type": error_type,
                "tool_count": len(tools),
                "prompt_tokens": state.prompt_tokens,
                "completion_tokens": state.completion_tokens,
            },
        )
    except Exception:
        logger.exception("observability_persistence_failed")
    finally:
        if state.root_span is not None:
            state.root_span.set_attribute("http.response.status_code", status_code)
            state.root_span.set_attribute("gen_ai.usage.input_tokens", state.prompt_tokens)
            state.root_span.set_attribute("gen_ai.usage.output_tokens", state.completion_tokens)
            if error_type:
                state.root_span.set_status(Status(StatusCode.ERROR, error_type))
            else:
                state.root_span.set_status(Status(StatusCode.OK))
            state.root_span.end()
        if state.context_token is not None:
            otel_context.detach(state.context_token)
        _trace.set(None)
    return state.trace_id


def record_feedback(path: Path, trace_id: str, rating: str) -> bool:
    with _connect(path) as connection:
        exists = connection.execute(
            "SELECT 1 FROM trace_events WHERE trace_id=?", (trace_id,)
        ).fetchone()
        if not exists:
            return False
        connection.execute(
            "INSERT OR REPLACE INTO feedback(trace_id, rating, created_at) VALUES (?, ?, ?)",
            (trace_id, rating, _now()),
        )
    return True


def verify_audit_chain(path: Path) -> dict[str, Any]:
    """Verify append-only SHA-256 linkage without exposing recorded payloads."""
    with _connect(path) as connection:
        rows = connection.execute(
            "SELECT * FROM trace_events ORDER BY started_at ASC"
        ).fetchall()
    previous_stored_hash: str | None = None
    for index, row in enumerate(rows):
        payload = {field: row[field] for field in _CHAIN_FIELDS}
        calculated = _calculate_event_hash(payload, row["prev_hash"])
        linked = index == 0 or row["prev_hash"] == previous_stored_hash
        if calculated != row["event_hash"] or not linked:
            return {
                "valid": False,
                "events_checked": index + 1,
                "tampered_trace_id": row["trace_id"],
            }
        previous_stored_hash = row["event_hash"]
    return {"valid": True, "events_checked": len(rows), "tampered_trace_id": None}


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * percentile)))
    return round(ordered[index], 2)


def _load_rag_quality(project_root: Path) -> dict[str, Any] | None:
    path = project_root / "evaluation/rag_results.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("summary")
    except (OSError, ValueError, TypeError):
        return None


def get_summary(path: Path, hours: int, project_root: Path) -> dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with _connect(path) as connection:
        rows = connection.execute(
            "SELECT * FROM trace_events WHERE started_at >= ? ORDER BY started_at ASC",
            (since,),
        ).fetchall()
        feedback_rows = connection.execute(
            """
            SELECT f.rating FROM feedback f JOIN trace_events t ON t.trace_id=f.trace_id
            WHERE t.started_at >= ?
            """,
            (since,),
        ).fetchall()

    total = len(rows)
    errors = sum(row["status_code"] >= 400 for row in rows)
    durations = [float(row["duration_ms"]) for row in rows]
    feedback = Counter(row["rating"] for row in feedback_rows)
    tools: Counter[str] = Counter()
    errors_by_type: Counter[str] = Counter()
    spans: dict[str, list[float]] = defaultdict(list)
    span_statuses: dict[str, Counter[str]] = defaultdict(Counter)
    fingerprints: dict[str, list[str]] = defaultdict(list)
    series: dict[str, dict[str, float]] = defaultdict(
        lambda: {"requests": 0, "errors": 0, "latency_total_ms": 0}
    )
    for row in rows:
        tools.update(json.loads(row["tools_json"]))
        if row["error_type"]:
            errors_by_type[row["error_type"]] += 1
        for span in json.loads(row["spans_json"]):
            spans[span["name"]].append(float(span["duration_ms"]))
            span_statuses[span["name"]][span["status"]] += 1
        fingerprints[row["request_fingerprint"]].append(row["outcome_signature"])
        bucket = row["started_at"][:13] + ":00"
        series[bucket]["requests"] += 1
        series[bucket]["errors"] += int(row["status_code"] >= 400)
        series[bucket]["latency_total_ms"] += float(row["duration_ms"])

    repeated = [values for values in fingerprints.values() if len(values) > 1]
    consistent = sum(Counter(values).most_common(1)[0][1] for values in repeated)
    repeated_total = sum(len(values) for values in repeated)
    feedback_total = sum(feedback.values())
    prompt_tokens = sum(row["prompt_tokens"] for row in rows)
    completion_tokens = sum(row["completion_tokens"] for row in rows)
    nonzero_throughput = [row["token_throughput"] for row in rows if row["token_throughput"]]
    time_series = [
        {
            "bucket": bucket,
            "requests": int(values["requests"]),
            "errors": int(values["errors"]),
            "avg_latency_ms": round(
                values["latency_total_ms"] / values["requests"], 2
            ),
        }
        for bucket, values in sorted(series.items())
    ]
    return {
        "window_hours": hours,
        "requests": total,
        "errors": errors,
        "error_rate": round(errors / total, 4) if total else 0,
        "latency_ms": {
            "avg": round(statistics.mean(durations), 2) if durations else 0,
            "p50": _percentile(durations, 0.50),
            "p95": _percentile(durations, 0.95),
        },
        "resources": {
            "avg_cpu_ms": round(statistics.mean([row["cpu_ms"] for row in rows]), 2)
            if rows else 0,
            "peak_rss_mb": max((row["rss_mb"] for row in rows), default=0),
        },
        "token_usage": {
            "prompt": prompt_tokens,
            "completion": completion_tokens,
            "total": prompt_tokens + completion_tokens,
            "avg_throughput_tokens_s": round(statistics.mean(nonzero_throughput), 2)
            if nonzero_throughput else 0,
            "estimated_cost_usd": round(sum(row["estimated_cost_usd"] for row in rows), 6),
            "cost_note": "Ollama local no genera costo variable por token.",
        },
        "precision": {
            "ratio": round(feedback["positive"] / feedback_total, 4)
            if feedback_total else None,
            "positive": feedback["positive"],
            "negative": feedback["negative"],
            "sample_size": feedback_total,
        },
        "consistency": {
            "ratio": round(consistent / repeated_total, 4) if repeated_total else None,
            "sample_size": repeated_total,
            "method": "Resultado dominante para solicitudes normalizadas repetidas",
        },
        "rag_quality": _load_rag_quality(project_root),
        "tool_usage": [{"tool": name, "count": count} for name, count in tools.most_common()],
        "errors_by_type": [
            {"type": name, "count": count} for name, count in errors_by_type.most_common()
        ],
        "span_latency_ms": {
            name: {
                "avg": round(statistics.mean(values), 2),
                "p95": _percentile(values, 0.95),
                "calls": sum(span_statuses[name].values()),
                "success_rate": round(
                    span_statuses[name]["ok"] / sum(span_statuses[name].values()), 4
                ),
            }
            for name, values in spans.items()
        },
        "time_series": time_series,
        "audit_integrity": verify_audit_chain(path),
    }


def get_traces(path: Path, limit: int = 50) -> list[dict[str, Any]]:
    with _connect(path) as connection:
        rows = connection.execute(
            """
            SELECT trace_id, started_at, duration_ms, cpu_ms, rss_mb, status_code,
                   error_type, used_rag, source_count, needs_confirmation, tools_json,
                   spans_json, prompt_tokens, completion_tokens, token_throughput
            FROM trace_events ORDER BY started_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            **{key: row[key] for key in row.keys() if key not in {"tools_json", "spans_json"}},
            "used_rag": bool(row["used_rag"]),
            "needs_confirmation": bool(row["needs_confirmation"]),
            "tools": json.loads(row["tools_json"]),
            "spans": json.loads(row["spans_json"]),
        }
        for row in rows
    ]


def prometheus_metrics(summary: dict[str, Any]) -> str:
    precision = summary["precision"]["ratio"]
    consistency = summary["consistency"]["ratio"]
    metrics = {
        "ragzor_requests_total": summary["requests"],
        "ragzor_errors_total": summary["errors"],
        "ragzor_error_rate": summary["error_rate"],
        "ragzor_latency_p50_ms": summary["latency_ms"]["p50"],
        "ragzor_latency_p95_ms": summary["latency_ms"]["p95"],
        "ragzor_process_rss_peak_mb": summary["resources"]["peak_rss_mb"],
        "ragzor_tokens_total": summary["token_usage"]["total"],
        "ragzor_token_throughput_avg": summary["token_usage"]["avg_throughput_tokens_s"],
        "ragzor_audit_chain_valid": int(summary["audit_integrity"]["valid"]),
        "ragzor_feedback_precision_ratio": precision if precision is not None else float("nan"),
        "ragzor_consistency_ratio": consistency if consistency is not None else float("nan"),
    }
    lines = [f"# TYPE {name} gauge\n{name} {value}" for name, value in metrics.items()]
    return "\n".join(lines) + "\n"
