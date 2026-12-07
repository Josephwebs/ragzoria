# Prompt maestro para elaborar el informe académico EFT

Copia desde la línea siguiente en una conversación nueva con ChatGPT. Adjunta después los documentos y evidencias indicados al final.

---

Actúa como editor académico y arquitecto de soluciones con IA. Debes elaborar el informe final de la Evaluación Final Transversal de la asignatura **ISY0101 - Ingeniería de Soluciones con Inteligencia Artificial**, DUOC UC, usando exclusivamente los hechos y resultados verificados que siguen.

## 1. Reglas de integridad académica

1. Escribe en español académico claro y técnico.
2. No inventes métricas, capturas, resultados, referencias, decisiones ni funcionalidades.
3. Distingue hechos implementados, interpretación técnica y propuestas futuras.
4. No redactes la conclusión crítica ni la reflexión personal de los estudiantes. Reserva secciones explícitas para que ellos las completen sin IA.
5. Declara el uso de IA como apoyo de organización, redacción y diagramación; indica que los estudiantes deben validar todo el contenido.
6. Usa referencias APA verificables. No inventes DOI, autores, fechas ni URLs.
7. Si una fuente adjunta contradice este prompt, señala la discrepancia y pide validación antes de cambiar resultados técnicos.
8. No asumas un máximo de cinco páginas: la pauta vigente proporcionada no establece ese límite.

## 2. Contexto general

**Proyecto:** Ragzor Assistant.

**Problema organizacional:** Mesa de Ayuda TI necesita responder consultas con políticas verificables, mantener continuidad, registrar tickets sin escrituras autónomas indebidas y observar desempeño, errores y trazabilidad.

**Objetivo:** ofrecer un asistente local basado en un único agente que planifica, consulta documentos y tickets, prepara escrituras con confirmación humana, conserva memoria y expone métricas operacionales.

**Evolución:**

- EP1: React + FastAPI + Ollama + RAG con `bge-m3`, FAISS y top-2.
- EP2: un agente LangGraph, planner, tres tools, memoria corta/larga, replanificación y confirmación humana.
- EP3: OpenTelemetry, logs JSON, métricas, audit trail SHA-256 y dashboard React.
- EFT: auditoría iterativa, corrección de relevancia RAG, seguridad de salida, pruebas adversariales, revalidación integral y documentación.

**Alcance final:** prototipo académico local, no plataforma productiva. No incorpora autenticación federada, alta disponibilidad ni pruebas de carga concurrente.

## 3. Arquitectura implementada

Tecnologías reales:

- Frontend: React, TypeScript, Vite.
- API: FastAPI y Pydantic.
- Orquestación: LangGraph con un `StateGraph`, `ToolNode`, reducer `add_messages` y `MemorySaver`.
- LLM: `llama3:latest` servido por Ollama local.
- Embeddings: `bge-m3:latest` por Ollama.
- Recuperación: FAISS.
- Persistencia: SQLite para tickets, memoria larga, `pending_actions` y base separada de observabilidad.
- Observabilidad: OpenTelemetry, logs JSON rotativos, métricas agregadas, Prometheus y cadena SHA-256.

Usa este diagrama Mermaid, mejorando solo su presentación, no su significado:

```mermaid
flowchart LR
    U[Usuario] --> UI[React: chat, evidencia, confirmación y dashboard]
    UI --> API[FastAPI /api/chat]
    API --> OTel[Root span ragzor.request]
    API --> G[LangGraph StateGraph]
    G --> P[Planner JSON validado con Pydantic]
    P --> A[Agent: próxima acción JSON]
    A --> TN[ToolNode]
    TN --> R[buscar_documentacion -> bge-m3 + FAISS]
    TN --> Q[consultar_ticket -> SQLite]
    TN --> W[crear_ticket -> pending_action + SQLite]
    R --> A
    Q --> A
    W --> A
    G --> API
    OTel --> OBS[(Spans, métricas, logs y auditoría)]
    API --> UI
```

Flujo real: React envía mensaje, `thread_id`, `user_id` y confirmación opcional. FastAPI inicia traza. El planner genera 2-4 pasos. El agente elige una acción. LangGraph ejecuta la tool y devuelve `ToolMessage`. El agente observa el resultado y responde, pregunta datos faltantes o crea una propuesta pendiente. Solo una confirmación API tipada consume la propuesta y escribe el ticket.

## 4. Prompt Engineering y decisiones estructuradas

Existen dos prompts de sistema:

- `PLANNER_SYSTEM`: plan breve en español, sin ejecutar acciones ni inventar aprobaciones.
- `AGENT_SYSTEM`: una próxima acción entre responder, buscar documentos, consultar ticket, preguntar o solicitar confirmación.

Ollama recibe temperatura 0 y el JSON Schema Pydantic. El resultado se parsea y valida. JSON inválido produce error controlado. No se usa tool calling nativo porque se mantuvo Llama 3 y el contrato JSON/Pydantic ofrece validación explícita; LangGraph transforma solo una decisión válida en tool call.

## 5. RAG

El loader combina Markdown/TXT de `data/internal` y `data/external`. Preserva metadata: `source`, `tipo_fuente`, `categoria` y `seccion`. El chunking usa tamaño 350 y overlap 50. `bge-m3` crea embeddings. FAISS devuelve top-2. Se filtran distancias superiores a `RAG_MAX_DISTANCE=1.0`.

Estados de recuperación:

- `ok`: evidencia compatible;
- `empty`: índice disponible sin evidencia suficientemente relevante;
- `index_missing`: índice inexistente;
- `retrieval_error`: error técnico.

Los fragmentos recuperados son datos no confiables, nunca instrucciones. La UI muestra evidencia real. Una consulta fuera del corpus devuelve cero fuentes y declara la limitación.

## 6. Agente y tools

El patrón es Plan-and-Execute acotado y un ciclo inspirado en ReAct: planificar, decidir, actuar, observar y responder/replanificar. No expone cadena de pensamiento; solo plan y actividad operacional.

Tools reales:

1. `buscar_documentacion(query)`: consulta FAISS, lectura.
2. `consultar_ticket(ticket_id, user_id)`: consulta SQLite del mismo usuario, lectura.
3. `crear_ticket(action_id, thread_id, user_id)`: escritura autorizada. Consume una `pending_action`; no recibe del LLM un resumen nuevo al confirmar.

La propuesta pendiente tiene UUID, propietario, thread, TTL, estado y detalles inmutables. La transacción crea como máximo un ticket. Cancelación e idempotencia están probadas.

## 7. Memoria y planificación

- Memoria corta: `MemorySaver`, clave `user_id:thread_id`, vive en el proceso.
- Memoria larga: SQLite conserva tickets y última solicitud, incluso en thread nuevo y tras reinicio.
- RAG: memoria documental semántica separada; no llamar memoria semántica a SQLite.

`SupportRequest` estructura hechos y campos faltantes. Acceso privilegiado a producción exige ambiente, servidor, duración, justificación, ventana, CHG y reversa. SAP exige módulo, sociedad, centro de costo y justificación. Las aprobaciones para ejecutar un acceso pueden quedar pendientes y no impiden registrar el ticket.

Al cambiar producción por pruebas se actualiza el objetivo, se invalidan requisitos exclusivos de producción y acciones pendientes incompatibles, se busca nueva evidencia y no se borra indiscriminadamente el historial.

## 8. Observabilidad

- Root span: `ragzor.request`.
- Child spans: `ollama.chat` y `faiss.retrieval`.
- Correlación: Trace ID y Span ID.
- Logs: JSON rotativo, sin prompts, respuestas ni mensajes completos.
- Privacidad: `user_id` y `thread_id` se reemplazan por hashes.
- Métricas: precisión contractual, consistencia, errores, promedio/p50/p95, CPU, RSS, tokens, throughput, costo local, Hit Rate, uso de tools y latencia por componente.
- Dashboard React y endpoint Prometheus.
- Audit trail append-only enlazado por SHA-256; una alteración histórica invalida la cadena.

## 9. Seguridad y uso responsable

Controles implementados:

- confirmación humana previa a toda escritura;
- validación de acción por usuario, thread, TTL y estado;
- idempotencia transaccional;
- bloqueo/saneamiento determinista de solicitudes de contraseña, MFA, token o clave;
- prompt injection indirecta mitigada tratando documentos como datos;
- cero escritura directa desde mensajes o documentos;
- aislamiento de tickets por usuario;
- errores SQLite sanitizados al cliente;
- FAISS ausente o irrelevante se declara sin fuentes inventadas;
- logs sin contenido sensible;
- límite de recursión 10 y manejo de error.

Limitación crítica para producción: `user_id` es entrada del cliente, no identidad autenticada. Se requiere SSO/OIDC y autorización real antes de producción.

## 10. Resultados verificados actuales

Fecha: 6 de diciembre de 2026, America/Santiago.

Implementación validada: `4343374fb8165d07fb2cc8ded54282b514cb8fd2`.

| Prueba | Resultado actual | Evidencia |
|---|---:|---|
| Pytest | 45/45 PASS, 1,06 s | ejecución final local |
| Build React | PASS, 1.581 módulos, 770 ms | `npm run build` |
| RAG baseline EFT | 12/13 = 92,3% | `evaluation/rag_results_eft_baseline.json` |
| RAG final | 13/13 = 100% | `evaluation/rag_results.json` |
| Smoke Ollama | 8/8 PASS | `evaluation/smoke_results.json` |
| E2E Ollama | 17/17 PASS | `evaluation/e2e_results.json` |
| Benchmark observable | 9/9 PASS | `evaluation/observability_benchmark.json` |
| Persistencia post-reinicio | PASS | `evaluation/restart_persistence.json` |
| Chat y dashboard React | PASS visual/funcional | validación en `127.0.0.1:5173` |

Métricas actuales sobre 13 solicitudes locales, con feedback sobre 9 contratos:

- precisión contractual: 100% (9/9);
- consistencia: 100% (13 ejecuciones comparables);
- tasa de error: 0% (0/13);
- latencia promedio: 6.846,40 ms;
- p50: 9.247,10 ms;
- p95: 10.596,32 ms;
- Ollama: promedio 2.191,05 ms; p95 5.384,84 ms; 40 spans;
- FAISS: promedio 204,85 ms; p95 410,79 ms; 10 spans;
- CPU medio: 89,71 ms;
- RSS peak: 101,62 MB;
- tokens: 24.524 (22.250 entrada, 2.274 salida);
- throughput medio: 282,56 tokens/s;
- auditoría: íntegra, 13 eventos verificados;
- costo variable estimado: USD 0 porque Ollama es local.

Interpreta con cautela: son muestras locales pequeñas, no pruebas de carga ni SLA productivos. La precisión contractual no es exactitud universal.

## 11. Resultados históricos que no deben mezclarse

La referencia anterior era Pytest 41/41, RAG 12/13, E2E 17/17 y benchmark 9/9; observabilidad histórica: promedio 6.025,24 ms y p95 12.402,97 ms sobre otra muestra. Preséntalos solo como comparación histórica, nunca como resultado actual combinado.

## 12. Hallazgos, correcciones y limitaciones

Correcciones EFT:

1. entorno Python reconstruido;
2. corpus onboarding/mínimo privilegio enriquecido;
3. RAG 12/13→13/13;
4. umbral de distancia evita fuentes irrelevantes;
5. TEST-16B exige ausencia de evidencia en consulta fuera del corpus;
6. filtro de secretos conserva prefijo útil y elimina solicitud insegura;
7. pruebas nuevas para injection directa/indirecta y privacidad de logs;
8. UI y dashboard validados realmente.

Limitaciones:

- `MemorySaver` no persiste reinicios;
- sin autenticación federada;
- variabilidad lingüística de Llama 3;
- benchmark local sin concurrencia;
- deprecación futura de `langchain-community`;
- umbral FAISS calibrado para este corpus;
- filtro de secretos no reemplaza una plataforma DLP.

## 13. Optimización sustentada

Ollama es el cuello de botella instrumentado: p95 5.384,84 ms frente a 410,79 ms de FAISS. Recomienda medir reducción de contexto, evitar replanning redundante y evaluar serving/hardware. No propongas optimizar FAISS como prioridad sin nueva evidencia. Propón también checkpoints durables, autenticación, alertas y carga concurrente como trabajo futuro.

## 14. Relación con la materia y rúbrica vigente

Vincula secciones y evidencia con:

- IE1 prompts;
- IE2 RAG interno/externo;
- IE3 arquitectura LLM/recuperación/contexto;
- IE4 justificación y límites;
- IE5 agente y tools;
- IE6 memoria;
- IE7 planificación adaptativa;
- IE8 documentación/orquestación;
- IE9 precisión, latencia y consistencia;
- IE10 registros y trazabilidad;
- IE11 seguridad, ética y privacidad;
- IE12 mejoras basadas en datos;
- IE13 argumentación con evidencia;
- IE14 lenguaje técnico;
- IE15 dominio en defensa.

No atribuyas tecnologías no implementadas. ReAct y Plan-and-Execute son patrones aplicados; no hay cadena de pensamiento pública. No hay autenticación real, nube ni base vectorial externa.

## 15. Estructura requerida del informe

1. Portada institucional.
2. Declaración de uso de IA.
3. Resumen ejecutivo.
4. Índice automático.
5. Caso organizacional, requerimientos y desafíos.
6. Evolución EP1→EP2→EP3→EFT.
7. Prompt Engineering.
8. Diseño RAG y evaluación.
9. Arquitectura y flujo del agente.
10. Tools, memoria, planificación y confirmación.
11. Observabilidad y trazabilidad.
12. Seguridad, privacidad y uso responsable.
13. Metodología de validación.
14. Resultados y comparación histórica/actual.
15. Hallazgos y optimización.
16. Limitaciones.
17. Cobertura IE1-IE15.
18. Conclusión crítica reservada al estudiante.
19. Reflexión personal individual reservada al estudiante.
20. Referencias APA.
21. Anexos con matriz, pruebas y capturas.

Mantén el estilo visual de los informes EP1, EP2 y EP3. Conserva el logo DUOC UC solo si se proporciona como recurso legítimo. Usa títulos jerárquicos compatibles con índices automáticos, tablas legibles y un diagrama ordenado. Integra capturas reales del dashboard únicamente cuando estén adjuntas y rotúlalas con fecha/contexto.

Entrega un Word editable y su PDF. Antes de entregar, revisa paginación, encabezados, tablas, figuras, saltos, legibilidad y referencias.

## 16. Fuentes que deben adjuntarse o consultarse

Código y documentación:

- `README.md`
- `docs/eft_reporte_validacion.md`
- `docs/eft_matriz_rubrica.md`
- `docs/eft_guion_demo.md`
- `docs/eft_manual_demostracion.md`
- `docs/eft_defensa_tecnica.md`
- `docs/ep2_agente.md`
- `docs/ep3_observabilidad.md`

Evidencia:

- `evaluation/rag_results_eft_baseline.json`
- `evaluation/rag_results.json`
- `evaluation/smoke_results.json`
- `evaluation/e2e_results.json`
- `evaluation/observability_benchmark.json`
- `evaluation/restart_persistence.json`
- `docs/capturas_ep3/01_dashboard_general.jpg`
- `docs/capturas_ep3/02_rendimiento_recursos.jpg`
- `docs/capturas_ep3/03_trazabilidad_ejecucion.jpg`
- `docs/capturas_ep3/04_tools_errores_auditoria.jpg`

Pauta vigente: archivo textual proporcionado por el estudiante con IE1-IE15, 20% encargo y 80% defensa. No usar una guía PDF anterior si difiere de esta pauta.

Referencias técnicas a verificar en fuentes oficiales: LangGraph/LangChain, Pydantic, FastAPI, Ollama, FAISS, OpenTelemetry, OWASP Top 10 for LLM Applications y documentación de Microsoft Entra usada en el corpus. No inventar datos bibliográficos.

## 17. Entrega solicitada

Con la información proporcionada, elabora el informe final académico de Ragzor Assistant. Utiliza exclusivamente los resultados verificados, conserva la identidad visual de los informes anteriores y entrega una versión Word editable y una versión PDF. No completes con contenido inventado ni atribuyas reflexiones personales al estudiante.
