export interface Source {
  source: string; tipo_fuente: string; categoria: string; seccion: string; fragment: string;
}
export interface PendingAction {
  id: string;
  type: "create_ticket";
  summary: string;
  details: string;
  expires_at: string;
  status: "pending";
}
export interface ChatResponse {
  answer: string;
  thread_id: string;
  trace_id: string;
  used_rag: boolean;
  plan: string[];
  sources: Source[];
  needs_confirmation: boolean;
  pending_action: PendingAction | null;
  activity: string[];
  tools_used: string[];
}
const API = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
export async function sendChat(
  message: string,
  threadId: string,
  userId: string,
  confirmation?: "confirm" | "cancel"
): Promise<ChatResponse> {
  const response = await fetch(API + "/api/chat", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, thread_id: threadId, user_id: userId, confirmation })
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "No se pudo procesar el mensaje.");
  return data;
}

export interface ObservabilitySummary {
  window_hours: number;
  requests: number;
  errors: number;
  error_rate: number;
  latency_ms: { avg: number; p50: number; p95: number };
  resources: { avg_cpu_ms: number; peak_rss_mb: number };
  token_usage: { prompt: number; completion: number; total: number; avg_throughput_tokens_s: number; estimated_cost_usd: number; cost_note: string };
  precision: { ratio: number | null; positive: number; negative: number; sample_size: number };
  consistency: { ratio: number | null; sample_size: number; method: string };
  rag_quality: { metric: string; hits: number; total: number; ratio: number } | null;
  tool_usage: { tool: string; count: number }[];
  errors_by_type: { type: string; count: number }[];
  span_latency_ms: Record<string, { avg: number; p95: number; calls: number; success_rate: number }>;
  time_series: { bucket: string; requests: number; errors: number; avg_latency_ms: number }[];
  audit_integrity: { valid: boolean; events_checked: number; tampered_trace_id: string | null };
}

export interface TraceEvent {
  trace_id: string;
  started_at: string;
  duration_ms: number;
  cpu_ms: number;
  rss_mb: number;
  status_code: number;
  error_type: string | null;
  used_rag: boolean;
  source_count: number;
  needs_confirmation: boolean;
  tools: string[];
  spans: { name: string; duration_ms: number; status: string }[];
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(API + path);
  const data = await response.json();
  if (!response.ok) throw new Error("No se pudo cargar observabilidad.");
  return data as T;
}

export function fetchObservability(hours: number): Promise<ObservabilitySummary> {
  return getJson(`/api/observability/summary?hours=${hours}`);
}

export async function fetchTraces(): Promise<TraceEvent[]> {
  const data = await getJson<{ traces: TraceEvent[] }>("/api/observability/traces?limit=30");
  return data.traces;
}

export async function sendFeedback(traceId: string, rating: "positive" | "negative") {
  const response = await fetch(API + "/api/observability/feedback", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ trace_id: traceId, rating }),
  });
  if (!response.ok) throw new Error("No se pudo registrar la evaluacion.");
}
