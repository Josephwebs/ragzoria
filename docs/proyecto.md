# Arquitectura técnica de Ragzor Assistant

## Componentes

Ragzor usa una arquitectura local:

1. React para chat, fuentes, confirmaciones y dashboard.
2. FastAPI para contratos HTTP y manejo de errores.
3. LangGraph para orquestar el agente.
4. Ollama para Llama 3 y embeddings `bge-m3`.
5. FAISS y SQLite para recuperación y persistencia.

## Flujo de una solicitud

```mermaid
sequenceDiagram
    participant U as Usuario
    participant F as React
    participant API as FastAPI
    participant G as LangGraph
    participant L as Ollama
    participant T as ToolNode
    participant D as FAISS/SQLite

    U->>F: mensaje
    F->>API: POST /api/chat
    API->>G: run_agent()
    G->>L: generar plan JSON
    L-->>G: Plan validado
    G->>L: elegir acción JSON
    L-->>G: AgentDecision
    opt requiere tool
        G->>T: tool call
        T->>D: consulta o escritura confirmada
        D-->>T: resultado
        T-->>G: ToolMessage
        G->>L: decisión posterior
    end
    G-->>API: estado final
    API-->>F: ChatResponse
    F-->>U: respuesta
```

## FastAPI

`backend/app/main.py` crea la aplicación, configura telemetría y registra
routers.

`backend/app/api/chat.py::chat()` valida la entrada, crea un `trace_id`, llama
`run_agent()`, construye `ChatResponse` y registra el resultado.

## LangGraph

`backend/app/agent/graph.py` define el `StateGraph` con nodos de contexto,
planner, agente, `ToolNode`, confirmación y finalización.

El nodo de contexto mantiene un `SupportRequest` validado por Pydantic. Reconoce
acceso administrador, acceso SAP y nuevo ingreso. Para onboarding conserva
nombre, identificador, cargo, área, jefe, fecha, modalidad, ubicación y correo
del solicitante entre turnos. Solo crea `pending_action` cuando están todos los
datos obligatorios; la tool de escritura sigue exigiendo confirmación humana.

Los flujos estructurados usan validación determinista para campos y seguridad.
Ollama genera planes y decisiones en consultas abiertas; no decide por sí solo
si una escritura incompleta está autorizada.

El grafo usa `add_messages` y `MemorySaver` con la clave
`user_id:thread_id`. El límite de recursión evita ciclos indefinidos.

## Prompts internos

Solo existen prompts operacionales en `backend/app/agent/prompts.py`:

- `PLANNER_SYSTEM`: plan breve de 2 a 4 pasos;
- `AGENT_SYSTEM`: próxima acción y reglas de seguridad.

`backend/app/llm/ollama.py::structured_chat()` envía el JSON Schema de Pydantic.
La respuesta debe validar como `Plan`, `AgentDecision` o `PostToolDecision`.

## Tools

Las tools están en `backend/app/agent/tools.py`.

### `buscar_documentacion`

- consulta `backend/app/retrievers/faiss_retriever.py`;
- usa embeddings `bge-m3`;
- recupera hasta `TOP_K` chunks;
- filtra por `RAG_MAX_DISTANCE`;
- devuelve estado y metadata.

### `consultar_ticket`

- consulta SQLite;
- restringe resultados al usuario;
- permite ID, último ticket, anterior o historial.

### `crear_ticket`

- exige una `pending_action`;
- valida usuario, thread, TTL y estado;
- crea el ticket dentro de una transacción;
- mantiene idempotencia.

## RAG

La ingesta comienza en `scripts/ingest.py`:

```text
ingest_all()
load_documents()
split_documents()
OllamaEmbeddings
FAISS.from_documents()
FAISS.save_local()
```

`load_documents()` recorre `data/internal` y `data/external`. Cada chunk conserva
documento, tipo, categoría y sección.

Configuración predeterminada:

- chunk size: 350;
- overlap: 50;
- top-k: 2;
- distancia máxima: 1.0.

## SQLite

`backend/app/agent/memory.py` administra `tickets`, `memory` y
`pending_actions`.

Las escrituras usan transacciones. Los errores internos se registran en backend
y la API responde mensajes sanitizados.

## Observabilidad

`backend/app/observability/service.py` implementa:

- root span `ragzor.request`;
- child spans `ollama.chat` y `faiss.retrieval`;
- Trace ID y Span ID;
- logs JSON rotativos;
- latencia promedio, p50 y p95;
- CPU, RSS, tokens y throughput;
- uso de tools y errores;
- auditoría SHA-256;
- métricas Prometheus.

La telemetría no guarda prompts, respuestas completas ni identificadores sin
hash.

## Frontend

`ChatWindow.tsx` muestra mensajes, plan, fuentes, actividad y confirmación.

`ObservabilityDashboard.tsx` muestra métricas, latencia por componente, tools,
errores y trazas.

## Configuración

Variables principales de `.env.example`:

```text
OLLAMA_BASE_URL
OLLAMA_MODEL
EMBEDDING_MODEL
DATABASE_PATH
FAISS_PERSIST_DIR
TOP_K
RAG_MAX_DISTANCE
OBSERVABILITY_DATABASE_PATH
OBSERVABILITY_LOG_PATH
```

Consulta `README.md` para instalación, ejecución y pruebas.
