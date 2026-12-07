# Matriz de cobertura de la rúbrica EFT

Fuente vigente: pauta textual entregada por el estudiante el 6 de diciembre de 2026. Esta matriz demuestra cobertura técnica; no predice una calificación.

| IE | Requisito resumido | Implementación real | Evidencia verificable | Estado / pendiente |
|---|---|---|---|---|
| IE1 | Prompts ajustados al requerimiento | `PLANNER_SYSTEM` separa planificación; `AGENT_SYSTEM` restringe acciones, RAG, secretos y confirmación. Salidas JSON a temperatura 0. | `backend/app/agent/prompts.py`, `backend/app/llm/ollama.py`, tests de decisiones y secretos. | Cumple técnicamente. Explicar por qué hay dos prompts y reglas deterministas. |
| IE2 | RAG con fuentes internas y externas | Loader recorre `data/internal` y `data/external`; chunking 350/50, embeddings `bge-m3`, FAISS top-2 y umbral 1.0. | `evaluation/rag_results.json`: 13/13; UI muestra fuente, sección y fragmento. | Cumple en corpus controlado. No generalizar 100% fuera del dataset. |
| IE3 | Arquitectura LLM, recuperación y contexto | React → FastAPI → StateGraph → planner/agent/ToolNode → Ollama, FAISS o SQLite; estado Pydantic y memoria. | README, `backend/app/agent/graph.py`, E2E 17/17. | Cumple. Mostrar diagrama y límites de cada almacenamiento. |
| IE4 | Justificación de diseño, trazabilidad y límites | Llama 3 local por continuidad; JSON/Pydantic porque el modelo no ofrece tool calling nativo confiable; SQLite/FAISS por alcance académico; OTel para trazabilidad. | `docs/eft_defensa_tecnica.md`, métricas y limitaciones del reporte. | Preparado. La justificación oral debe usar evidencia, no preferencias personales inventadas. |
| IE5 | Tools de consulta, escritura y razonamiento | `buscar_documentacion`, `consultar_ticket`, `crear_ticket`; llamadas reales mediante `ToolNode`; planner y agente estructurados. | TEST-02/03/07/13/14, `tools_used`, tabla de uso de tools. | Cumple. Aclarar que el razonamiento es decisión estructurada, no una tool aparte. |
| IE6 | Memoria y continuidad | `MemorySaver` por `user_id:thread_id`; SQLite para tickets/memoria larga; orden estable de último/anterior. | TEST-05, 11-15; `restart_persistence.json`. | Cumple para alcance. Checkpoint corto no persiste reinicios. |
| IE7 | Planificación y decisiones adaptativas | Plan 2-4 pasos, rutas condicionales, datos faltantes por tipo, cambio producción→pruebas e invalidación selectiva. | TEST-04/05/06/15 y campo `activity`. | Cumple. Llama puede variar redacción; invariantes críticos están en código. |
| IE8 | Documentación de orquestación | README, guías EP2/EP3 y documentos EFT conectan módulos con flujo organizacional. | `docs/eft_reporte_validacion.md`, `docs/eft_defensa_tecnica.md`, `docs/eft_guion_demo.md`. | Cumple. Mantener rutas y métricas sincronizadas. |
| IE9 | Precisión, latencia y consistencia | Feedback contractual, fingerprint normalizado, p50/p95, spans, recursos y dashboard. | Benchmark 9/9; precisión 100% n=9, consistencia 100% n=13, p95 10.596,32 ms. | Cumple en muestra local pequeña. |
| IE10 | Logs y trazabilidad para fallas/mejoras | JSON rotativo, `trace_id`, root/child spans, errores por tipo, auditoría; análisis identifica Ollama como cuello. | `observability_benchmark.json`, dashboard, logs y trazas. | Cumple. El benchmark no prueba concurrencia. |
| IE11 | Seguridad, ética y privacidad | Confirmación humana, idempotencia, aislamiento, TTL, sanitización, secretos bloqueados, logs sin mensajes, hash de IDs, documentos no confiables. | 45/45 tests, TEST-07-10, pruebas de injection y SHA-256. | Cumple para demo. Falta identidad federada para producción. |
| IE12 | Mejoras basadas en datos | Se corrigió RAG 12/13→13/13; se propone optimizar Ollama por diferencia p95 5.384,84 vs 410,79 ms de FAISS. | baseline y resultado final; sección 8 del reporte. | Cumple. Las mejoras futuras exigen benchmark antes/después. |
| IE13 | Argumentos respaldados por evidencia | Guion enlaza cada afirmación a archivos, tests, trazas y métricas. | Reporte, matriz y resultados versionados en commit `4343374`. | Preparado para defensa; desempeño depende de exposición individual. |
| IE14 | Lenguaje técnico de la disciplina | Glosario y explicaciones de embeddings, ToolNode, Pydantic, ReAct, spans, p95 e idempotencia. | `docs/eft_defensa_tecnica.md`. | Preparado; practicar respuestas breves y precisas. |
| IE15 | Dominio al responder preguntas | Banco de preguntas técnicas y respuestas verificables, sin atribuir reflexión personal. | sección final de `docs/eft_defensa_tecnica.md`. | Preparado, no calificable automáticamente. |

## Evidencia transversal

- Código validado: `4343374fb8165d07fb2cc8ded54282b514cb8fd2`.
- Pytest: 45/45 PASS.
- Build: PASS.
- RAG: baseline 12/13; final 13/13.
- Smoke: 8/8 PASS.
- E2E: 17/17 PASS.
- Benchmark: 9/9 PASS.
- Persistencia post-reinicio: PASS.
- Dashboard y chat: inspección real PASS.

## Riesgos de presentación

1. No decir que ReAct expone cadena de pensamiento: Ragzor muestra plan y actividad, no razonamiento interno.
2. No decir que precisión 100% representa producción: corresponde a nueve contratos evaluados.
3. No decir que `MemorySaver` es durable: solo SQLite sobrevive al reinicio.
4. No decir que el ticket ejecuta el acceso: solo registra una solicitud; las aprobaciones pueden quedar pendientes.
5. No presentar las capturas EP3 como medición EFT nueva; usarlas como evidencia visual histórica y mostrar el dashboard vivo.
