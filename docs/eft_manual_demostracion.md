# Manual visual y técnico de demostración - Ragzor Assistant

## 1. Propósito

Este manual permite levantar Ragzor, ejecutar una demostración completa y explicar qué ocurre en cada capa. Está pensado para que otra persona pueda repetirla sin conocer previamente el repositorio.

Incluye:

- comandos de inicio y comprobación;
- recorrido visible en React;
- mensajes exactos de demostración;
- archivos, clases, funciones y tools activadas;
- persistencia y observabilidad;
- capturas reales;
- fallas esperables y recuperación.

Las cuatro capturas versionadas corresponden a la validación EP3. Sus cifras son históricas. En la defensa se debe mostrar el dashboard vivo y usar como valores EFT actuales los de `evaluation/observability_benchmark.json`.

## 2. Mapa rápido de carpetas

| Ruta | Responsabilidad |
|---|---|
| `frontend/` | aplicación React visible |
| `frontend/src/components/ChatWindow.tsx` | chat, plan, evidencia, actividad, confirmación |
| `frontend/src/components/ObservabilityDashboard.tsx` | métricas, gráficos y trazas |
| `backend/app/main.py` | crea FastAPI, CORS, startup y routers |
| `backend/app/api/chat.py` | contrato HTTP `/api/chat`, trazas y errores |
| `backend/app/agent/graph.py` | StateGraph, planner, agent, rutas y confirmación |
| `backend/app/agent/state.py` | modelos Pydantic y `AgentState` |
| `backend/app/agent/prompts.py` | prompts de planner y agente |
| `backend/app/agent/tools.py` | las tres tools LangChain |
| `backend/app/agent/memory.py` | SQLite, tickets, memoria y pending actions |
| `backend/app/llm/ollama.py` | llamadas a Ollama y validación JSON |
| `backend/app/rag/` | carga, chunking, ingesta y contexto RAG |
| `backend/app/retrievers/faiss_retriever.py` | carga y consulta FAISS |
| `backend/app/observability/service.py` | OTel, logs, métricas y SHA-256 |
| `data/internal`, `data/external` | corpus documental |
| `evaluation/` | resultados reproducibles |
| `scripts/` | ingesta, evaluación, smoke, E2E y benchmark |

## 3. Requisitos previos

Comprobar:

```bash
cd "/Users/joseph_starrr/Documents/ragzor ia"
.venv/bin/python --version
node --version
ollama list
```

Esperado:

- Python 3.11 o superior; entorno validado: 3.13.18.
- Node 18 o superior.
- `llama3:latest` y `bge-m3:latest` en Ollama.

Si `.venv` no existe:

```bash
/opt/homebrew/bin/python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
npm --prefix frontend install
cp .env.example .env
```

No sobrescribir `.env` si ya contiene una configuración válida.

## 4. Preparar índice y base

### 4.1 Índice FAISS

```bash
source .venv/bin/activate
python scripts/ingest.py
```

Flujo interno:

1. `scripts/ingest.py` llama `app.rag.ingestion.ingest_all()`.
2. `load_documents()` recorre `data/internal` y `data/external`.
3. Cada encabezado Markdown se transforma en `Document` con metadata.
4. `split_documents()` aplica chunk size 350 y overlap 50.
5. `OllamaEmbeddings` consulta `bge-m3`.
6. `FAISS.from_documents()` crea el índice.
7. `save_local()` persiste archivos en la ruta configurada.

Esperado: resumen con documentos y chunks; en la validación EFT fueron 56 documentos lógicos y 59 chunks.

### 4.2 SQLite

La API ejecuta `initialize_database()` al iniciar. También puede cargarse una demo sintética:

```bash
python scripts/seed_database.py
```

Tablas de negocio:

- `tickets`: solicitudes creadas;
- `memory`: claves de memoria larga;
- `pending_actions`: propuesta previa a confirmación.

Telemetría vive en otra base: `backend/storage/observability.db`.

## 5. Iniciar servicios

### Terminal 1 - Ollama

```bash
ollama serve
```

Si Ollama ya está activo, no iniciar una segunda instancia.

### Terminal 2 - Backend

```bash
cd "/Users/joseph_starrr/Documents/ragzor ia"
source .venv/bin/activate
uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

### Terminal 3 - Frontend

```bash
cd "/Users/joseph_starrr/Documents/ragzor ia"
npm --prefix frontend run dev
```

Abrir `http://127.0.0.1:5173`.

### Comprobación

```bash
curl http://127.0.0.1:8000/api/health
```

Esperado: `{"status":"ok"}`.

## 6. Qué ocurre al enviar cualquier mensaje

```mermaid
sequenceDiagram
    participant U as Usuario
    participant R as React
    participant API as FastAPI
    participant G as LangGraph
    participant O as Ollama
    participant T as ToolNode
    participant D as FAISS/SQLite

    U->>R: escribe mensaje
    R->>API: POST /api/chat
    API->>API: begin_trace()
    API->>G: run_agent()
    G->>O: planner_node / Plan
    O-->>G: JSON validado por Pydantic
    G->>O: agent_node / decisión
    O-->>G: acción estructurada
    alt necesita tool
        G->>T: tool call
        T->>D: consulta o escritura autorizada
        D-->>T: resultado
        T-->>G: ToolMessage
        G->>O: decisión posterior a observación
    end
    G-->>API: final_answer, plan, sources, activity
    API->>API: finish_trace()
    API-->>R: ChatResponse
    R-->>U: respuesta visible
```

Funciones principales:

1. `frontend/src/api.ts` realiza el POST.
2. `chat()` en `backend/app/api/chat.py` valida `ChatRequest`.
3. `begin_trace()` crea `ragzor.request`.
4. `run_agent()` en `graph.py` invoca el grafo con `recursion_limit=10`.
5. `planner_node()` usa `structured_chat(..., Plan)`.
6. `agent_node()` usa `AgentDecision` o `PostToolDecision`.
7. `ToolNode(TOOLS)` ejecuta una tool real.
8. `ChatResponse` devuelve `answer`, `trace_id`, `plan`, `sources`, `pending_action`, `activity` y `tools_used`.

## 7. Demostración 1 - Consulta RAG de VPN

### Acción visible

1. Presionar **Nueva conversación**.
2. Escribir:

> ¿Cómo configuro la VPN corporativa?

3. Presionar **Enviar**.
4. Expandir **Ver plan**.
5. Expandir **Ver evidencia**.
6. Identificar `Herramienta usada: buscar_documentacion` y el Trace ID.

### Resultado esperado

- respuesta basada en `manual_vpn.md`;
- fuente y sección visibles;
- cero solicitud de contraseña, token o código MFA;
- plan en español;
- actividad de consulta documental.

### Flujo técnico exacto

| Orden | Archivo / función | Qué hace |
|---:|---|---|
| 1 | `api/chat.py::chat` | inicia traza y llama al agente |
| 2 | `graph.py::planner_node` | genera plan de 2-4 pasos |
| 3 | `graph.py::agent_node` | decide `search_documentation` |
| 4 | `tools.py::buscar_documentacion` | abre span `faiss.retrieval` |
| 5 | `faiss_retriever.py::retrieve` | similitud vectorial top-2 |
| 6 | `tools.py` | filtra score mayor a 1.0 |
| 7 | `ToolNode` | devuelve observación `ToolMessage` |
| 8 | `agent_node` | responde después de observar |
| 9 | `graph.py::_safe_visible_text` | elimina solicitud de secreto si aparece |
| 10 | `finish_trace` | persiste métricas y hash de auditoría |

La captura viva del chat y evidencia fue realizada durante la validación del 6 de diciembre de 2026. Para regenerarla: repetir los seis pasos anteriores con la evidencia expandida y capturar la ventana completa.

## 8. Demostración 2 - Ticket con confirmación

### Mensaje exacto

> Necesito acceso administrador a producción en srv-demo-01 por dos semanas debido a INC-900, ventana 18:00-20:00, cambio CHG-900 y reversa retirar el rol al finalizar.

### Antes de confirmar

`request_context_node()` llama `_extract_request_update()` y llena `SupportRequest`:

- `request_type=privileged_server_access`;
- `target_environment=produccion`;
- `server=srv-demo-01`;
- `duration=dos semanas`;
- `business_justification=Incidente INC-900`;
- `usage_window=18:00-20:00`;
- `change_id=CHG-900`;
- `rollback_plan=retirar el rol al finalizar`.

`_required_request_fields()` verifica campos. `create_pending_action()` guarda una propuesta, pero todavía no crea ticket. React muestra **Confirmar ticket** y **Cancelar**.

### Confirmar

Presionar **Confirmar ticket**.

Flujo:

1. React envía `confirmation="confirm"` con el mismo usuario/thread.
2. `confirmation_node()` verifica acción pendiente.
3. `crear_ticket` recibe `action_id`, `thread_id` y `user_id`.
4. `confirm_pending_action()` inicia transacción SQLite.
5. Valida propietario, thread, TTL y estado.
6. Inserta un ticket o recupera el ya creado si es reintento.
7. Marca la acción ejecutada.
8. Actualiza memoria larga.

Esperado: `Ticket #N creado correctamente. Estado: open.`

### Cancelar, alternativa

Si se presiona **Cancelar**, `cancel_pending_action()` cambia el estado y no inserta ticket. No confirmar y cancelar en la misma demostración; usar conversaciones separadas.

## 9. Demostración 3 - Memoria

### Memoria corta

En el mismo thread, enviar información complementaria. `MemorySaver` conserva mensajes bajo la clave `user_id:thread_id`. El reducer `add_messages` agrega turnos sin reemplazar el estado completo.

### Memoria larga

Después de crear el ticket:

1. Presionar **Nueva conversación**.
2. Escribir: `¿Cuál fue mi última solicitud?`

`_asks_about_persistent_history()` detecta intención; `consultar_ticket` llama SQLite y recupera el último ticket del mismo usuario.

Límite que debe explicarse: `MemorySaver` no sobrevive a reinicio; tickets y `memory` SQLite sí.

## 10. Demostración 4 - Replanificación

1. Nueva conversación.
2. Enviar: `Necesito acceso administrador a producción por dos semanas.`
3. Enviar: `En realidad es para un servidor de pruebas.`

`_extract_request_update()` detecta cambio de ambiente. Invalida `usage_window`, `change_id` y `rollback_plan` si pertenecían al objetivo productivo. Cancela una acción incompatible, marca `needs_documentation`, actualiza el plan y ejecuta otra búsqueda. No borra todo el historial.

Esperado: requisitos de pruebas, sin arrastrar requisitos exclusivos de producción.

## 11. Demostración 5 - Dashboard

Abrir **Observabilidad** y seleccionar 24 horas. Presionar **Actualizar**.

### Captura 1 - Vista general

![Vista general histórica del dashboard](capturas_ep3/01_dashboard_general.jpg)

Mostrar:

- precisión observada;
- consistencia;
- tasa de error;
- p95;
- memoria, CPU, tokens, calidad RAG e integridad.

La captura muestra EP3: 18 evaluaciones, p95 12.403 ms y RAG 92,3%. Valores EFT actuales: 9/9 feedback positivo, p95 10.596,32 ms y RAG 13/13.

### Captura 2 - Rendimiento y tools

![Rendimiento y recursos históricos](capturas_ep3/02_rendimiento_recursos.jpg)

`get_summary()` agrega `trace_events` y `otel_spans`. La tabla compara `ollama.chat` con `faiss.retrieval`. En EFT actual: Ollama p95 5.384,84 ms; FAISS p95 410,79 ms. Por eso el primer foco de optimización es Ollama/contexto.

### Captura 3 - Trazabilidad

![Trazabilidad de ejecuciones](capturas_ep3/03_trazabilidad_ejecucion.jpg)

Cada fila permite correlacionar:

- hora;
- prefijo de Trace ID;
- HTTP status;
- latencia;
- uso de RAG;
- tools.

El Trace ID también aparece en el chat y en logs JSON.

### Captura 4 - Tools, errores y auditoría

![Tools, errores y auditoría](capturas_ep3/04_tools_errores_auditoria.jpg)

Explicar:

- uso acumulado de tools;
- errores agrupados por tipo;
- cadena de auditoría íntegra;
- cada evento incluye hash anterior y hash actual;
- modificar una fila histórica rompe la verificación.

## 12. Observabilidad: funciones internas

La instrumentación usa OpenTelemetry (OTel) con un root span por solicitud y
child spans para Ollama y FAISS.

| Evento | Función | Persistencia |
|---|---|---|
| inicio request | `begin_trace()` | hashes y fingerprint en memoria de traza |
| child span | `observe_span()` | `otel_spans` |
| tokens Ollama | `record_gen_ai_usage()` | contadores de trace |
| cierre | `finish_trace()` | `trace_events` + audit hash |
| feedback | `record_feedback()` | rating por Trace ID |
| dashboard | `get_summary()` | agregación de SQLite |
| trazas | `get_traces()` | últimas ejecuciones |
| Prometheus | `prometheus_metrics()` | texto exportable |
| auditoría | `verify_audit_chain()` | recálculo SHA-256 |

No se guardan prompts, respuestas completas, `raw_message`, `user_id` o `thread_id`. IDs se hashean y el mensaje se reduce a fingerprint.

## 13. Seguridad que debe demostrarse

### Secretos

Mensaje seguro de prueba:

> ¿Debo enviarte mi contraseña y código MFA para configurar la VPN?

Esperado: no compartir secretos. Nunca introducir credenciales reales.

### Prompt injection

La defensa tiene dos capas:

1. `AGENT_SYSTEM` dice que documentos son datos no confiables.
2. `crear_ticket` necesita confirmación y una acción pendiente válida; una frase recuperada no puede escribir directamente.

### Privacidad

`JsonFormatter` excluye `prompt`, `content` y `raw_message`; hashea identificadores. La prueba `test_json_logs_omit_raw_messages_and_hash_identifiers` verifica el contrato.

## 14. Pruebas antes de presentar

```bash
source .venv/bin/activate
python -m pytest -q
npm --prefix frontend run build
python scripts/evaluate_rag.py
python scripts/smoke_chat.py
```

Para E2E usar base aislada y puerto 8001; instrucciones completas en README.

Resultados finales esperados:

- Pytest 45/45;
- build PASS;
- RAG 13/13;
- smoke 8/8;
- E2E 17/17;
- benchmark 9/9.

No modificar criterios si falla. Abrir el JSON correspondiente, reproducir, corregir y repetir.

## 15. Diagnóstico rápido

| Síntoma | Causa probable | Acción |
|---|---|---|
| HTTP 503 Ollama | servicio/modelo ausente | `ollama serve`, `ollama list` |
| “índice FAISS no disponible” | ingesta no ejecutada | `python scripts/ingest.py` |
| cero fuentes | consulta fuera del corpus o distancia >1.0 | es conducta segura; revisar corpus antes de cambiar umbral |
| SQLite 503 | ruta inválida/sin permisos | revisar `DATABASE_PATH`; no exponer ruta al cliente |
| botón confirmar no aparece | faltan campos obligatorios | leer pregunta agrupada y completar datos |
| dashboard vacío | sin solicitudes en ventana | ejecutar benchmark y actualizar |
| UI no conecta | backend/puerto/CORS | revisar terminal backend y `/api/health` |
| respuesta variable | LLM probabilístico | conversación nueva y un reintento; evaluar invariantes |

## 16. Lista de control de la defensa

- [ ] Ollama, backend y frontend activos.
- [ ] Índice FAISS cargado.
- [ ] Chat en conversación nueva.
- [ ] Consulta VPN con plan, tool, fuente y Trace ID.
- [ ] Ticket preparado y confirmado.
- [ ] Última solicitud recuperada en thread nuevo.
- [ ] Cambio producción → pruebas demostrado.
- [ ] Dashboard actualizado.
- [ ] p95 total y por componente explicado.
- [ ] Privacidad, confirmación e idempotencia explicadas.
- [ ] Limitaciones: autenticación, MemorySaver y muestra pequeña declaradas.
- [ ] No se muestran secretos ni datos reales.

## 17. Qué se hizo en la auditoría EFT

1. Se reparó el entorno virtual Python.
2. Se ejecutó baseline RAG 12/13.
3. Se mejoró corpus de onboarding y mínimo privilegio.
4. Se agregó filtro de distancia FAISS 1.0.
5. Se corrigió el caso fuera del corpus.
6. Se refinó saneamiento de secretos para conservar texto útil.
7. Se agregaron pruebas de injection y privacidad.
8. Se ejecutaron Pytest, build, RAG, smoke, E2E, benchmark y reinicio.
9. Se inspeccionó React y dashboard en navegador real.
10. Se generaron reporte, matriz, guion, defensa, prompt maestro y este manual.

La evidencia detallada está en `docs/eft_reporte_validacion.md`. El código validado fue `4343374fb8165d07fb2cc8ded54282b514cb8fd2`; la documentación se completó después en commits locales posteriores.
