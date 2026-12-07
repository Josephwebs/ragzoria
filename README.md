# Ragzor Assistant

Asistente local de Mesa de Ayuda TI construido con React, FastAPI, LangGraph,
Ollama, FAISS y SQLite.

Ragzor puede consultar documentación, revisar tickets y crear un ticket después
de una confirmación explícita. Incluye memoria conversacional, persistencia y
observabilidad.

Flujos estructurados incluidos:

- nuevo ingreso u onboarding TI;
- acceso administrador temporal a servidores;
- acceso SAP.

En esos flujos Ragzor reúne los campos obligatorios, prepara una acción
pendiente y nunca escribe el ticket antes de pulsar **Confirmar ticket**.

## Requisitos

- Python 3.11 o superior.
- Node.js 18 o superior.
- Ollama.

```bash
ollama pull llama3
ollama pull bge-m3
```

## Instalación

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
npm --prefix frontend install
cp .env.example .env
```

Si `.env` ya existe, no lo reemplaces.

## Preparar datos

```bash
source .venv/bin/activate
python scripts/ingest.py
```

Opcionalmente, crear tickets sintéticos:

```bash
python scripts/seed_database.py
```

## Ejecutar

Terminal 1:

```bash
ollama serve
```

Terminal 2:

```bash
source .venv/bin/activate
uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Terminal 3:

```bash
npm --prefix frontend run dev
```

Abrir `http://127.0.0.1:5173`.

Alternativa:

```bash
docker compose up --build
```

## Arquitectura

```mermaid
flowchart TD
    UI[React] --> API[FastAPI /api/chat]
    API --> G[LangGraph StateGraph]
    G --> P[Planner Pydantic]
    P --> A[Agent Pydantic]
    A --> T[ToolNode]
    T --> R[buscar_documentacion: FAISS]
    T --> Q[consultar_ticket: SQLite]
    T --> W[crear_ticket: SQLite]
    R --> A
    Q --> A
    W --> A
    API --> O[OpenTelemetry y logs JSON]
```

Flujo:

```text
React → FastAPI → LangGraph → planner → agent → tool → agent → respuesta
```

Los prompts internos están únicamente en
`backend/app/agent/prompts.py`. Se usan para planificar y elegir la siguiente
acción.

## Tools

1. `buscar_documentacion(query)`: consulta FAISS con embeddings `bge-m3`.
2. `consultar_ticket(ticket_id, user_id)`: consulta tickets SQLite.
3. `crear_ticket(action_id, thread_id, user_id)`: consume una acción pendiente
   confirmada y crea como máximo un ticket.

## Memoria y persistencia

- `MemorySaver`: historial corto por `user_id:thread_id`.
- `tickets`: solicitudes persistentes.
- `memory`: memoria larga.
- `pending_actions`: propuestas de escritura con UUID, usuario, thread y TTL.
- `observability.db`: trazas y métricas separadas de la base de negocio.

Los archivos se crean bajo `backend/storage/` salvo que `.env` configure otra
ruta.

## Observabilidad

La pestaña **Observabilidad** muestra latencia, errores, consistencia, feedback,
tokens, CPU, memoria, uso de tools, trazas e integridad de auditoría.

```text
GET  /api/observability/summary?hours=24
GET  /api/observability/traces?limit=50
GET  /api/observability/metrics
GET  /api/observability/audit-integrity
POST /api/observability/feedback
```

## API principal

`POST /api/chat`

```json
{
  "message": "Necesito acceso administrador a producción",
  "thread_id": "thread-1",
  "user_id": "ana"
}
```

Confirmación:

```json
{
  "message": "Confirmar ticket",
  "thread_id": "thread-1",
  "user_id": "ana",
  "confirmation": "confirm"
}
```

### Demostración de nuevo ingreso

Primer mensaje:

```text
El lunes entra Camila como analista contable. Necesito iniciar su onboarding TI y crear la solicitud.
```

Completar antecedentes:

```text
RUT 18.765.432-1, area Finanzas, jefe directo Daniela Perez, fecha de ingreso 9 de diciembre de 2026, modalidad hibrida, ubicacion Santiago y solicitante responsable rrhh@empresa.cl.
```

Ragzor consulta `procedimiento_nuevo_ingreso.md`, prepara el ticket y muestra
los botones de confirmación. La escritura SQLite ocurre solo después de pulsar
**Confirmar ticket**.

## Archivos principales

- `backend/app/main.py`: aplicación FastAPI.
- `backend/app/api/chat.py`: endpoint del chat.
- `backend/app/agent/graph.py`: grafo del agente.
- `backend/app/agent/state.py`: estado y decisiones Pydantic.
- `backend/app/agent/prompts.py`: prompts internos.
- `backend/app/agent/tools.py`: tools.
- `backend/app/agent/memory.py`: SQLite y acciones pendientes.
- `backend/app/llm/ollama.py`: cliente de Ollama.
- `backend/app/rag/`: carga, chunking e ingesta.
- `backend/app/observability/service.py`: trazas, métricas y logs.
- `frontend/src/components/ChatWindow.tsx`: chat.
- `frontend/src/components/ObservabilityDashboard.tsx`: dashboard.
- `docs/proyecto.md`: arquitectura detallada.

## Pruebas

```bash
source .venv/bin/activate
python -m pytest -q
npm --prefix frontend run build
python scripts/evaluate_rag.py
python scripts/smoke_chat.py
```

Benchmark con el backend activo:

```bash
python scripts/benchmark_observability.py
```

E2E con SQLite aislada:

```bash
DATABASE_PATH=/tmp/ragzor_e2e.db \
OBSERVABILITY_DATABASE_PATH=/tmp/ragzor_e2e_observability.db \
OBSERVABILITY_LOG_PATH=/tmp/ragzor_e2e.jsonl \
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8001
```

En otra terminal:

```bash
DATABASE_PATH=/tmp/ragzor_e2e.db \
RAGZOR_QA_API=http://127.0.0.1:8001 \
python scripts/qa_e2e.py
```

## Limitaciones

- `user_id` no reemplaza autenticación corporativa.
- `MemorySaver` no persiste después de reiniciar el backend.
- Ollama y FAISS deben estar disponibles.
- La calidad del RAG depende del corpus y su configuración.
