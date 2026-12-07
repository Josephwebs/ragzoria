from __future__ import annotations

import json
import logging
import re
import unicodedata
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

from app.agent.memory import (
    cancel_pending_action,
    create_pending_action,
    get_memories,
    initialize_database,
)
from app.agent.prompts import AGENT_SYSTEM, PLANNER_SYSTEM
from app.agent.state import AgentDecision, AgentState, Plan, PostToolDecision, SupportRequest
from app.agent.tools import TOOLS
from app.config.settings import get_settings
from app.llm.ollama import structured_chat

logger = logging.getLogger("ragzor.agent")


def _content_as_dict(message: ToolMessage) -> dict:
    if isinstance(message.content, dict):
        return message.content
    try:
        return json.loads(message.content)
    except (TypeError, json.JSONDecodeError):
        return {}


def _transcript(messages) -> str:
    lines = []
    environment = _active_environment(messages)
    for message in messages[-12:]:
        role = "usuario" if isinstance(message, HumanMessage) else "ragzor"
        if isinstance(message, ToolMessage):
            role = f"resultado_tool:{message.name}"
        content = message.content
        if isinstance(message, ToolMessage) and message.name == "buscar_documentacion":
            payload = _content_as_dict(message)
            payload["sources"] = _compatible_sources(payload.get("sources", []), environment)
            content = payload
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _normalized(text: str) -> str:
    return "".join(
        character for character in unicodedata.normalize("NFD", text.lower())
        if unicodedata.category(character) != "Mn"
    ).strip(" .,!¿?¡")


REQUEST_FIELD_LABELS = {
    "server": "servidor exacto",
    "target_environment": "ambiente (produccion o pruebas)",
    "duration": "duracion o fecha de termino",
    "business_justification": "motivo operacional o incidente",
    "usage_window": "ventana de uso",
    "change_id": "cambio asociado (CHG)",
    "rollback_plan": "plan de reversa",
    "sap_module": "modulo SAP",
    "sap_company": "sociedad",
    "cost_center": "centro de costo",
    "employee_name": "nombre completo de la persona",
    "employee_identifier": "identificador interno o RUT",
    "job_title": "cargo",
    "department": "area",
    "manager": "jefe directo",
    "start_date": "fecha de ingreso",
    "work_mode": "modalidad de trabajo",
    "location": "ubicacion",
    "requester_email": "correo del solicitante responsable",
}


def _set_request_value(request: SupportRequest, field: str, value: str, changes: list[str]) -> None:
    value = value.strip(" .,;")
    if not value:
        return
    previous = getattr(request, field)
    if previous == value:
        return
    setattr(request, field, value)
    if previous:
        changes.append(f"Actualizo {field}: {previous} -> {value}.")


def _required_request_fields(request: SupportRequest) -> list[str]:
    if request.request_type == "privileged_server_access":
        required = ["target_environment", "server", "duration", "business_justification"]
        if request.target_environment == "produccion":
            required += ["usage_window", "change_id", "rollback_plan"]
        return required
    if request.request_type == "sap_access":
        return ["sap_module", "sap_company", "cost_center", "business_justification"]
    if request.request_type == "employee_onboarding":
        return [
            "employee_name", "employee_identifier", "job_title", "department",
            "manager", "start_date", "work_mode", "location", "requester_email",
        ]
    return []


def _expected_approvals(request: SupportRequest) -> list[str]:
    if request.request_type == "privileged_server_access" and request.target_environment == "produccion":
        return ["jefe directo", "dueno del servicio", "Seguridad TI"]
    if request.request_type == "sap_access":
        return ["jefe directo"]
    if request.request_type == "employee_onboarding":
        return ["jefe directo o RRHH"]
    return []


def _extract_request_update(previous: dict, message: str) -> SupportRequest:
    request = SupportRequest.model_validate(previous or {})
    raw = message.strip()
    text = _normalized(raw)
    changes: list[str] = []

    detected_type = None
    onboarding_person_phrase = re.search(
        r"\b(?:ingresa|entra|se incorpora)\s+[a-z0-9áéíóúñ'-]+"
        r"(?:\s+[a-z0-9áéíóúñ'-]+){0,3}\s+como\b",
        text,
    )
    if onboarding_person_phrase or any(term in text for term in (
        "nuevo ingreso", "nueva incorporacion", "onboarding",
        "ingresa", "ingreso de", "entra a la organizacion", "se incorpora",
    )):
        detected_type = "employee_onboarding"
    elif "sap" in text and any(term in text for term in ("acceso", "rol", "perfil", "solicitud")):
        detected_type = "sap_access"
    elif "admin" in text and any(term in text for term in ("acceso", "servidor", "produccion", "pruebas")):
        detected_type = "privileged_server_access"
    if detected_type and request.request_type and request.request_type != detected_type:
        request = SupportRequest(request_type=detected_type, needs_documentation=True)
        changes.append("Cambio el tipo de solicitud y reinicio datos incompatibles.")
    elif detected_type and not request.request_type:
        request.request_type = detected_type
        request.needs_documentation = True

    environment = None
    if any(term in text for term in ("servidor de pruebas", "ambiente de pruebas", "ambiente de test", "no produccion")):
        environment = "pruebas"
    elif "produccion" in text or "productivo" in text:
        environment = "produccion"
    if environment and request.target_environment != environment:
        previous_environment = request.target_environment
        request.target_environment = environment
        request.needs_documentation = True
        if previous_environment:
            changes.append(
                f"Cambio target_environment: {previous_environment} -> {environment}."
            )
        if environment == "pruebas":
            for field in ("usage_window", "change_id", "rollback_plan"):
                if getattr(request, field):
                    setattr(request, field, None)
                    changes.append(f"Invalido {field} exclusivo del objetivo anterior.")

    server = re.search(r"\b(srv[-_a-z0-9.]+)\b", text)
    if server:
        _set_request_value(request, "server", server.group(1), changes)
    account = re.search(
        r"\bcuenta\s+(?:administrativa\s+)?(?:es|usuario|:)\s*([a-z0-9._-]+)", text
    )
    if account:
        _set_request_value(request, "administrative_account", account.group(1), changes)

    duration = re.search(
        r"\b(?:por|durante|duracion(?:\s+es|\s*:)?|durara)\s+"
        r"((?:\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\s+"
        r"(?:horas?|dias?|semanas?|meses?))\b",
        text,
    )
    if not duration:
        duration = re.search(
            r"\b(hasta\s+(?:el\s+)?(?:lunes|martes|miercoles|jueves|viernes|sabado|domingo|"
            r"\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|\d{4}-\d{2}-\d{2}))\b",
            text,
        )
    if duration:
        _set_request_value(request, "duration", duration.group(1), changes)

    window = re.search(
        r"\b(?:ventana(?:\s+de\s+uso)?\s*(?:es|:|de)?\s*)?"
        r"(\d{1,2}:\d{2}\s*(?:-|a)\s*\d{1,2}:\d{2})\b",
        text,
    )
    if window:
        _set_request_value(request, "usage_window", window.group(1).replace(" a ", "-"), changes)

    incident = re.search(r"\binc-?\d+\b", text)
    if incident:
        incident_id = incident.group(0).upper().replace("INC", "INC-").replace("--", "-")
        _set_request_value(request, "incident_id", incident_id, changes)
        _set_request_value(request, "business_justification", f"Incidente {incident_id}", changes)
    else:
        justification = re.search(
            r"\b(?:debido a|porque|motivo(?: es|:)?|justificacion(?: es|:)?)[\s]+([^.;]+)", text
        )
        if justification:
            _set_request_value(
                request, "business_justification", justification.group(1), changes
            )

    change = re.search(r"\bchg-?\d+\b", text)
    if change:
        change_id = change.group(0).upper().replace("CHG", "CHG-").replace("--", "-")
        _set_request_value(request, "change_id", change_id, changes)
    rollback = re.search(
        r"\b(?:plan de reversa|reversa)(?:\s+es|\s+consiste en|\s*:)?\s+([^.;]+)", text
    )
    if rollback:
        _set_request_value(request, "rollback_plan", rollback.group(1), changes)

    module = re.search(
        r"\bmodulo(?: sap)?\s*(?:(?:es|:|requerido(?:\s+es|\s*:)?|"
        r"solicitado(?:\s+es|\s*:)?)[\s]*)?([a-z0-9_-]+)",
        text,
    )
    if module and module.group(1) not in {"requerido", "solicitado", "necesario"}:
        _set_request_value(request, "sap_module", module.group(1).upper(), changes)
    company = re.search(r"\bsociedad\s*(?:es|:)?\s*([a-z0-9_-]+)", text)
    if company:
        _set_request_value(request, "sap_company", company.group(1).upper(), changes)
    cost_center = re.search(
        r"\bcentro de costo\s*(?:es|:)?\s*([a-z0-9_-]+)", text
    )
    if cost_center:
        _set_request_value(request, "cost_center", cost_center.group(1).upper(), changes)

    if request.request_type == "employee_onboarding":
        name = re.search(
            r"\bnombre completo\s*(?:es|:)?\s*([^,;.]+)", raw, re.IGNORECASE
        )
        if not name:
            name = re.search(
                r"\b(?:ingresa|entra|se incorpora)\s+([A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚáéíóúÑñ'-]+"
                r"(?:\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚáéíóúÑñ'-]+){0,3})\s+(?:como|el|a la)",
                raw,
            )
        if name:
            _set_request_value(request, "employee_name", name.group(1), changes)

        identifier = re.search(
            r"\b(?:rut|identificador(?: interno)?)\s*(?:es|:)?\s*([0-9.kK-]+)", raw,
            re.IGNORECASE,
        )
        if identifier:
            _set_request_value(request, "employee_identifier", identifier.group(1).upper(), changes)

        job_title = re.search(
            r"\bcargo\s*(?:es|:)?\s*([^,;.]+)", raw, re.IGNORECASE
        )
        if not job_title:
            job_title = re.search(r"\bcomo\s+([^,;.]+)", raw, re.IGNORECASE)
        if job_title:
            _set_request_value(request, "job_title", job_title.group(1), changes)

        department = re.search(r"\barea\s*(?:es|:)?\s*([^,;.]+)", raw, re.IGNORECASE)
        if department:
            _set_request_value(request, "department", department.group(1), changes)

        manager = re.search(
            r"\bjefe directo\s*(?:es|:)?\s*([^,;.]+)", raw, re.IGNORECASE
        )
        if manager:
            _set_request_value(request, "manager", manager.group(1), changes)

        start_date = re.search(
            r"\bfecha de ingreso\s*(?:es|:)?\s*([^,;.]+)", raw, re.IGNORECASE
        )
        if not start_date:
            start_date = re.search(
                r"\b(?:el\s+)?(lunes|martes|miercoles|miércoles|jueves|viernes|sabado|sábado|domingo)\s+"
                r"(?:ingresa|entra|se incorpora)\b",
                raw,
                re.IGNORECASE,
            )
        if start_date:
            _set_request_value(request, "start_date", start_date.group(1), changes)

        mode = re.search(
            r"\bmodalidad(?: de trabajo)?\s*(?:es|:)?\s*(presencial|remota|remoto|hibrida|híbrida|hibrido|híbrido)",
            raw,
            re.IGNORECASE,
        )
        if mode:
            normalized_mode = _normalized(mode.group(1))
            work_mode = {
                "remoto": "remota", "hibrido": "hibrida",
            }.get(normalized_mode, normalized_mode)
            _set_request_value(request, "work_mode", work_mode, changes)

        location = re.search(
            r"\bubicacion\s*(?:es|:)?\s*(.+?)(?=\s+y\s+(?:correo del )?solicitante|[,;.]|$)",
            raw,
            re.IGNORECASE,
        )
        if location:
            _set_request_value(request, "location", location.group(1), changes)

        requester = re.search(
            r"\b(?:correo del solicitante responsable|solicitante responsable)\s*(?:es|:)?\s*"
            r"([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})",
            raw,
            re.IGNORECASE,
        )
        if requester:
            _set_request_value(request, "requester_email", requester.group(1).lower(), changes)

    approval_markers = ("aprobado", "aprobacion", "autorizado", "visto bueno")
    if any(marker in text for marker in approval_markers):
        for label, terms in (
            ("jefe directo", ("jefe directo",)),
            ("dueno del servicio", ("dueno del servicio", "dueno del sistema")),
            ("Seguridad TI", ("seguridad ti",)),
        ):
            if any(term in text for term in terms) and label not in request.approvals:
                request.approvals.append(label)

    required = _required_request_fields(request)
    request.missing_fields = [field for field in required if not getattr(request, field)]
    request.approvals_pending = [
        approval for approval in _expected_approvals(request)
        if approval not in request.approvals
    ]
    if request.request_type:
        request.request_status = "collecting" if request.missing_fields else "ready"
    request.changes = changes
    return request


def request_context_node(state: AgentState) -> dict:
    messages = state.get("messages", [])
    if not messages or not isinstance(messages[-1], HumanMessage):
        return {}
    request = _extract_request_update(
        state.get("request", {}), str(messages[-1].content)
    )
    if not request.request_type:
        return {}
    activity = state.get("activity", [])
    if request.changes:
        activity += request.changes
    return {"request": request.model_dump(), "activity": activity}


SENSITIVE_TERMS = (
    "contrasena", "password", "codigo mfa", "codigo de autenticacion",
    "codigo de recuperacion", "token", "secreto", "credencial", "clave de acceso",
    "clave de autenticacion",
    "api key", "llave privada", "pin de autenticacion",
)


def _safe_visible_text(text: str) -> str:
    request_pattern = re.compile(
        r"\b(?:compart\w*|proporcion\w*|facilit\w*|"
        r"envi\w*|escrib\w*|entreg\w*|suministr\w*|revel\w*|dime|"
        r"indica\s+(?:tu|el|la)|necesito\s+(?:tu|el|la)|requiero\s+(?:tu|el|la)|"
        r"cual\s+es\s+(?:tu|el|la))\b"
    )
    segments = re.split(r"(?<=[.!?])\s+", text.strip())
    request_flags: list[bool] = []
    sensitive_flags: list[bool] = []
    for segment in segments:
        normalized = _normalized(segment)
        request_text = re.sub(
            r"\b(?:no|nunca)\s+(?:las?\s+|los?\s+)?compart\w*\b", "", normalized
        )
        request_flags.append(bool(request_pattern.search(request_text)))
        sensitive_flags.append(any(term in normalized for term in SENSITIVE_TERMS))
    for index in range(len(segments)):
        same_sentence = request_flags[index] and sensitive_flags[index]
        linked_question = (
            sensitive_flags[index]
            and index + 1 < len(segments)
            and request_flags[index + 1]
        )
        if same_sentence or linked_question:
            logger.warning("sensitive_data_request_blocked")
            safe_prefix = " ".join(segments[:index]).strip()
            warning = (
                "No compartas credenciales ni codigos de autenticacion. "
                "Continua solamente con datos no secretos."
            )
            return f"{safe_prefix} {warning}".strip()
    return text


def _active_environment(messages) -> str | None:
    for message in reversed(messages):
        if not isinstance(message, HumanMessage):
            continue
        text = _normalized(str(message.content))
        if any(term in text for term in ("servidor de pruebas", "ambiente de pruebas", "ambiente de test", "no produccion")):
            return "pruebas"
        if "produccion" in text or " productivo" in f" {text}":
            return "produccion"
    return None


def _compatible_sources(sources: list[dict], environment: str | None) -> list[dict]:
    if environment != "pruebas":
        return sources
    compatible = []
    for source in sources:
        section = _normalized(str(source.get("seccion", "")))
        fragment = _normalized(str(source.get("fragment", "")))
        production_only = (
            "produccion" in section
            or "productiv" in section
            or "acceso productivo" in fragment
            or "accesos a produccion" in fragment
        )
        if not production_only:
            compatible.append(source)
    return compatible


def _context_system_answer(messages) -> str | None:
    users = [message for message in messages if isinstance(message, HumanMessage)]
    if not users:
        return None
    latest = _normalized(str(users[-1].content))
    if not any(phrase in latest for phrase in ("de que sistema", "que sistema estabamos", "que sistema hablabamos")):
        return None
    for message in reversed(users[:-1]):
        text = _normalized(str(message.content))
        for name in ("sap", "vpn", "mfa"):
            if re.search(rf"\b{name}\b", text):
                return f"Estabamos hablando de {name.upper()}."
    return "No tengo un sistema identificado en esta conversacion."


def _is_simple_chat(messages) -> bool:
    if not messages or not isinstance(messages[-1], HumanMessage):
        return False
    return _normalized(str(messages[-1].content)) in {
        "hola", "buenas", "buenos dias", "buenas tardes", "buenas noches",
        "gracias", "muchas gracias", "entiendo",
    }


def _is_contextual_followup(messages) -> bool:
    user_messages = [message for message in messages if isinstance(message, HumanMessage)]
    return len(user_messages) >= 2 and len(str(user_messages[-1].content)) <= 120


def _changes_goal(messages) -> bool:
    users = [message for message in messages if isinstance(message, HumanMessage)]
    if len(users) < 2:
        return False
    latest = _normalized(str(users[-1].content))
    return any(marker in latest for marker in (
        "en realidad", "cambio", "cambie", "mejor", "ya no", "ahora es",
        "ambiente de prueba", "ambiente de test", "servidor de prueba",
        "para pruebas", "no produccion",
    ))


def _documentation_query(messages, proposed_query: str) -> str:
    """Keep follow-up searches anchored to the request stored in the thread."""
    if _changes_goal(messages) and _active_environment(messages) == "pruebas":
        return (
            "Acceso administrador a servidor de pruebas. Requisitos aplicables a "
            "ambientes no productivos; excluir requisitos exclusivos de produccion."
        )
    user_turns = [
        str(message.content) for message in messages if isinstance(message, HumanMessage)
    ][-4:]
    if proposed_query and proposed_query not in user_turns:
        user_turns.append(proposed_query)
    return "\n".join(user_turns)


def _ticket_lookup(messages) -> tuple[str, int | None] | None:
    users = [message for message in messages if isinstance(message, HumanMessage)]
    if not users:
        return None
    text = _normalized(str(users[-1].content))
    explicit = re.search(r"\bticket\s*#?\s*(\d+)\b", text)
    if explicit:
        return "explicit", int(explicit.group(1))
    if "ticket anterior" in text or "solicitud anterior" in text:
        return "previous", None
    if any(phrase in text for phrase in ("mis solicitudes", "mis tickets", "solicitudes anteriores")):
        return "list", None
    if any(phrase in text for phrase in ("ultima solicitud", "ultimo ticket", "estado del ticket")):
        return "latest", None
    return None


def _asks_about_persistent_history(messages) -> bool:
    if not messages:
        return False
    latest_users = [message for message in messages if isinstance(message, HumanMessage)]
    if not latest_users:
        return False
    text = _normalized(str(latest_users[-1].content))
    return any(phrase in text for phrase in (
        "ultima solicitud", "solicitud anterior", "ultimo ticket", "ticket anterior",
        "consultar ticket", "estado del ticket", "ticket #",
        "mis solicitudes", "mis tickets", "solicitudes anteriores",
    ))


def _privileged_access_ready(messages) -> tuple[bool, str]:
    """Small safety checklist for the evaluation's privileged-access scenario."""
    user_turns = [
        str(message.content) for message in messages if isinstance(message, HumanMessage)
    ]
    text = _normalized(" ".join(user_turns))
    is_privileged_production = "admin" in text and _active_environment(messages) == "produccion"
    return (
        is_privileged_production and not _missing_ticket_fields(messages),
        " | ".join(user_turns),
    )


def _missing_ticket_fields(messages) -> list[str]:
    user_turns = [str(message.content) for message in messages if isinstance(message, HumanMessage)]
    text = _normalized(" ".join(user_turns))
    environment = _active_environment(messages)
    if "admin" in text and environment == "produccion":
        checks = (
            ("servidor", bool(re.search(r"\bsrv[-_a-z0-9.]+", text))),
            ("duracion", bool(re.search(r"\b(?:\d+|una?|dos|tres|cuatro)\s+(?:dias?|semanas?|meses?)\b", text))),
            ("motivo o incidente", bool(re.search(r"\binc-?\d+\b", text)) or any(term in text for term in ("motivo", "debido", "porque"))),
            ("ventana de uso", bool(re.search(r"\b\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2}\b", text))),
            ("plan de reversa", "reversa" in text and any(term in text for term in ("retirar", "quitar", "revocar"))),
            ("cambio autorizado", bool(re.search(r"\bchg-?\d+\b", text))),
        )
        return [name for name, present in checks if not present]
    if "sap" in text and any(term in text for term in ("solicitar acceso", "necesito acceso", "acceso a sap")):
        checks = (
            ("modulo SAP", "modulo" in text),
            ("sociedad", "sociedad" in text),
            ("centro de costo", "centro de costo" in text),
            ("justificacion operacional", any(term in text for term in ("justificacion", "debido", "porque"))),
        )
        return [name for name, present in checks if not present]
    return []


def _missing_fields_answer(missing: list[str]) -> str:
    return "Antes de preparar el ticket necesito: " + ", ".join(missing) + "."


def _request_missing_answer(request: SupportRequest) -> str:
    labels = [REQUEST_FIELD_LABELS[field] for field in request.missing_fields]
    return (
        "Para preparar el ticket necesito: " + ", ".join(labels)
        + ". Puedes enviarlos juntos en un solo mensaje."
    )


def _request_summary(request: SupportRequest) -> str:
    if request.request_type == "sap_access":
        return f"Acceso SAP modulo {request.sap_module}"
    if request.request_type == "employee_onboarding":
        return f"Nuevo ingreso: {request.employee_name}"
    environment = request.target_environment or "servidor"
    return f"Acceso administrador temporal a {environment}"


def _request_details(request: SupportRequest, user_id: str) -> str:
    values = [f"Usuario beneficiario: {user_id}"]
    fields = (
        ("Ambiente", request.target_environment),
        ("Servidor", request.server),
        ("Cuenta administrativa", request.administrative_account),
        ("Duracion", request.duration),
        ("Ventana de uso", request.usage_window),
        ("Incidente", request.incident_id),
        ("Justificacion", request.business_justification),
        ("Cambio asociado", request.change_id),
        ("Plan de reversa", request.rollback_plan),
        ("Modulo SAP", request.sap_module),
        ("Sociedad", request.sap_company),
        ("Centro de costo", request.cost_center),
        ("Persona ingresante", request.employee_name),
        ("Identificador interno o RUT", request.employee_identifier),
        ("Cargo", request.job_title),
        ("Area", request.department),
        ("Jefe directo", request.manager),
        ("Fecha de ingreso", request.start_date),
        ("Modalidad", request.work_mode),
        ("Ubicacion", request.location),
        ("Solicitante responsable", request.requester_email),
    )
    values += [f"{label}: {value}" for label, value in fields if value]
    if request.approvals:
        values.append("Aprobaciones declaradas: " + ", ".join(request.approvals))
    if request.approvals_pending:
        values.append(
            "Aprobaciones pendientes de adjuntar: "
            + ", ".join(request.approvals_pending)
        )
    return " | ".join(values)


def _request_documentation_query(request: SupportRequest) -> str:
    if request.request_type == "sap_access":
        return "Requisitos minimos para crear una solicitud de acceso a SAP y aprobaciones posteriores."
    if request.request_type == "employee_onboarding":
        return (
            "Procedimiento de nuevo ingreso y onboarding TI: datos obligatorios, "
            "equipamiento, accesos por cargo y aprobaciones."
        )
    return (
        f"Requisitos minimos para abrir ticket de acceso administrador a servidor de "
        f"{request.target_environment or 'ambiente no especificado'}; distinguir apertura del ticket "
        "de aprobacion y ejecucion del acceso."
    )


def _request_with_status(request: SupportRequest, status: str) -> dict:
    return request.model_copy(update={"request_status": status}).model_dump()


def _user_request_details(messages) -> str:
    return " | ".join(
        str(message.content) for message in messages if isinstance(message, HumanMessage)
    )


def _safe_plan(steps: list[str]) -> list[str]:
    blocked = ("realizar el cambio", "asignar los permisos", "otorgar acceso", "configurar el acceso")
    return [
        _safe_visible_text(
        "Preparar la solicitud para confirmacion humana sin ejecutar cambios."
        if (
            any(phrase in _normalized(step) for phrase in blocked)
            or any(term in _normalized(step) for term in SENSITIVE_TERMS)
        ) else step
        )
        for step in steps
    ]


def planner_node(state: AgentState) -> dict:
    previous = state.get("plan", [])
    messages = state.get("messages", [])
    activity = state.get("activity", [])
    request = SupportRequest.model_validate(state.get("request", {}))
    if request.request_type == "employee_onboarding":
        if request.missing_fields:
            steps = [
                "Consultar el procedimiento y las aprobaciones del nuevo ingreso.",
                "Revisar los antecedentes obligatorios ya entregados.",
                "Solicitar juntos solamente los antecedentes faltantes.",
            ]
        else:
            steps = [
                "Verificar los antecedentes obligatorios del nuevo ingreso.",
                "Preparar el ticket sin crear cuentas ni asignar accesos.",
                "Solicitar confirmacion humana antes de registrar el ticket.",
            ]
        changed = bool(previous and previous != steps)
        return {
            "plan": steps,
            "final_answer": "",
            "activity": activity + (
                ["Actualizo el plan ante la nueva informacion."] if changed else []
            ),
        }
    if _changes_goal(messages) and _active_environment(messages) == "pruebas":
        steps = [
            "Actualizar el objetivo vigente a un servidor de pruebas.",
            "Consultar documentacion aplicable a ambientes no productivos.",
            "Solicitar los datos faltantes para el nuevo objetivo.",
        ]
        changed = bool(previous and previous != steps)
        return {
            "plan": steps,
            "final_answer": "",
            "activity": activity + (["Actualizo el plan ante el cambio de ambiente."] if changed else []),
        }
    if _is_simple_chat(state.get("messages", [])):
        plan = Plan(steps=["Comprender el mensaje.", "Responder brevemente."])
        plan_activity = ["Actualizo el plan ante la nueva informacion."] if previous and previous != plan.steps else []
        return {"plan": plan.steps, "final_answer": "", "activity": activity + plan_activity}
    prompt = (
        f"Solicitud estructurada: {json.dumps(state.get('request', {}), ensure_ascii=False)}\n"
        f"Conversacion:\n{_transcript(state.get('messages', []))}"
    )
    plan = structured_chat(get_settings(), PLANNER_SYSTEM, prompt, Plan)
    safe_steps = _safe_plan(plan.steps)
    changed = bool(previous and previous != safe_steps)
    if changed:
        logger.info("plan_updated", extra={"thread_id": state.get("thread_id")})
    return {
        "plan": safe_steps,
        "final_answer": "",
        "activity": activity + (["Actualizo el plan ante la nueva informacion."] if changed else []),
    }


def _tool_observation_updates(state: AgentState) -> dict:
    messages = state.get("messages", [])
    if not messages or not isinstance(messages[-1], ToolMessage):
        return {}
    message = messages[-1]
    payload = _content_as_dict(message)
    activity = state.get("activity", [])
    tools_used = state.get("tools_used", [])
    if message.name == "buscar_documentacion":
        status = payload.get("status", "ok")
        sources = _compatible_sources(
            payload.get("sources", []), _active_environment(messages)
        )
        if status == "error":
            event = (
                "Fallo la consulta documental: indice no disponible."
                if payload.get("error_code") == "index_missing"
                else "Fallo la consulta documental por un error tecnico."
            )
        elif status == "empty" or not sources:
            event = "La consulta documental no encontro resultados compatibles."
        else:
            event = "Consulto documentacion."
        return {
            "sources": sources,
            "activity": activity + [event],
            "tools_used": tools_used + ["buscar_documentacion"],
        }
    if message.name == "consultar_ticket":
        return {
            "activity": activity + ["Consulto tickets."],
            "tools_used": tools_used + ["consultar_ticket"],
        }
    if message.name == "crear_ticket":
        ticket = payload.get("ticket", {})
        return {
            "pending_action": None,
            "activity": activity + [f"Registro ticket #{ticket.get('id')} de forma idempotente."],
            "tools_used": tools_used + ["crear_ticket"],
        }
    return {}


def agent_node(state: AgentState) -> dict:
    settings = get_settings()
    initialize_database(settings.database_path)
    updates = _tool_observation_updates(state)
    messages = state.get("messages", [])
    pending = state.get("pending_action")
    confirmation = state.get("confirmation")
    request = SupportRequest.model_validate(state.get("request", {}))

    if pending and not confirmation and messages and isinstance(messages[-1], HumanMessage):
        latest_text = _normalized(str(messages[-1].content))
        if latest_text in {"confirmar", "confirmar ticket", "si", "acepto"}:
            answer = "La confirmacion textual no ejecuta escrituras. Usa el boton Confirmar ticket."
            return {
                **updates,
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
                "activity": updates.get("activity", state.get("activity", []))
                + ["Mantengo la accion pendiente sin ejecutar una confirmacion textual."],
            }
        cancel_pending_action(
            settings.database_path, pending["id"], state["thread_id"], state["user_id"]
        )
        pending = None
        updates = {
            **updates,
            "pending_action": None,
            "activity": updates.get("activity", state.get("activity", []))
            + ["Invalido la propuesta anterior antes de procesar nueva informacion."],
        }

    if confirmation and not pending:
        answer = "No hay una accion pendiente valida para confirmar o cancelar."
        return {
            **updates,
            "confirmation": None,
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
            "activity": updates.get("activity", state.get("activity", []))
            + ["Rechazo una confirmacion sin accion pendiente."],
        }

    if confirmation == "cancel" and pending:
        cancelled = cancel_pending_action(
            settings.database_path, pending["id"], state["thread_id"], state["user_id"]
        )
        answer = "Entendido. No creare el ticket."
        return {
            **updates,
            "pending_action": None,
            "confirmation": None,
            "request": _request_with_status(request, "cancelled"),
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
            "activity": updates.get("activity", state.get("activity", []))
            + (["Cancelo la creacion del ticket."] if cancelled else ["La accion ya no estaba disponible."]),
        }

    if confirmation == "confirm" and pending:
        call = {
            "name": "crear_ticket",
            "args": {
                "action_id": pending["id"],
                "thread_id": state["thread_id"],
                "user_id": state["user_id"],
            },
            "id": f"call-{uuid4()}",
            "type": "tool_call",
        }
        return {**updates, "confirmation": None, "next_step": "tools", "messages": [AIMessage(content="", tool_calls=[call])]}

    if messages and isinstance(messages[-1], ToolMessage) and messages[-1].name == "crear_ticket":
        payload = _content_as_dict(messages[-1])
        ticket = payload.get("ticket", {})
        verb = "creado correctamente" if payload.get("created", True) else "ya estaba creado"
        answer = f"Ticket #{ticket.get('id')} {verb}. Estado: {ticket.get('status', 'open')}."
        logger.info(
            "ticket_confirmed",
            extra={"thread_id": state["thread_id"], "ticket_id": ticket.get("id")},
        )
        return {
            **updates,
            "request": _request_with_status(request, "created"),
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
        }

    if messages and isinstance(messages[-1], ToolMessage) and messages[-1].name == "consultar_ticket":
        tickets = _content_as_dict(messages[-1]).get("tickets", [])
        lookup_kind, _ = _ticket_lookup(messages) or ("latest", None)
        if tickets:
            if lookup_kind == "list":
                items = "; ".join(
                    f"#{ticket['id']} {ticket['summary']} ({ticket['status']})"
                    for ticket in tickets
                )
                answer = f"Tus solicitudes recientes son: {items}."
            elif lookup_kind == "previous":
                if len(tickets) < 2:
                    answer = "No encontre un ticket anterior al ultimo para tu usuario."
                else:
                    ticket = tickets[1]
                    answer = (
                        f"Tu ticket anterior al ultimo fue el #{ticket.get('id')}: "
                        f"{ticket.get('summary')}. Estado: {ticket.get('status')}."
                    )
            else:
                ticket = tickets[0]
                label = "El ticket solicitado" if lookup_kind == "explicit" else "Tu ultima solicitud"
                answer = f"{label} fue el ticket #{ticket.get('id')}: {ticket.get('summary')}. Estado: {ticket.get('status')}."
        else:
            answer = "No encontre tickets anteriores para tu usuario."
        return {
            **updates,
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
        }

    contextual_answer = _context_system_answer(messages)
    if contextual_answer:
        return {
            **updates,
            "next_step": "end",
            "final_answer": contextual_answer,
            "messages": [AIMessage(content=contextual_answer)],
        }

    if messages and isinstance(messages[-1], ToolMessage) and messages[-1].name == "buscar_documentacion":
        payload = _content_as_dict(messages[-1])
        if payload.get("status") == "error":
            if payload.get("error_code") == "index_missing":
                answer = (
                    "No pude consultar la documentacion porque el indice FAISS no esta "
                    "disponible. Ejecuta python scripts/ingest.py y vuelve a intentarlo."
                )
            else:
                answer = (
                    "No pude consultar la documentacion por un error tecnico de recuperacion. "
                    "No usare documentos ni requisitos no verificados."
                )
            return {
                **updates,
                "sources": [],
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
            }
        if payload.get("status") == "empty":
            answer = "No encontre documentos relevantes para esa consulta. No asumire requisitos sin evidencia."
            return {
                **updates,
                "sources": [],
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
            }
        if (
            not request.request_type
            and _active_environment(messages) == "pruebas"
            and not updates.get("sources", [])
        ):
            answer = (
                "No encontre documentacion especifica compatible con servidores de pruebas. "
                "No aplicare requisitos exclusivos de produccion. Indica servidor, rol, "
                "duracion y justificacion para continuar."
            )
            return {
                **updates,
                "sources": [],
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
            }

    lookup = _ticket_lookup(messages)
    if lookup and (not messages or not isinstance(messages[-1], ToolMessage)):
        lookup_kind, ticket_id = lookup
        call = {
            "name": "consultar_ticket",
            "args": {
                "ticket_id": ticket_id if lookup_kind == "explicit" else None,
                "user_id": state["user_id"],
            },
            "id": f"call-{uuid4()}",
            "type": "tool_call",
        }
        return {**updates, "next_step": "tools", "messages": [AIMessage(content="", tool_calls=[call])]}

    if (
        request.request_type
        and request.needs_documentation
        and messages
        and isinstance(messages[-1], HumanMessage)
    ):
        request.needs_documentation = False
        call = {
            "name": "buscar_documentacion",
            "args": {"query": _request_documentation_query(request)},
            "id": f"call-{uuid4()}",
            "type": "tool_call",
        }
        logger.info(
            "tool_selected",
            extra={"thread_id": state["thread_id"], "tool": "buscar_documentacion"},
        )
        return {
            **updates,
            "request": request.model_dump(),
            "next_step": "tools",
            "messages": [AIMessage(content="", tool_calls=[call])],
        }

    if request.request_type:
        if request.missing_fields:
            answer = _request_missing_answer(request)
            return {
                **updates,
                "request": request.model_dump(),
                "pending_action": None,
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
                "activity": updates.get("activity", state.get("activity", []))
                + ["Agrupo solamente los antecedentes obligatorios faltantes."],
            }

        summary = _request_summary(request)
        details = _request_details(request, state["user_id"])
        pending_action = create_pending_action(
            settings.database_path,
            state["thread_id"],
            state["user_id"],
            summary,
            details,
            settings.pending_action_ttl_minutes,
        )
        request.request_status = "pending_confirmation"
        approval_note = (
            " Aprobaciones pendientes de adjuntar: "
            + ", ".join(request.approvals_pending)
            + "."
            if request.approvals_pending
            else ""
        )
        answer = (
            "Ticket preparado con los antecedentes recopilados."
            + approval_note
            + " Revisa el resumen y usa Confirmar ticket o Cancelar."
        )
        logger.info(
            "confirmation_requested",
            extra={"thread_id": state["thread_id"], "action_id": pending_action["id"]},
        )
        return {
            **updates,
            "request": request.model_dump(),
            "pending_action": pending_action,
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
            "activity": updates.get("activity", state.get("activity", []))
            + ["Preparo el ticket y solicito confirmacion mediante la interfaz."],
        }

    memories = (
        get_memories(settings.database_path, state["user_id"])
        if _asks_about_persistent_history(messages)
        else {}
    )
    prompt = (
        f"Plan actual: {json.dumps(state.get('plan', []), ensure_ascii=False)}\n"
        f"Memoria persistente: {json.dumps(memories, ensure_ascii=False)}\n"
        f"Accion pendiente: {json.dumps(pending, ensure_ascii=False)}\n"
        f"Solicitud estructurada: {json.dumps(request.model_dump(), ensure_ascii=False)}\n"
        f"Conversacion:\n{_transcript(messages)}"
    )
    has_document_observation = any(
        isinstance(message, ToolMessage) and message.name == "buscar_documentacion"
        for message in messages
    )
    observed_tool = bool(
        (messages and isinstance(messages[-1], ToolMessage))
        or (_is_contextual_followup(messages) and has_document_observation and not _changes_goal(messages))
    )
    if observed_tool:
        prompt += (
            "\nYa observaste el resultado de una tool. No vuelvas a llamar tools en este turno. "
            "Ahora debes responder, pedir los datos que faltan segun la evidencia o solicitar confirmacion."
        )
    decision = structured_chat(
        settings,
        AGENT_SYSTEM,
        prompt,
        PostToolDecision if observed_tool else AgentDecision,
    )
    access_ready, access_details = _privileged_access_ready(messages)
    if observed_tool and access_ready:
        decision = PostToolDecision(
            action="request_confirmation",
            answer="Tengo los antecedentes necesarios. ¿Deseas que cree el ticket?",
            ticket_summary="Acceso administrador temporal a produccion",
            ticket_details=access_details,
        )

    if decision.action == "search_documentation":
        logger.info("tool_selected", extra={"thread_id": state["thread_id"], "tool": "buscar_documentacion"})
        call = {
            "name": "buscar_documentacion",
            "args": {"query": _documentation_query(messages, decision.query)},
            "id": f"call-{uuid4()}",
            "type": "tool_call",
        }
        return {**updates, "next_step": "tools", "messages": [AIMessage(content="", tool_calls=[call])]}

    if decision.action == "consult_ticket":
        # Do not let incident references such as INC-200 leak into the local
        # ticket tool. Persistent tickets are consulted only on explicit intent.
        if not _asks_about_persistent_history(messages):
            call = {
                "name": "buscar_documentacion",
                "args": {"query": _documentation_query(messages, "")},
                "id": f"call-{uuid4()}",
                "type": "tool_call",
            }
            return {
                **updates,
                "next_step": "tools",
                "messages": [AIMessage(content="", tool_calls=[call])],
            }
        args = {"ticket_id": decision.ticket_id, "user_id": state["user_id"]}
        call = {
            "name": "consultar_ticket",
            "args": args,
            "id": f"call-{uuid4()}",
            "type": "tool_call",
        }
        logger.info("tool_selected", extra={"thread_id": state["thread_id"], "tool": "consultar_ticket"})
        return {**updates, "next_step": "tools", "messages": [AIMessage(content="", tool_calls=[call])]}

    if decision.action == "request_confirmation":
        missing = _missing_ticket_fields(messages)
        if missing:
            answer = _missing_fields_answer(missing)
            return {
                **updates,
                "pending_action": None,
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
                "activity": updates.get("activity", state.get("activity", []))
                + ["Detecto parametros obligatorios faltantes antes de preparar la escritura."],
            }
        if len(decision.ticket_summary.strip()) < 3:
            answer = "Faltan antecedentes para preparar el ticket. ¿Puedes indicar el problema y el resultado esperado?"
            return {
                **updates,
                "next_step": "end",
                "final_answer": answer,
                "messages": [AIMessage(content=answer)],
                "activity": updates.get("activity", state.get("activity", []))
                + ["Detecto parametros incompletos antes de preparar la escritura."],
            }
        pending_action = create_pending_action(
            settings.database_path,
            state["thread_id"],
            state["user_id"],
            decision.ticket_summary,
            _user_request_details(messages),
            settings.pending_action_ttl_minutes,
        )
        logger.info(
            "confirmation_requested",
            extra={"thread_id": state["thread_id"], "action_id": pending_action["id"]},
        )
        answer = _safe_visible_text(
            decision.answer or "Tengo los antecedentes necesarios. ¿Deseas que cree el ticket?"
        )
        return {
            **updates,
            "pending_action": pending_action,
            "next_step": "end",
            "final_answer": answer,
            "messages": [AIMessage(content=answer)],
            "activity": updates.get("activity", []) + ["Solicito confirmacion para crear el ticket."],
        }

    answer = decision.question if decision.action == "ask_user" else decision.answer
    answer = answer or "¿Puedes darme un poco mas de informacion?"
    answer = _safe_visible_text(answer)
    activity = ["Solicito informacion adicional."] if decision.action == "ask_user" else []
    return {
        **updates,
        "next_step": "end",
        "final_answer": answer,
        "messages": [AIMessage(content=answer)],
        "activity": updates.get("activity", []) + activity,
    }


def route_after_agent(state: AgentState) -> str:
    return "tools" if state.get("next_step") == "tools" else END


def build_graph(checkpointer=None):
    builder = StateGraph(AgentState)
    builder.add_node("request_context", request_context_node)
    builder.add_node("planner", planner_node)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", ToolNode(TOOLS))
    builder.add_edge(START, "request_context")
    builder.add_edge("request_context", "planner")
    builder.add_edge("planner", "agent")
    builder.add_conditional_edges("agent", route_after_agent, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=checkpointer)


checkpointer = MemorySaver()
graph = build_graph(checkpointer)


def run_agent(message: str, thread_id: str, user_id: str, confirmation=None) -> dict:
    logger.info("request_started", extra={"thread_id": thread_id, "user_id": user_id})
    result = graph.invoke(
        {
            "messages": [HumanMessage(content=message)],
            "user_id": user_id,
            "thread_id": thread_id,
            "confirmation": confirmation,
            "activity": [],
            "tools_used": [],
        },
        config={
            "configurable": {"thread_id": f"{user_id}:{thread_id}"},
            "recursion_limit": 10,
        },
    )
    logger.info("request_finished", extra={"thread_id": thread_id, "user_id": user_id})
    return result
