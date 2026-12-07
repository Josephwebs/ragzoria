# Ragzor Assistant

Ragzor es un asistente de Mesa de Ayuda TI. La EP1 respondia con un LLM y RAG;
la EP2 conserva ese trabajo y lo convierte en **un unico agente** capaz de
planificar, elegir tools, observar resultados, recordar contexto y solicitar
confirmacion antes de escribir un ticket.

## Evolucion EP1 → EP3

| Etapa | Capacidades |
|---|---|
| Ragzor EP1 | React + FastAPI + Ollama + RAG (bge-m3, FAISS, top 2 chunks) |
| Ragzor EP2 | EP1 + LangGraph + planner + 3 tools + memoria corta/larga + confirmacion humana |
| Ragzor EP3 | EP2 + OpenTelemetry + JSON logs + metricas + audit trail SHA-256 + dashboard React |

No se reemplazo el RAG: ahora esta encapsulado en `buscar_documentacion` y el
agente decide cuando usarlo.

## Arquitectura

```mermaid
flowchart TD
    UI[React: chat, evidencia y plan] --> API[FastAPI POST /api/chat]
    API --> P[planner: plan Pydantic de 2 a 4 pasos]
    P --> A[agent]
    A -->|necesita informacion externa| T[ToolNode]
    T -->|observacion| A
    A -->|faltan datos| Q[Pregunta al usuario]
    A -->|respuesta suficiente| R[Respuesta final]
    A -->|quiere escribir| C[Solicita confirmacion]
    C --> PA[(pending_actions)]
    PA -->|Confirmar usuario y thread| CT[crear_ticket]
    C -->|Cancelar| R
    CT --> DB[(tickets y memory)]
    DB --> A
```

Flujo principal: `React → FastAPI → LangGraph → planner → agent → tool → agent`.

## Las tres tools

1. `buscar_documentacion(query)`: reutiliza bge-m3, FAISS y el retriever EP1;
   devuelve hasta dos chunks compatibles (`RAG_MAX_DISTANCE=1.0`) y metadata
   para "Ver evidencia".
2. `consultar_ticket(ticket_id, user_id)`: consulta SQLite sin modificar datos.
3. `crear_ticket(action_id, thread_id, user_id)`: consume una propuesta
   persistida y crea como maximo un ticket. No recibe resumen ni detalles desde
   el LLM durante la confirmacion.

## Memoria y seguridad

- **Corto plazo:** `MemorySaver` conserva mensajes por la clave compuesta
  `user_id:thread_id`; no persiste tras reiniciar el backend.
- **Largo plazo:** `memory` mantiene el ultimo ticket y resumen; `tickets`
  conserva varias solicitudes y permite listarlas sin confundir IDs.
- **Recuperacion semantica:** corresponde al corpus documental FAISS con
  `bge-m3`; consultar tickets SQLite no se presenta como memoria semantica.
- **Confirmacion:** `pending_actions` guarda una propuesta inmutable con UUID,
  propietario, thread, estado y expiracion. Confirmar la consume dentro de la
  misma transaccion que crea el ticket; los reintentos devuelven el mismo ID.
- **Replanificacion:** el planner se ejecuta en cada turno, compara el plan
  anterior y registra el cambio en `activity`. Un cambio de objetivo habilita
  una nueva consulta documental.

El LLM sigue siendo `llama3:latest`. Como el cliente Ollama original no expone
tool calling nativo, planner y agente devuelven JSON validado con Pydantic;
LangGraph convierte la accion validada en llamadas reales de `ToolNode`. No se
muestra razonamiento interno.

## Requisitos e instalacion

- Python 3.11+
- Node.js 18+
- Ollama

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
npm --prefix frontend install
cp .env.example .env
ollama pull llama3
ollama pull bge-m3
```

## Preparar datos

Crear o actualizar el indice documental FAISS:

```bash
python scripts/ingest.py
```

Crear `ragzor.db` y tickets sinteticos para la demostracion:

```bash
python scripts/seed_database.py
```

SQLite crea `tickets`, `memory` y la tabla de control `pending_actions`.
El esquema se crea de forma compatible con bases existentes.

## Ejecutar

Terminal 1:

```bash
ollama serve
uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Terminal 2:

```bash
npm --prefix frontend run dev
```

Abrir `http://127.0.0.1:5173`. Tambien se puede usar `docker compose up --build`.

## Observabilidad EP3

La pestaña **Observabilidad** implementa el enfoque trabajado en las sesiones
12-14: eventos discretos JSON, un Root Span por solicitud y Child Spans para
Ollama/FAISS bajo OpenTelemetry, metricas agregadas y una cadena de auditoria
append-only enlazada con SHA-256.

Metricas disponibles:

- precision observada mediante feedback o contratos del benchmark;
- consistencia de resultado para solicitudes normalizadas repetidas;
- tasa y clasificacion de errores;
- latencia promedio, p50 y p95 total y por componente;
- success rate de cada componente instrumentado;
- CPU, RSS peak, tokens, token throughput y costo variable estimado;
- Hit Rate@2 del RAG desde la evaluacion reproducible;
- integridad de la cadena criptografica de auditoria.

La telemetria se guarda separada del negocio en
`backend/storage/observability.db`. Los logs JSON rotativos quedan en
`backend/storage/logs/ragzor.jsonl`. No se persisten prompts, respuestas,
`user_id` ni `thread_id`; los identificadores se reemplazan por hashes.

Endpoints:

```text
GET  /api/observability/summary?hours=24
GET  /api/observability/traces?limit=50
GET  /api/observability/metrics
GET  /api/observability/audit-integrity
POST /api/observability/feedback
```

Generar evidencia real repetible con Ollama:

```bash
python scripts/evaluate_rag.py
python scripts/benchmark_observability.py
```

Los resultados quedan en `evaluation/rag_results.json` y
`evaluation/observability_benchmark.json`. La guia tecnica y el guion de
demostracion estan en `docs/ep3_observabilidad.md`.

## API

`POST /api/chat`

```json
{
  "message": "Necesito acceso administrador a produccion por dos semanas",
  "thread_id": "demo-thread-1",
  "user_id": "ana"
}
```

Respuesta resumida:

```json
{
  "answer": "¿Cual es el servidor exacto y la justificacion?",
  "thread_id": "demo-thread-1",
  "trace_id": "4b8364336a5d088e00b053c2358c6eca",
  "plan": ["Consultar politicas.", "Revisar datos faltantes."],
  "sources": [],
  "needs_confirmation": false,
  "pending_action": null,
  "activity": ["Consulto documentacion."],
  "tools_used": ["buscar_documentacion"]
}
```

Para confirmar, el mismo thread envia:

```json
{
  "message": "Confirmar ticket",
  "thread_id": "demo-thread-1",
  "user_id": "ana",
  "confirmation": "confirm"
}
```

## Estado LangGraph

El estado se mantiene tipado y acotado: `messages`, `user_id`, `plan`,
`sources`, `request`, `pending_action`, `final_answer`, `activity`,
`tools_used`, `confirmation` y el siguiente paso interno. Los mensajes usan el
reducer oficial `add_messages`.

## Archivos principales

- `backend/app/agent/graph.py`: StateGraph, nodos, edges y MemorySaver.
- `backend/app/agent/state.py`: estado y salidas Pydantic.
- `backend/app/agent/tools.py`: las tres tools.
- `backend/app/agent/memory.py`: SQLite para tickets y memoria persistente.
- `backend/app/retrievers/faiss_retriever.py`: retriever EP1 reutilizado.
- `frontend/src/components/ChatWindow.tsx`: evidencia, plan y confirmacion.
- `backend/app/observability/service.py`: OTel, metricas, logs JSON y audit trail.
- `frontend/src/components/ObservabilityDashboard.tsx`: dashboard EP3.
- `scripts/benchmark_observability.py`: benchmark repetible con Ollama real.
- `docs/ep2_agente.md`: guia tecnica para estudiar y presentar.
- `docs/ep3_observabilidad.md`: arquitectura, metricas y guion de EP3.
- `docs/eft_reporte_validacion.md`: auditoria, resultados y veredicto EFT.
- `docs/eft_matriz_rubrica.md`: cobertura tecnica IE1-IE15.
- `docs/eft_guion_demo.md`: recorrido reproducible para la defensa.
- `docs/eft_manual_demostracion.md`: manual visual, pasos y flujo archivo por archivo.
- `docs/eft_defensa_tecnica.md`: explicaciones y preguntas tecnicas.
- `docs/eft_prompt_maestro_chatgpt.md`: transferencia para crear el informe.

## Pruebas

```bash
python3 -m pytest -q
npm --prefix frontend run build
python3 scripts/evaluate_rag.py       # requiere Ollama e indice
python3 scripts/smoke_chat.py         # requiere Ollama e indice
python3 scripts/benchmark_observability.py  # requiere backend en puerto 8000
```

E2E completo con una SQLite aislada (mantener este backend en otra terminal):

```bash
DATABASE_PATH=/tmp/ragzor_e2e.db \
OBSERVABILITY_DATABASE_PATH=/tmp/ragzor_e2e_observability.db \
OBSERVABILITY_LOG_PATH=/tmp/ragzor_e2e.jsonl \
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8001
```

```bash
DATABASE_PATH=/tmp/ragzor_e2e.db \
RAGZOR_QA_API=http://127.0.0.1:8001 \
python3 scripts/qa_e2e.py
```

Resultados EFT verificados el 6 de diciembre de 2026:

- Pytest: 45/45 PASS.
- Build React: PASS.
- Smoke Ollama: 8/8 PASS.
- E2E Ollama: 17/17 PASS.
- Benchmark de observabilidad: 9/9 PASS por corrida.
- RAG Hit Rate@2: 13/13 = 100%; baseline EFT separado: 12/13 = 92,3%.
- Persistencia despues de reinicio: PASS.
- Validacion real de chat y dashboard React: PASS.

La suite cubre grafo, RAG, memoria corta, aislamiento por usuario,
replanificacion, propiedad de tickets, varias solicitudes, confirmacion,
cancelacion, expiracion, reemplazo, idempotencia, prompt injection y privacidad
de logs. Los resultados completos estan en `docs/eft_reporte_validacion.md`.

## Limitaciones

- `user_id` llega desde el cliente para la demostracion: separa datos, pero no
  reemplaza autenticacion ni autorizacion corporativa.
- `MemorySaver` es volatil y solo sirve durante la vida del proceso.
- Ollama y el indice FAISS deben estar disponibles para las pruebas reales.
- La memoria persistente de solicitudes es relacional, no una segunda memoria
  vectorial. Se evito agregar infraestructura que no aporta a la EP2.
- El dashboard requiere interacciones reales o el benchmark para mostrar una
  muestra estadistica; no presenta precision o consistencia inventadas.
