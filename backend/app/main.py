from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.chat import router
from app.api.observability import router as observability_router
from app.config.settings import get_settings
from app.observability.service import configure_telemetry

app = FastAPI(title="Ragzor Assistant")
configure_telemetry(
    get_settings().observability_database_path,
    get_settings().observability_log_path,
)
app.add_middleware(
    CORSMiddleware, allow_origins=get_settings().cors_origins.split(","),
    allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
)
app.include_router(router)
app.include_router(observability_router)

@app.get("/api/health")
def health():
    return {"status": "ok"}
