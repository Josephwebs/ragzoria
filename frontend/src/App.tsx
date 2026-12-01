import { Activity, MessageSquare, RefreshCcw } from "lucide-react";
import { useState } from "react";
import { sendChat } from "./api/client";
import { ChatMessage, ChatWindow } from "./components/ChatWindow";
import { ObservabilityDashboard } from "./components/ObservabilityDashboard";

function newThreadId() {
  return crypto.randomUUID();
}

export default function App() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [threadId, setThreadId] = useState(newThreadId);
  const [view, setView] = useState<"chat" | "observability">("chat");
  const userId = "demo-user";

  async function submitMessage(rawMessage: string, confirmation?: "confirm" | "cancel") {
    const message = rawMessage.trim();
    if (!message || loading) return;
    setInput("");
    setError("");
    setMessages(current => [...current, { role: "user", content: message }]);
    setLoading(true);
    try {
      const response = await sendChat(message, threadId, userId, confirmation);
      setMessages(current => [...current, { role: "assistant", content: response.answer, response }]);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Error desconocido");
      setMessages(current => current.slice(0, -1));
      setInput(message);
    } finally { setLoading(false); }
  }

  async function handleSubmit() {
    await submitMessage(input);
  }

  async function handleConfirmation(choice: "confirm" | "cancel") {
    await submitMessage(choice === "confirm" ? "Confirmar ticket" : "Cancelar ticket", choice);
  }

  return <main className="app-layout">
    <header className="topbar">
      <div className="brand"><span>R</span><div><h1>Ragzor</h1><small>Asistente TI observable</small></div></div>
      <nav className="main-nav" aria-label="Navegacion principal">
        <button className={view === "chat" ? "active" : ""} onClick={() => setView("chat")}><MessageSquare size={16} />Chat</button>
        <button className={view === "observability" ? "active" : ""} onClick={() => setView("observability")}><Activity size={16} />Observabilidad</button>
      </nav>
      <div className="topbar-actions">
        <span role="status">{loading ? "Consultando..." : "Listo"}</span>
        <button disabled={loading} title="Nueva conversacion" aria-label="Nueva conversacion"
          onClick={() => { setMessages([]); setError(""); setInput(""); setThreadId(newThreadId()); }}>
          <RefreshCcw size={17} />
        </button>
      </div>
    </header>
    {error && <p className="error" role="alert">{error}</p>}
    {view === "chat" ? <div className="workspace">
        <ChatWindow messages={messages} input={input} loading={loading}
          onInputChange={setInput} onSubmit={handleSubmit} onConfirmation={handleConfirmation} />
      </div> : <ObservabilityDashboard />}
  </main>;
}
