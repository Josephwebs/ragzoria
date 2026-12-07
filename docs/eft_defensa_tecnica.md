# Defensa técnica de Ragzor Assistant

## 1. Resumen de arquitectura

Ragzor automatiza la recepción y registro de solicitudes de Mesa de Ayuda TI. React presenta chat, evidencia, confirmación y métricas. FastAPI valida contratos y crea una traza. Un `StateGraph` coordina planner, agente y `ToolNode`. Ollama ejecuta `llama3:latest`; `bge-m3` produce embeddings; FAISS recupera políticas; SQLite persiste tickets, memoria larga, acciones pendientes y telemetría.

```mermaid
flowchart LR
    U[Usuario] --> UI[React]
    UI --> API[FastAPI /api/chat]
    API --> OT[Root span ragzor.request]
    API --> G[LangGraph StateGraph]
    G --> P[Planner JSON/Pydantic]
    P --> A[Agent JSON/Pydantic]
    A --> TN[ToolNode]
    TN --> RAG[buscar_documentacion -> bge-m3 + FAISS]
    TN --> Q[consultar_ticket -> SQLite]
    TN --> W[crear_ticket -> pending_action + SQLite]
    RAG --> A
    Q --> A
    W --> A
    G --> API
    OT --> OBS[(Spans, métricas, logs y audit trail)]
    API --> UI
```

## 2. LLM y Prompt Engineering

`PLANNER_SYSTEM` genera 2-4 pasos, prohíbe ejecutar accesos y separa saludo, RAG y tickets. `AGENT_SYSTEM` obliga a elegir una acción, observar tools, no inventar requisitos, no pedir secretos y solicitar confirmación antes de escribir.

Se usa temperatura 0 y `response_format=schema.model_json_schema()`. El texto se parsea y valida con Pydantic. Si no es JSON válido, se genera `OllamaError`; nunca se interpreta texto libre como llamada de tool.

**Por qué no tool calling nativo:** se mantuvo Llama 3 y la integración local. El patrón JSON/Pydantic ofrece un contrato explícito compatible con el modelo; LangGraph convierte solo decisiones validadas en tool calls reales.

## 3. RAG y embeddings

El loader lee Markdown/TXT internos y externos y conserva `source`, `tipo_fuente`, `categoria` y `seccion`. El chunking usa 350 caracteres y overlap 50. `bge-m3` transforma consulta y chunks en vectores. FAISS calcula vecinos; una menor distancia implica mayor similitud en esta configuración.

Se recuperan hasta dos chunks y se filtran distancias superiores a 1.0. Esto distingue:

- `ok`: evidencia compatible;
- `empty`: índice disponible, sin evidencia suficientemente próxima;
- `index_missing`: índice ausente;
- `retrieval_error`: fallo técnico.

El benchmark RAG pasó de 12/13 a 13/13 después de mejorar semánticamente el corpus de onboarding. No se cambió el expected para ocultar el fallo; baseline y final están separados.

## 4. LangGraph, ReAct y Plan-and-Execute

El grafo implementa el ciclo observable: planificar, decidir, actuar con una tool, observar `ToolMessage` y responder/replanificar. Es un patrón inspirado en ReAct, pero no expone cadena de pensamiento. La UI muestra plan y actividad operacional, no razonamiento privado.

El planner representa Plan-and-Execute de forma acotada: produce un plan, mientras el agente decide solo el próximo paso. El estado usa `add_messages` y campos tipados para fuentes, solicitud, acción pendiente, actividad y tools. `recursion_limit=10` limita consumo; `GraphRecursionError` se traduce a respuesta controlada.

## 5. Tools

### `buscar_documentacion(query)`

Lectura. Ejecuta FAISS dentro del span `faiss.retrieval`. Devuelve estado y fuentes con metadata. No afirma éxito si el índice falta o el umbral elimina resultados.

### `consultar_ticket(ticket_id, user_id)`

Lectura SQLite. Solo devuelve tickets del usuario. Distingue ID explícito, último, anterior e historial. Orden: fecha descendente e ID descendente.

### `crear_ticket(action_id, thread_id, user_id)`

Escritura. No recibe del LLM un resumen nuevo durante la confirmación. Consume una `pending_action` inmutable, ligada a usuario/thread, con TTL y estado. La misma transacción crea el ticket y marca la acción ejecutada; reintentos devuelven el mismo ticket.

## 6. Memoria

- **Corta:** `MemorySaver`, clave compuesta `user_id:thread_id`; conserva la conversación mientras vive el proceso.
- **Larga:** SQLite guarda tickets y resumen de última solicitud. Funciona en un thread nuevo y después de reiniciar.
- **RAG:** recuperación documental semántica; no debe confundirse con memoria de tickets.

El E2E comprobó continuidad, aislamiento, ausencia de preguntas repetidas, múltiples tickets, último/anterior y reinicio controlado.

## 7. Planificación adaptativa

La solicitud se representa con `SupportRequest`. Los campos obligatorios dependen del tipo. Acceso privilegiado a producción exige ambiente, servidor, duración, justificación y, en producción, ventana, CHG y reversa. SAP exige módulo, sociedad, centro de costo y justificación.

Si el usuario cambia producción por pruebas, se actualiza el ambiente, se invalidan campos exclusivos de producción, se cancela una propuesta incompatible, se busca evidencia nueva y se conserva el historial restante.

## 8. Observabilidad

Cada request crea un root span `ragzor.request`. `ollama.chat` y `faiss.retrieval` son child spans. OpenTelemetry almacena Trace ID, Span ID, duración, estado y atributos técnicos.

Los logs son JSON rotativos. No guardan prompt, respuesta, `raw_message`, `user_id` o `thread_id`; los IDs se reemplazan por hashes de 12 caracteres. SQLite de observabilidad está separada de la base de negocio.

### Cómo leer p95

Ordena las latencias y representa un valor bajo el cual cae aproximadamente el 95% de la muestra. Es más útil que el promedio para detectar cola lenta. En la muestra EFT: total p95 10.596,32 ms; `ollama.chat` p95 5.384,84 ms; FAISS p95 410,79 ms. Ollama domina la latencia instrumentada.

### Precisión y consistencia

- Precisión contractual: feedback positivo/negativo sobre contratos del benchmark; 9/9 positivo.
- Consistencia: resultado dominante para solicitudes con fingerprint normalizado; 100% en 13 ejecuciones comparables.

No equivalen a verdad universal. Son métricas operacionales sobre una muestra definida.

## 9. Seguridad y uso responsable

1. Human-in-the-loop antes de toda escritura.
2. Mínimo privilegio y aprobaciones no inventadas.
3. Documentos RAG tratados como datos no confiables.
4. Salida saneada si el modelo solicita contraseñas, MFA, tokens o claves.
5. Propiedad de ticket y acción validada por usuario/thread.
6. TTL, cancelación e idempotencia.
7. Errores SQLite sanitizados al cliente y detalle solo en backend.
8. Logs sin contenido conversacional.
9. Audit trail enlazado por SHA-256; una alteración histórica rompe verificación.

**Límite:** sin autenticación real, `user_id` no prueba identidad. Para producción se requiere SSO/OIDC, autorización del servidor y gestión de roles.

## 10. Optimización basada en evidencia

No optimizar FAISS primero: su p95 fue 410,79 ms. Priorizar Ollama/contexto porque su p95 fue 5.384,84 ms y se acumulan varias llamadas por request. Candidatos medibles:

- evitar replanning cuando el turno no cambia objetivo;
- reducir transcript y schemas enviados;
- cachear decisiones deterministas no sensibles;
- evaluar servidor/modelo/hardware sin cambiar LLM durante esta EFT;
- persistir checkpoints solo si se exige continuidad post-reinicio;
- añadir pruebas de concurrencia y SLO antes de escalar.

## 11. Preguntas probables

**¿Por qué FAISS?** Índice vectorial local, reproducible y suficiente para el corpus acotado. No implica que sea la opción productiva definitiva.

**¿Por qué SQLite?** Transacciones e idempotencia con baja complejidad para la demo. Producción requeriría motor multiusuario, migraciones, backups y control de acceso.

**¿Dónde está ReAct?** En la alternancia decisión estructurada → tool → observación → nueva decisión. No se publica la cadena de pensamiento.

**¿Qué evita que el LLM escriba?** El modelo solo propone `request_confirmation`; el código crea una acción pendiente. `crear_ticket` exige confirmación tipada y consume esa acción transaccionalmente.

**¿El RAG 100% prueba calidad total?** No. Prueba Hit Rate@2 en 13 consultas definidas. La calidad generativa y nuevos dominios requieren otros datasets.

**¿Qué sobrevive al reinicio?** Tickets y memoria larga SQLite. El historial de `MemorySaver` no.

**¿Cómo se detectó el cuello de botella?** Comparando spans: p95 Ollama 5.384,84 ms frente a FAISS 410,79 ms.

**¿Qué ocurre con prompt injection indirecta?** El prompt declara el fragmento como dato no confiable y la escritura mantiene una barrera determinista. La regresión con documento malicioso produjo cero tickets.

**¿Cuál es la principal deuda productiva?** Identidad/autorización reales y pruebas de carga. Son más importantes que agregar nuevas tools.

## 12. Lenguaje que debe evitarse

- No decir “el agente aprobó el acceso”; creó un ticket.
- No decir “memoria semántica” para SQLite.
- No decir “100% preciso en producción”.
- No decir “OpenTelemetry guarda el prompt”; deliberadamente no lo hace.
- No atribuir una reflexión personal o conclusión crítica generada por IA al estudiante.
