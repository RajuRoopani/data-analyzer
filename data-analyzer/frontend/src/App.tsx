import { useState, useRef, useEffect, KeyboardEvent } from "react";
import { ChartTileData, QueryResponse, Turn } from "./types";
import { sendQuery } from "./api";
import { ChartRenderer } from "./ChartRenderer";
import "./App.css";

interface Message {
  role: "user" | "assistant";
  content: string;
  tile?: ChartTileData;
  error?: string;
}

let tileCounter = 0;

function App() {
  const [messages, setMessages] = useState<Message[]>([
    {
      role: "assistant",
      content:
        "Hello! Ask me anything about your data — I'll generate charts and metrics for you.",
    },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [history, setHistory] = useState<Turn[]>([]);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function handleSend() {
    const query = input.trim();
    if (!query || loading) return;

    setInput("");
    setMessages((prev) => [...prev, { role: "user", content: query }]);
    setLoading(true);

    try {
      const res: QueryResponse = await sendQuery(query, history);

      if (res.error) {
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            content: "Sorry, I couldn't process that request.",
            error: res.error ?? undefined,
          },
        ]);
      } else if (res.chart_type && res.rows.length > 0) {
        const tile: ChartTileData = {
          id: String(++tileCounter),
          query,
          sql: res.sql ?? "",
          chart_type: res.chart_type,
          columns: res.columns,
          rows: res.rows,
        };
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            content: `Here's ${
              res.chart_type === "MetricCard"
                ? "the metric"
                : "a " + res.chart_type
            } for: "${query}"`,
            tile,
          },
        ]);
        setHistory((prev) => [
          ...prev,
          { query, sql: res.sql ?? undefined },
        ]);
      } else {
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            content:
              "The query returned no data. Try rephrasing or check your database.",
          },
        ]);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Unknown error";
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: "Connection error.", error: msg },
      ]);
    } finally {
      setLoading(false);
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  }

  return (
    <div className="app">
      <header className="header">
        <h1>Data Analyzer</h1>
        <span className="subtitle">Natural language → charts</span>
      </header>

      <main className="messages">
        {messages.map((msg, i) => (
          <div key={i} className={`message ${msg.role}`}>
            <div className="bubble">
              <p>{msg.content}</p>
              {msg.error && (
                <details className="error-detail">
                  <summary>Error details</summary>
                  <pre>{msg.error}</pre>
                </details>
              )}
              {msg.tile && (
                <div className="chart-container">
                  <ChartRenderer tile={msg.tile} />
                  <details className="sql-detail">
                    <summary>SQL</summary>
                    <pre>{msg.tile.sql}</pre>
                  </details>
                </div>
              )}
            </div>
          </div>
        ))}

        {loading && (
          <div className="message assistant">
            <div className="bubble loading">
              <span className="dot" />
              <span className="dot" />
              <span className="dot" />
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </main>

      <footer className="input-area">
        <textarea
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Ask about your data… (Enter to send, Shift+Enter for newline)"
          rows={2}
          disabled={loading}
        />
        <button
          className="send-btn"
          onClick={handleSend}
          disabled={loading || !input.trim()}
        >
          Send
        </button>
      </footer>
    </div>
  );
}

export default App;
