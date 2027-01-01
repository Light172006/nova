import React from "react";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { status } from "./protocol";
import { createRoot } from "react-dom/client";
import "./style.css";

function App() {
  const [health, setHealth] = React.useState("Starting");
  React.useEffect(() => {
    if (!isTauri()) return;
    let stopped = false;
    let sessionId: string | undefined;
    let timer: number;
    async function check() {
      try {
        const state = status(await invoke("runtime_snapshot", {version: 1, sessionId}));
        sessionId = state.sessionId;
        if (!stopped) setHealth(state.degraded ? "Worker unresponsive" :
          state.phase === "idle" ? "Local worker ready" : state.phase === "error" ?
          "Worker unavailable · Restart NOVA" : "Local worker starting");
      } catch {
        if (!stopped) setHealth("Worker unavailable · Restart NOVA");
      }
      if (!stopped) timer = window.setTimeout(check, 2000);
    }
    void check();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, []);
  return (
    <main className="shell" aria-labelledby="title">
      <p className="wordmark">NOVA</p>
      <section aria-labelledby="title">
        <div className="status-mark" aria-hidden="true" />
        <p className="eyebrow">Desktop preview</p>
        <h1 id="title">NOVA is starting</h1>
        <p className="description">The desktop shell is ready. Assistant features are not connected yet.</p>
        <p role="status" className="status">Local window · {health} · Chat controls unavailable</p>
      </section>
    </main>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Application root is missing");
createRoot(root).render(<React.StrictMode><App /></React.StrictMode>);
