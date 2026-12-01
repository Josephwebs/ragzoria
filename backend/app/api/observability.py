from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from app.config.settings import PROJECT_ROOT, get_settings
from app.observability.service import (
    get_summary,
    get_traces,
    prometheus_metrics,
    record_feedback,
    verify_audit_chain,
)


router = APIRouter(prefix="/api/observability", tags=["observability"])


class FeedbackRequest(BaseModel):
    trace_id: str
    rating: Literal["positive", "negative"]


@router.get("/summary")
def summary(hours: int = Query(default=24, ge=1, le=24 * 30)):
    settings = get_settings()
    return get_summary(settings.observability_database_path, hours, PROJECT_ROOT)


@router.get("/traces")
def traces(limit: int = Query(default=50, ge=1, le=200)):
    return {"traces": get_traces(get_settings().observability_database_path, limit)}


@router.post("/feedback")
def feedback(request: FeedbackRequest):
    if not record_feedback(
        get_settings().observability_database_path, request.trace_id, request.rating
    ):
        raise HTTPException(status_code=404, detail="Traza no encontrada.")
    return {"status": "recorded"}


@router.get("/metrics", response_class=Response)
def metrics():
    settings = get_settings()
    data = get_summary(settings.observability_database_path, 24, PROJECT_ROOT)
    return Response(prometheus_metrics(data), media_type="text/plain; version=0.0.4")


@router.get("/audit-integrity")
def audit_integrity():
    return verify_audit_chain(get_settings().observability_database_path)
