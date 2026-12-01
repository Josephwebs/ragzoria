import { Activity, AlertTriangle, Gauge, RefreshCw, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchObservability,
  fetchTraces,
  ObservabilitySummary,
  TraceEvent,
} from "../api/client";

function percentage(value: number | null) {
  return value === null ? "Sin muestra" : `${(value * 100).toFixed(1)}%`;
}

function MetricCard({ label, value, detail, tone = "neutral" }: {
  label: string; value: string; detail: string; tone?: "neutral" | "good" | "warn";
}) {
  return <article className={`metric-card ${tone}`}>
    <span>{label}</span><strong>{value}</strong><small>{detail}</small>
  </article>;
}

function LatencyChart({ data }: { data: ObservabilitySummary["time_series"] }) {
  const points = useMemo(() => {
    if (!data.length) return "";
    const max = Math.max(...data.map(item => item.avg_latency_ms), 1);
    return data.map((item, index) => {
      const x = data.length === 1 ? 50 : (index / (data.length - 1)) * 100;
      const y = 92 - (item.avg_latency_ms / max) * 78;
      return `${x},${y}`;
    }).join(" ");
  }, [data]);
  return <div className="chart-panel">
    <div className="panel-heading"><div><span>Serie temporal</span><h3>Latencia promedio por hora</h3></div><Gauge size={20} /></div>
    {points ? <>
      <svg className="line-chart" viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Grafico de latencia">
        <line x1="0" y1="92" x2="100" y2="92" className="chart-axis" />
        <polyline points={points} className="chart-line" />
      </svg>
      <div className="chart-labels"><span>{data[0]?.bucket.slice(5)}</span><span>{data[data.length - 1]?.bucket.slice(5)}</span></div>
    </> : <p className="empty-metric">Aun no hay solicitudes en esta ventana.</p>}
  </div>;
}

export function ObservabilityDashboard() {
  const [hours, setHours] = useState(24);
  const [summary, setSummary] = useState<ObservabilitySummary | null>(null);
  const [traces, setTraces] = useState<TraceEvent[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [metrics, recent] = await Promise.all([fetchObservability(hours), fetchTraces()]);
      setSummary(metrics); setTraces(recent);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Error de observabilidad");
    } finally { setLoading(false); }
  }, [hours]);

  useEffect(() => { void load(); }, [load]);

  if (!summary && loading) return <section className="dashboard-loading">Cargando metricas...</section>;
  if (!summary) return <p className="error">{error}</p>;
  const maxTool = Math.max(...summary.tool_usage.map(item => item.count), 1);
  return <section className="observability-shell">
    <div className="dashboard-title-row">
      <div><p className="eyebrow">Ragzor / EP3</p><h2>Observabilidad operacional</h2><p>Calidad, confiabilidad, latencia y recursos sin almacenar mensajes.</p></div>
      <div className="dashboard-actions">
        <select value={hours} onChange={event => setHours(Number(event.target.value))} aria-label="Ventana de tiempo">
          <option value={1}>Ultima hora</option><option value={24}>24 horas</option><option value={168}>7 dias</option><option value={720}>30 dias</option>
        </select>
        <button onClick={() => void load()} disabled={loading}><RefreshCw size={16} />Actualizar</button>
      </div>
    </div>
    {error && <p className="error">{error}</p>}
    <div className="metric-grid">
      <MetricCard label="Precision observada" value={percentage(summary.precision.ratio)} detail={`${summary.precision.sample_size} evaluaciones humanas`} tone={summary.precision.ratio !== null && summary.precision.ratio >= .8 ? "good" : "neutral"} />
      <MetricCard label="Consistencia" value={percentage(summary.consistency.ratio)} detail={`${summary.consistency.sample_size} ejecuciones comparables`} />
      <MetricCard label="Tasa de error" value={percentage(summary.error_rate)} detail={`${summary.errors} de ${summary.requests} solicitudes`} tone={summary.error_rate > .05 ? "warn" : "good"} />
      <MetricCard label="Latencia p95" value={`${summary.latency_ms.p95.toFixed(0)} ms`} detail={`Mediana ${summary.latency_ms.p50.toFixed(0)} ms`} tone={summary.latency_ms.p95 > 10000 ? "warn" : "neutral"} />
      <MetricCard label="Memoria peak" value={`${summary.resources.peak_rss_mb.toFixed(1)} MB`} detail={`CPU medio ${summary.resources.avg_cpu_ms.toFixed(1)} ms`} />
      <MetricCard label="Calidad RAG" value={summary.rag_quality ? percentage(summary.rag_quality.ratio) : "Sin evaluacion"} detail={summary.rag_quality ? `${summary.rag_quality.hits}/${summary.rag_quality.total} Hit Rate` : "Ejecuta evaluate_rag.py"} />
      <MetricCard label="Tokens procesados" value={summary.token_usage.total.toLocaleString()} detail={`${summary.token_usage.avg_throughput_tokens_s.toFixed(1)} tokens/s · costo local $0`} />
      <MetricCard label="Integridad audit trail" value={summary.audit_integrity.valid ? "Integra" : "Alterada"} detail={`${summary.audit_integrity.events_checked} eventos SHA-256 verificados`} tone={summary.audit_integrity.valid ? "good" : "warn"} />
    </div>
    <div className="dashboard-two-columns">
      <LatencyChart data={summary.time_series} />
      <div className="chart-panel">
        <div className="panel-heading"><div><span>Distribucion</span><h3>Uso de herramientas</h3></div><Activity size={20} /></div>
        <div className="bar-list">{summary.tool_usage.length ? summary.tool_usage.map(item => <div className="bar-row" key={item.tool}>
          <div><span>{item.tool}</span><strong>{item.count}</strong></div><div className="bar-track"><span style={{ width: `${(item.count / maxTool) * 100}%` }} /></div>
        </div>) : <p className="empty-metric">Sin tools en la ventana seleccionada.</p>}</div>
      </div>
    </div>
    <div className="dashboard-two-columns">
      <div className="chart-panel">
        <div className="panel-heading"><div><span>Cuellos de botella</span><h3>Latencia por componente</h3></div><Gauge size={20} /></div>
        <table><thead><tr><th>Componente</th><th>Promedio</th><th>P95</th><th>Success rate</th></tr></thead><tbody>
          {Object.entries(summary.span_latency_ms).map(([name, value]) => <tr key={name}><td>{name}</td><td>{value.avg.toFixed(0)} ms</td><td>{value.p95.toFixed(0)} ms</td><td>{percentage(value.success_rate)}</td></tr>)}
        </tbody></table>
      </div>
      <div className="chart-panel">
        <div className="panel-heading"><div><span>Confiabilidad</span><h3>Errores por tipo</h3></div><AlertTriangle size={20} /></div>
        {summary.errors_by_type.length ? <ul className="error-list">{summary.errors_by_type.map(item => <li key={item.type}><span>{item.type}</span><strong>{item.count}</strong></li>)}</ul> : <div className="healthy-state"><ShieldCheck size={28} /><span>Sin errores registrados</span></div>}
      </div>
    </div>
    <div className="trace-panel">
      <div className="panel-heading"><div><span>Trazabilidad</span><h3>Ultimas ejecuciones</h3></div><small>IDs correlacionables con logs JSON</small></div>
      <div className="table-scroll"><table><thead><tr><th>Hora</th><th>Trace ID</th><th>Estado</th><th>Latencia</th><th>RAG</th><th>Tools</th></tr></thead><tbody>
        {traces.map(trace => <tr key={trace.trace_id}><td>{new Date(trace.started_at).toLocaleTimeString()}</td><td><code>{trace.trace_id.slice(0, 8)}</code></td><td><span className={`status-pill ${trace.status_code >= 400 ? "failed" : "ok"}`}>{trace.status_code}</span></td><td>{trace.duration_ms.toFixed(0)} ms</td><td>{trace.used_rag ? "Si" : "No"}</td><td>{trace.tools.join(", ") || "-"}</td></tr>)}
      </tbody></table></div>
    </div>
  </section>;
}
