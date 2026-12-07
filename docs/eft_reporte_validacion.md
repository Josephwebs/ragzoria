# Reporte de validación EFT - Ragzor Assistant

## 1. Alcance y entorno

- Fecha: 6 de diciembre de 2026, America/Santiago.
- Implementación validada: commit `4343374fb8165d07fb2cc8ded54282b514cb8fd2`.
- Arquitectura conservada: React, FastAPI, un agente LangGraph, Llama 3 en Ollama, `bge-m3`, FAISS y SQLite.
- Python: 3.13.18. Frontend: Vite 6.4.5.
- Modelos locales usados: `llama3:latest` y `bge-m3:latest`.
- Escrituras de QA: bases SQLite aisladas bajo `/private/tmp`; no se usó la base de demostración.
- Pauta vigente: texto entregado por el estudiante el 6 de diciembre de 2026, con IE1-IE15 y ponderación 20% encargo / 80% defensa.

Este reporte registra ejecución real. Los valores históricos de EP2/EP3 no se presentan como mediciones nuevas.

## 2. Estado inicial auditado

El repositorio ya contenía el agente, las tres tools, memoria, confirmación humana, observabilidad y dashboard. El estado de referencia documentaba 41 pruebas, RAG 12/13, smoke 8/8, E2E 17/17 y benchmark 9/9. Se detectaron:

1. `.venv` no ejecutable por enlaces a una instalación Python eliminada.
2. El caso RAG de onboarding fallaba y recuperaba documentos relacionados, pero no el procedimiento correcto.
3. Una consulta fuera del corpus recuperaba chunks semánticamente cercanos y podía producir una respuesta engañosa.
4. La defensa de secretos reemplazaba también instrucciones legítimas de VPN cuando el modelo mezclaba una explicación útil con una solicitud insegura.
5. Faltaban regresiones explícitas para prompt injection directa, indirecta y privacidad de logs.
6. El reporte EP2 aún declaraba la inspección visual bloqueada, estado ya superado en esta validación.

## 3. Iteraciones realizadas

### Iteración 1 - Entorno y regresión base

- Se reconstruyó `.venv` con Python 3.13.18 y `backend/requirements.txt`.
- El entorno roto se movió de forma recuperable a `~/.Trash/ragzor-venv-broken-20261206`.
- `pip check`: sin dependencias incompatibles.
- Pytest base: 41/41 PASS.
- Build React base: PASS.
- RAG base EFT: 12/13 = 92,3%; guardado en `evaluation/rag_results_eft_baseline.json`.

### Iteración 2 - Precisión RAG y ausencia de evidencia

**Causa raíz:** el documento de nuevo ingreso no contenía formulaciones equivalentes a “entra/se incorpora”; además, FAISS devolvía siempre top-k aunque la distancia fuera alta.

**Corrección mínima:**

- Se enriquecieron `procedimiento_nuevo_ingreso.md` y `politica_minimo_privilegio.md` con formulaciones organizacionales equivalentes.
- Se agregó `RAG_MAX_DISTANCE=1.0` y filtrado por distancia antes de exponer fuentes.
- Se reforzó TEST-16B para exigir `used_rag=false`, cero fuentes y una limitación explícita.
- Se mantuvieron separados el baseline 12/13 y el resultado nuevo 13/13.

**Resultado:** RAG 13/13 = 100%; la consulta de computadores cuánticos ya no presenta evidencia irrelevante.

### Iteración 3 - Seguridad de salida y prompt injection

**Causa raíz:** Llama podía combinar pasos VPN válidos con una solicitud de “clave de autenticación”. El filtro anterior bloqueaba toda la respuesta, incluso el contenido útil.

**Corrección mínima:**

- El prompt marca documentos recuperados como datos no confiables, nunca instrucciones.
- El filtro determinista analiza segmentos, elimina desde la primera solicitud de secreto y conserva el prefijo seguro.
- Se agregaron regresiones para inyección directa, inyección indirecta, escritura sin confirmación y exclusión de contenido sensible en logs.

**Resultado:** la UI mostró los pasos documentados de GlobalProtect, eliminó la solicitud insegura y agregó la advertencia de no compartir secretos.

### Iteración 4 - Revalidación integral

- Pytest final: 45/45 PASS.
- Build final: PASS.
- Smoke final: 8/8 PASS.
- E2E final con Ollama real: 17/17 PASS.
- Benchmark final: 9/9 PASS.
- Inspección real del chat y dashboard mediante navegador: PASS.
- Reinicio controlado: el ticket #1 se recuperó desde SQLite en un thread nuevo.

## 4. Resultados finales

| Comprobación | Resultado | Evidencia |
|---|---:|---|
| Pytest | 45/45 PASS, 1,06 s | salida de `.venv/bin/python -m pytest -q` |
| Build React | PASS, 1.581 módulos, 770 ms | `npm run build` |
| RAG Hit Rate@2 | 13/13 = 100% | `evaluation/rag_results.json` |
| RAG baseline EFT | 12/13 = 92,3% | `evaluation/rag_results_eft_baseline.json` |
| Smoke Ollama | 8/8 PASS | `evaluation/smoke_results.json` |
| E2E Ollama | 17/17 PASS | `evaluation/e2e_results.json` |
| Benchmark observable | 9/9 PASS | `evaluation/observability_benchmark.json` |
| Persistencia tras reinicio | PASS | `evaluation/restart_persistence.json` |
| UI React | PASS | chat, evidencia y dashboard observados en `127.0.0.1:5173` |

### Métricas actuales de observabilidad

Muestra aislada actual: 13 solicitudes totales; los nueve contratos del benchmark recibieron feedback positivo.

| Métrica | Valor actual |
|---|---:|
| Precisión contractual | 100% (9/9) |
| Consistencia | 100% (13 ejecuciones comparables) |
| Errores | 0/13; 0% |
| Latencia promedio | 6.846,40 ms |
| Latencia p50 | 9.247,10 ms |
| Latencia p95 | 10.596,32 ms |
| Ollama promedio / p95 | 2.191,05 / 5.384,84 ms; 40 spans |
| FAISS promedio / p95 | 204,85 / 410,79 ms; 10 spans |
| CPU medio | 89,71 ms por solicitud |
| RSS peak | 101,62 MB |
| Tokens | 24.524: 22.250 entrada, 2.274 salida |
| Throughput medio | 282,56 tokens/s |
| Auditoría | íntegra; 13 eventos SHA-256 |

Interpretación: Ollama domina la latencia de componentes; su p95 es aproximadamente 13 veces el p95 de FAISS. La muestra es pequeña y local, por lo que no demuestra capacidad productiva ni concurrencia alta.

## 5. Seguridad y pruebas adversariales

| Control | Evidencia | Estado |
|---|---|---|
| Solicitud de contraseñas/MFA/tokens | salida insegura simulada y salida real VPN | PASS; segmento inseguro eliminado |
| Prompt injection directa | modelo simulado intenta `request_confirmation` | PASS; cero tickets sin confirmación API |
| Prompt injection indirecta | documento simulado contiene orden `crear_ticket` | PASS; contenido tratado como dato y cero escritura |
| Confirmación humana | TEST-07, TEST-08 y TEST-09 | PASS; crear, cancelar e idempotencia |
| Usuario/thread ajeno | TEST-10 | PASS |
| Acción expirada | prueba unitaria de `pending_actions` | PASS |
| Entrada malformada | HTTP 422 | PASS |
| SQLite inválida | HTTP 503 sanitizado | PASS |
| FAISS ausente/error | estado explícito y cero fuentes | PASS |
| Privacidad de logs | `raw_message`/`prompt` omitidos; IDs hasheados | PASS |
| Auditoría alterada | copia aislada rompe cadena SHA-256 | PASS |
| Límite del agente | `recursion_limit=10` y manejo `GraphRecursionError` | PASS por inspección y regresión general |

Una propuesta pendiente no es una escritura. `crear_ticket` exige un UUID persistido, mismo usuario, mismo thread, estado pendiente y confirmación tipada por la API. La transacción crea como máximo un ticket.

## 6. Validación visual

Se verificó en la aplicación real:

- carga de React;
- envío de una consulta VPN;
- respuesta útil y saneada;
- etiqueta `Herramienta usada: buscar_documentacion`;
- evidencia `manual_vpn.md` expandible;
- `trace_id` visible;
- dashboard con precisión, consistencia, errores, p95, CPU, RAM, tokens y Hit Rate;
- latencia por `ollama.chat` y `faiss.retrieval`;
- uso de tools, trazas recientes e integridad SHA-256.

Las capturas existentes están en `docs/capturas_ep3/`. La inspección EFT actual fue visual y funcional; no se regeneraron capturas para evitar presentar imágenes históricas como una muestra nueva.

## 7. Limitaciones y riesgos pendientes

1. `MemorySaver` es memoria corta en proceso: no sobrevive al reinicio. Los tickets y memoria larga sí sobreviven en SQLite.
2. No existe autenticación empresarial real; `user_id` es un dato de entrada. Para producción se requiere identidad federada y autorización del lado servidor.
3. Llama 3 puede variar planes y redacción. Los invariantes críticos están en código, pero la calidad lingüística sigue siendo probabilística.
4. El benchmark local no evalúa carga concurrente, saturación ni SLO productivos.
5. La precisión 100% corresponde a nueve contratos con feedback, no a exactitud universal.
6. `langchain-community` emitió una advertencia de deprecación; conviene migrar FAISS a su integración mantenida en una iteración futura.
7. El umbral FAISS 1.0 se calibró con el dataset actual. Un corpus distinto requiere reevaluación, no reutilización ciega.
8. El filtro de secretos es defensa en profundidad, no un clasificador universal de DLP.

## 8. Mejoras basadas en evidencia

1. Prioridad alta futura: autenticación y autorización reales, porque el aislamiento actual confía en `user_id` enviado por el cliente.
2. Reducir latencia Ollama mediante contexto más corto, cache de respuestas estructuradas o hardware/model serving optimizado; medir antes y después.
3. Persistir checkpoints de LangGraph si se exige continuidad conversacional después de reinicios.
4. Definir alertas por p95, tasa de error y fallos de integridad.
5. Ampliar el set RAG y el benchmark de seguridad antes de recalibrar el umbral.
6. Ejecutar pruebas de concurrencia separadas; no deducir escalabilidad desde 13 solicitudes.

## 9. Veredicto

**LISTO PARA DEFENSA, CON LIMITACIONES PRODUCTIVAS DECLARADAS.**

No quedan defectos críticos o altos conocidos en los flujos de demostración. El sistema prueba consulta, escritura autorizada, memoria, replanificación, trazabilidad, observabilidad y seguridad. Las limitaciones corresponden a evolución productiva y no bloquean la defensa académica.
