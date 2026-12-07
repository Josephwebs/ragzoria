from __future__ import annotations

from typing import Annotated, Literal, Optional, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field


class Plan(BaseModel):
    steps: list[Annotated[str, Field(min_length=3, max_length=240)]] = Field(
        min_length=2, max_length=4
    )


class AgentDecision(BaseModel):
    action: Literal[
        "respond",
        "search_documentation",
        "consult_ticket",
        "ask_user",
        "request_confirmation",
    ]
    answer: str = Field(default="", max_length=1500)
    query: str = Field(default="", max_length=1500)
    ticket_id: Optional[int] = None
    question: str = Field(default="", max_length=1500)
    ticket_summary: str = Field(default="", max_length=200)
    ticket_details: str = Field(default="", max_length=4000)


class PostToolDecision(BaseModel):
    """Decision allowed after observing a tool; prevents repeated tool loops."""
    action: Literal["respond", "ask_user", "request_confirmation"]
    answer: str = Field(default="", max_length=1500)
    question: str = Field(default="", max_length=1500)
    ticket_summary: str = Field(default="", max_length=200)
    ticket_details: str = Field(default="", max_length=4000)


class SupportRequest(BaseModel):
    """Structured facts supplied by the user for one support request."""
    request_type: Optional[
        Literal["privileged_server_access", "sap_access", "employee_onboarding"]
    ] = None
    target_environment: Optional[Literal["produccion", "pruebas"]] = None
    server: Optional[str] = None
    administrative_account: Optional[str] = None
    duration: Optional[str] = None
    usage_window: Optional[str] = None
    incident_id: Optional[str] = None
    business_justification: Optional[str] = None
    change_id: Optional[str] = None
    rollback_plan: Optional[str] = None
    sap_module: Optional[str] = None
    sap_company: Optional[str] = None
    cost_center: Optional[str] = None
    employee_name: Optional[str] = None
    employee_identifier: Optional[str] = None
    job_title: Optional[str] = None
    department: Optional[str] = None
    manager: Optional[str] = None
    start_date: Optional[str] = None
    work_mode: Optional[Literal["presencial", "remota", "hibrida"]] = None
    location: Optional[str] = None
    requester_email: Optional[str] = None
    approvals: list[str] = Field(default_factory=list)
    approvals_pending: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    request_status: Literal[
        "collecting", "ready", "pending_confirmation", "created", "cancelled"
    ] = "collecting"
    needs_documentation: bool = False
    changes: list[str] = Field(default_factory=list)


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    user_id: str
    thread_id: str
    plan: list[str]
    sources: list[dict]
    pending_action: Optional[dict]
    final_answer: str
    activity: list[str]
    tools_used: list[str]
    request: dict
    confirmation: Optional[Literal["confirm", "cancel"]]
    next_step: str
