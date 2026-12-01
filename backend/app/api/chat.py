from uuid import uuid4

from fastapi import APIRouter, HTTPException
from langgraph.errors import GraphRecursionError

from app.agent.graph import run_agent
from app.agent.memory import DatabaseError, PendingActionError
from app.models.schemas import ChatRequest, ChatResponse, Source
from app.llm.ollama import OllamaError
from app.config.settings import get_settings
from app.observability.service import begin_trace, finish_trace
router = APIRouter(prefix="/api")

@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest):
    thread_id = request.thread_id or str(uuid4())
    settings = get_settings()
    trace = begin_trace(request.user_id, thread_id, request.message)
    try:
        result = run_agent(
            request.message, thread_id, request.user_id, request.confirmation
        )
        sources = [
            Source(**{key: value for key, value in item.items() if key != "score"})
            for item in result.get("sources", [])
        ]
        pending = result.get("pending_action")
        response = ChatResponse(
            answer=result.get("final_answer", ""),
            thread_id=thread_id,
            trace_id=trace.trace_id,
            used_rag=bool(sources),
            plan=result.get("plan", []),
            sources=sources,
            needs_confirmation=bool(pending),
            pending_action=pending,
            activity=result.get("activity", []),
            tools_used=result.get("tools_used", []),
        )
        finish_trace(
            settings,
            trace,
            status_code=200,
            used_rag=response.used_rag,
            sources=len(response.sources),
            needs_confirmation=response.needs_confirmation,
            answer=response.answer,
            tools=response.tools_used,
        )
        return response
    except (OllamaError, FileNotFoundError) as exc:
        finish_trace(settings, trace, status_code=503, error_type=type(exc).__name__)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except PendingActionError as exc:
        finish_trace(settings, trace, status_code=409, error_type=type(exc).__name__)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DatabaseError as exc:
        finish_trace(settings, trace, status_code=503, error_type=type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="La persistencia local no esta disponible temporalmente.",
        ) from exc
    except GraphRecursionError as exc:
        finish_trace(settings, trace, status_code=500, error_type=type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="El agente alcanzo su limite de pasos sin resolver la solicitud.",
        ) from exc
    except ValueError as exc:
        finish_trace(settings, trace, status_code=422, error_type=type(exc).__name__)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        finish_trace(settings, trace, status_code=500, error_type=type(exc).__name__)
        raise
