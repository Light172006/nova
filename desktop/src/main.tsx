import React from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

function App() {
  return (
    <main className="shell" aria-labelledby="title">
      <p className="wordmark">NOVA</p>
      <section aria-labelledby="title">
        <div className="status-mark" aria-hidden="true" />
        <p className="eyebrow">Desktop preview</p>
        <h1 id="title">NOVA is starting</h1>
        <p className="description">The desktop shell is ready. Assistant features are not connected yet.</p>
        <p role="status" className="status">Local window · Chat controls unavailable</p>
      </section>
    </main>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Application root is missing");
createRoot(root).render(<React.StrictMode><App /></React.StrictMode>);
