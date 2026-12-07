# Ragzor EP3 - Implementacion de observabilidad y trazabilidad

> Documento histórico de EP3. Las métricas EFT actuales están en
> `docs/eft_reporte_validacion.md` y
> `evaluation/observability_benchmark.json`.

## 1. Objetivo y relacion con la materia

Ragzor conserva la arquitectura de un solo agente LangGraph de EP2 y agrega la
capa de observabilidad solicitada en EP3. El diseno sigue directamente los
patrones vistos en las sesiones 10, 12, 13 y 14:

| Materia | Aplicacion en Ragzor |
|---|---|
| Caja negra y fallos silenciosos | Contratos medibles, feedback de precision y evaluacion RAG reproducible. |
| JSON logging | Eventos ISO-8601 legibles por maquina, con `trace_id` y datos sensibles hasheados. |
| Root/Child Spans | Root Span `ragzor.request`; Child Spans `ollama.chat` y `faiss.retrieval`. |
| OpenTelemetry | TraceId de 128 bits, SpanId de 64 bits y atributos `gen_ai.*`. |
| Token throughput y costo | Tokens de entrada/salida reportados por Ollama, tokens/s y costo variable local igual a cero. |
| Gobernanza ReAct | Conteo/success rate de componentes y limite de recursion del grafo. |
| Sensitive disclosure | No se almacenan prompts ni respuestas; usuario y thread se reducen a hashes SHA-256. |
| Unbounded consumption | Se observan p95, tokens, throughput, CPU y memoria; LangGraph mantiene `recursion_limit=10`. |
| Analisis forense | Cadena append-only SHA-256 y verificacion O(N) contra alteracion retroactiva. |

## 2. Arquitectura implementada

```mermaid
flowchart LR
    UI[React Chat] --> API[FastAPI /api/chat]
    API --> ROOT[OTel Root Span]
    ROOT --> LG[LangGraph]
    LG --> LLM[Child Span ollama.chat]
    LG --> RAG[Child Span faiss.retrieval]
    ROOT --> EVT[(trace_events SQLite)]
    LLM --> OSP[(otel_spans SQLite)]
    RAG --> OSP
    EVT --> HASH[Cadena SHA-256]
    EVT --> DASH[Dashboard React]
    EVT --> PROM[/metrics Prometheus]
    ROOT --> LOG[JSON logs rotativos]
```

La base operacional de tickets y la base de telemetria son distintas. Una
falla al guardar observabilidad se registra pero no bloquea la respuesta al
usuario. Esto desacopla el proceso de negocio de su monitoreo.

## 3. Definicion de metricas

1. **Precision observada:** respuestas positivas divididas por evaluaciones
   registradas. El benchmark usa contratos objetivos; la interfaz permite
   feedback humano. Siempre se informa el tamano de muestra.
2. **Consistencia:** para cada solicitud normalizada repetida se calcula la
   proporcion del resultado dominante, donde el resultado incluye HTTP, RAG,
   confirmacion y tools. No compara redaccion literal.
3. **Frecuencia de errores:** solicitudes HTTP >= 400 / solicitudes totales,
   con agrupacion por tipo de excepcion.
4. **Latencia:** promedio, p50 y p95 de extremo a extremo; promedio y p95 para
   cada Child Span.
5. **Uso de recursos:** CPU por solicitud, RSS peak, tokens de entrada/salida y
   token throughput. Ollama se ejecuta localmente, por lo que el costo variable
   por token se reporta como USD 0 y no se inventa una tarifa.
6. **Calidad RAG:** Hit Rate@2 sobre 13 preguntas etiquetadas.
7. **Confiabilidad de tools/componentes:** success rate calculado desde spans
   terminados con estado `ok` o `error`.
8. **Integridad forense:** verificacion completa de `prev_hash` y `event_hash`
   para todos los eventos retenidos.

## 4. Evidencia real - 1 de diciembre de 2026

Se ejecutaron dos corridas de tres repeticiones sobre tres escenarios con
Llama 3 y Ollama reales:
saludo sin tools, acceso administrador incompleto con RAG y consulta VPN con
RAG. Cada corrida paso 9/9 y el agregado observable contiene 18 ejecuciones.

| Indicador | Resultado observado |
|---|---:|
| Precision contractual | 18/18 = 100% |
| Consistencia | 18/18 = 100% |
| Tasa de error | 0/18 = 0% |
| Hit Rate@2 RAG | 12/13 = 92,3% |
| Latencia promedio | 6.025,24 ms |
| Latencia p50 | 3.288,22 ms |
| Latencia p95 | 12.402,97 ms |
| Tokens procesados | 26.544 |
| Token throughput promedio | 257,86 tokens/s |
| RSS peak | 76,92 MB |
| Spans OpenTelemetry almacenados | 78 |
| Integridad de auditoria | 18/18 eventos validos |

El cuello de botella principal es la inferencia: `ollama.chat` promedio
2.239,39 ms y p95 6.326,78 ms. FAISS registro 138,31 ms promedio y 190,91 ms
p95. Esta diferencia permite priorizar optimizaciones sobre cantidad de
llamadas al modelo y longitud del contexto antes que reemplazar el indice.

La regresion de entrega tambien verifico 41/41 pruebas Pytest, build React,
8/8 casos smoke y 17/17 escenarios E2E. En la ejecucion E2E se observaron 34
solicitudes, 106 spans, 28.219 tokens, success rate de 100% para Ollama/FAISS,
cero errores y una cadena de 34 eventos integra.

Evidencia reproducible:

- `evaluation/observability_benchmark.json`
- `evaluation/rag_results.json`
- `evaluation/e2e_results.json`
- `evaluation/smoke_results.json`

## 5. Seguridad, privacidad y uso responsable

- Los mensajes, prompts, respuestas y fragmentos RAG no se almacenan en
  telemetria.
- `user_id` y `thread_id` se transforman a hashes truncados para correlacion
  sin exponer identificadores directos.
- Los logs no incluyen cadenas de pensamiento ni secretos.
- La salida del LLM nunca se interpola en SQL; SQLite usa parametros.
- La escritura de tickets conserva confirmacion humana, UUID, expiracion,
  propiedad por usuario/thread e idempotencia.
- El audit trail usa Genesis Hash y enlace SHA-256; una prueba modifica un
  evento historico y comprueba que la verificacion detecta el primer bloque
  alterado.
- La retencion configurable por defecto es 30 dias.

## 6. Reproduccion y demostracion

```bash
source .venv/bin/activate
pip install -r backend/requirements.txt
python scripts/ingest.py
ollama serve
uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
npm --prefix frontend run dev
```

En otra terminal:

```bash
python scripts/evaluate_rag.py
python scripts/benchmark_observability.py
python -m pytest -q
npm --prefix frontend run build
```

Abrir `http://127.0.0.1:5173`, seleccionar **Observabilidad**, cambiar la
ventana temporal y mostrar una traza. Luego evaluar una respuesta con los
botones de pulgar y actualizar el dashboard para demostrar el cambio de
precision.

## 7. Trabajo que debe completar el equipo sin apoyo de IA

La pauta prohibe usar IA para redactar conclusiones, justificaciones tecnicas
y reflexiones individuales. Por ese motivo este documento entrega arquitectura,
definiciones y evidencia factual, pero no reemplaza esas secciones. Antes de la
entrega, cada integrante debe escribir con sus propias palabras:

- interpretacion critica de los resultados;
- justificacion final de las recomendaciones de optimizacion;
- conclusiones y reflexion personal;
- declaracion exacta de herramientas de IA utilizadas y validacion realizada;
- referencias bibliograficas en formato APA.

La captura visual automatizada quedo bloqueada por el permiso local del
navegador. El equipo debe agregar al informe una captura manual del dashboard
con las metricas anteriores.
