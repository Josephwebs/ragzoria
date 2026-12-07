from pathlib import Path
import json
import logging
import sqlite3
from types import SimpleNamespace

from app.observability.service import (
    begin_trace,
    finish_trace,
    get_summary,
    get_traces,
    prometheus_metrics,
    record_gen_ai_usage,
    record_feedback,
    verify_audit_chain,
    JsonFormatter,
)


def settings(tmp_path: Path):
    return SimpleNamespace(
        observability_database_path=tmp_path / "observability.db",
        observability_retention_days=30,
    )


def create_event(config, message, *, status=200, tools=None, rag=False, tokens=False):
    trace = begin_trace("ana", "thread-a", message)
    if tokens:
        record_gen_ai_usage({
            "model": "llama3:latest", "prompt_eval_count": 100,
            "eval_count": 20, "total_duration": 1_000_000_000,
        })
    finish_trace(
        config,
        trace,
        status_code=status,
        error_type="SyntheticError" if status >= 400 else None,
        used_rag=rag,
        sources=2 if rag else 0,
        answer="Respuesta controlada",
        tools=tools or [],
    )
    return trace.trace_id


def test_observability_aggregates_quality_errors_and_traces(tmp_path):
    config = settings(tmp_path)
    first = create_event(
        config, "Necesito acceso 123", tools=["buscar_documentacion"], rag=True, tokens=True
    )
    second = create_event(config, "Necesito acceso 456", tools=["buscar_documentacion"], rag=True)
    create_event(config, "Provocar error", status=503)
    assert record_feedback(config.observability_database_path, first, "positive")
    assert record_feedback(config.observability_database_path, second, "negative")

    summary = get_summary(config.observability_database_path, 24, tmp_path)
    assert summary["requests"] == 3
    assert summary["errors"] == 1
    assert summary["error_rate"] == 0.3333
    assert summary["precision"]["ratio"] == 0.5
    assert summary["consistency"]["ratio"] == 1.0
    assert summary["tool_usage"] == [{"tool": "buscar_documentacion", "count": 2}]
    assert summary["errors_by_type"] == [{"type": "SyntheticError", "count": 1}]
    assert summary["token_usage"]["total"] == 120
    assert summary["token_usage"]["avg_throughput_tokens_s"] == 120
    assert summary["audit_integrity"]["valid"] is True
    assert len(get_traces(config.observability_database_path)) == 3


def test_feedback_rejects_unknown_trace_and_prometheus_is_exportable(tmp_path):
    config = settings(tmp_path)
    create_event(config, "Hola")
    assert not record_feedback(config.observability_database_path, "missing", "positive")
    text = prometheus_metrics(get_summary(config.observability_database_path, 24, tmp_path))
    assert "ragzor_requests_total 1" in text
    assert "ragzor_latency_p95_ms" in text


def test_audit_hash_chain_detects_retroactive_tampering(tmp_path):
    config = settings(tmp_path)
    create_event(config, "Primera solicitud")
    create_event(config, "Segunda solicitud")
    with sqlite3.connect(config.observability_database_path) as connection:
        connection.execute(
            "UPDATE trace_events SET status_code=500 WHERE rowid=(SELECT MIN(rowid) FROM trace_events)"
        )
    integrity = verify_audit_chain(config.observability_database_path)
    assert integrity["valid"] is False
    assert integrity["events_checked"] == 1


def test_json_logs_omit_raw_messages_and_hash_identifiers():
    record = logging.LogRecord("ragzor.security", logging.INFO, "", 0, "event", (), None)
    record.raw_message = "token-super-secreto"
    record.prompt = "prompt completo privado"
    record.user_id = "ana@example.com"
    record.thread_id = "thread-privado"
    payload = json.loads(JsonFormatter().format(record))
    serialized = json.dumps(payload)
    assert "token-super-secreto" not in serialized
    assert "prompt completo privado" not in serialized
    assert "ana@example.com" not in serialized
    assert "thread-privado" not in serialized
    assert len(payload["user_id_hash"]) == 12
    assert len(payload["thread_id_hash"]) == 12
