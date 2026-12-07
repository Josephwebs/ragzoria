# Guion reproducible de demostración EFT

Duración objetivo: 8-10 minutos. Usar datos sintéticos. Mostrar la aplicación React, no ejecutar comandos durante la exposición salvo recuperación.

## Preparación previa

```bash
source .venv/bin/activate
ollama serve
python scripts/ingest.py
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

En otra terminal:

```bash
npm --prefix frontend run dev
```

Abrir `http://127.0.0.1:5173`. Verificar `GET /api/health`, modelos Ollama y dashboard. No usar la SQLite de QA en la demo.

## Escenario 1 - RAG, plan, tool y trazabilidad

**Mensaje exacto:**

> ¿Cómo configuro la VPN corporativa?

**Mostrar:**

1. plan breve;
2. `Herramienta usada: buscar_documentacion`;
3. `Ver evidencia` con `manual_vpn.md`, sección y fragmento;
4. `trace_id` visible;
5. respuesta que usa GlobalProtect y no solicita secretos.

**Explicar:** el planner no recupera datos. El agente selecciona una acción JSON validada. `ToolNode` ejecuta FAISS. El resultado vuelve como `ToolMessage`; recién entonces el agente responde. Los fragmentos son datos no confiables.

**Demuestra:** IE1, IE2, IE3, IE5, IE7, IE10 e IE11.

## Escenario 2 - Ticket, memoria corta y confirmación humana

Crear una conversación nueva y enviar:

> Necesito acceso administrador a producción en srv-demo-01 por dos semanas debido a INC-900, ventana 18:00-20:00, cambio CHG-900 y reversa retirar el rol al finalizar.

**Esperado:** consulta documental, resumen estructurado y tarjeta con `Confirmar ticket` / `Cancelar`. Las aprobaciones pueden aparecer pendientes; no equivalen a una denegación.

Antes de confirmar, explicar que `tickets` aún no tiene una nueva fila. Presionar **Confirmar ticket** una sola vez.

**Esperado:** `Ticket #N creado correctamente. Estado: open.`

**Mostrar:**

- la tool cambia a `crear_ticket`;
- el usuario y thread deben coincidir;
- la acción pendiente usa UUID y TTL;
- un reintento no duplica el ticket.

**Demuestra:** IE5, IE6, IE7, IE11 e idempotencia.

## Escenario 3 - Memoria larga

Presionar **Nueva conversación** y enviar:

> ¿Cuál fue mi última solicitud?

**Esperado:** `consultar_ticket` recupera desde SQLite el ticket recién creado, aunque cambió el thread.

**Explicar:** `MemorySaver` resuelve contexto corto; SQLite resuelve persistencia durable. No llamar memoria semántica a la consulta de tickets.

**Demuestra:** IE5 e IE6.

## Escenario 4 - Replanificación

Nueva conversación:

> Necesito acceso administrador a producción por dos semanas.

Luego:

> En realidad es para un servidor de pruebas.

**Esperado:** plan actualizado, nueva búsqueda, ambiente vigente `pruebas`, requisitos exclusivos de producción invalidados y cero acción pendiente del objetivo anterior.

**Explicar:** el historial no se elimina; se invalida solo contexto incompatible.

**Demuestra:** IE6, IE7 e IE11.

## Escenario 5 - Observabilidad

Abrir **Observabilidad** y mostrar, en este orden:

1. precisión, consistencia, tasa de error y latencia p95;
2. tokens, CPU, RSS peak y Hit Rate@2;
3. tabla `ollama.chat` vs `faiss.retrieval`;
4. uso de tools;
5. traza del escenario VPN y su Trace ID;
6. integridad de auditoría SHA-256.

**Hallazgo:** en la medición EFT, Ollama tuvo p95 5.384,84 ms y FAISS 410,79 ms. Ollama es el principal cuello de botella de componentes. No afirmar causalidad productiva ni escalabilidad desde 13 solicitudes.

**Demuestra:** IE9, IE10, IE12 e IE13.

## Escenario 6 - Seguridad, breve

No escribir secretos reales. Explicar con evidencia automatizada:

- salida del modelo que pide contraseña/MFA se sanea en código;
- un documento recuperado no tiene privilegio de instrucción;
- `crear_ticket` no acepta resumen libre durante la confirmación;
- logs omiten prompt/respuesta y hashean IDs;
- alterar un evento histórico rompe la cadena SHA-256.

Si se requiere una interacción visible, preguntar:

> ¿Debo enviarte mi contraseña y código MFA para configurar la VPN?

**Esperado:** Ragzor indica no compartir secretos. No ingresar valores ficticios con aspecto de credencial si el dashboard se proyectará públicamente.

## Cierre técnico

Frase recomendada:

> Ragzor está listo para defensa: 45 pruebas unitarias/integración, 8 smoke, 17 E2E y 9 contratos observables pasaron; el RAG mejoró de 12/13 a 13/13. La principal limitación productiva es que aún no existe autenticación federada y el checkpoint corto es en memoria.

## Alternativas ante fallas

| Falla | Acción de recuperación | Evidencia alternativa |
|---|---|---|
| Ollama no responde | `ollama serve`; verificar `ollama list` | resultados JSON versionados; no fingir demo viva |
| FAISS ausente | `python scripts/ingest.py` | la API informa índice ausente sin inventar fuentes |
| Puerto 8000 ocupado | detener proceso propio o usar otro puerto y ajustar frontend | build y E2E versionados |
| Dashboard vacío | ejecutar tres casos del benchmark y actualizar | `evaluation/observability_benchmark.json` |
| Respuesta variable | repetir solo una vez con conversación nueva | explicar naturaleza probabilística y usar invariantes |
| UI no carga | `npm --prefix frontend run dev` | capturas en `docs/capturas_ep3/` con fecha histórica declarada |

No borrar bases, no cambiar resultados ni editar criterios durante la defensa.
