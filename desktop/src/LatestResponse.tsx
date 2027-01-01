import { Fragment, useEffect, useState } from "react";
import { Icon } from "./Icon";
import type { Answer } from "./state";

function Inline({ text }: { text: string }) {
  return <>{text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) return <code key={index}>{part.slice(1, -1)}</code>;
    return <Fragment key={index}>{part}</Fragment>;
  })}</>;
}

// Allowlisted formatting using React text nodes. Citation labels have no navigation behavior.
export function FormattedReply({ text }: { text: string }) {
  const blocks = text.replace(/\r\n?/g, "\n").split(/^```[^\n]*\n([\s\S]*?)^\x60\x60\x60[ \t]*$/m);
  return blocks.map((block, index) => index % 2 === 1
    ? <pre key={index} aria-label="Code example" tabIndex={0}><code>{block.trimEnd()}</code></pre>
    : <Fragment key={index}>{block.trim().split(/\n[ \t]*\n/).filter(Boolean).map((paragraph, i) => {
      const lines = paragraph.split("\n");
      if (lines.every(line => /^[-*] /.test(line))) {
        return <ul key={i}>{lines.map((line, j) => <li key={j}><Inline text={line.slice(2)} /></li>)}</ul>;
      }
      return <p key={i}><Inline text={paragraph} /></p>;
    })}</Fragment>);
}

export function LatestResponse({ answer, expanded, expand }: { answer?: Answer; expanded: boolean; expand: () => void }) {
  const [copyStatus, setCopyStatus] = useState("");
  useEffect(() => setCopyStatus(""), [answer?.result]);
  async function copy() {
    if (!answer) return;
    try {
      await navigator.clipboard.writeText(answer.result);
      setCopyStatus("Response copied.");
    } catch {
      setCopyStatus("Clipboard unavailable. Select the response text to copy it.");
    }
  }
  return <section className="latest-response" aria-labelledby="response-title" data-expanded={expanded}>
    <div className="response-header">
      <h2 id="response-title"><Icon name="terminal" size={16} />Latest response</h2>
      {answer && <div className="response-actions">
        <button className="icon-button" type="button" onClick={() => void copy()} disabled={answer.provisional} aria-label="Copy response" title="Copy response"><Icon name="copy" size={15} /></button>
        <button className="icon-button" type="button" onClick={expand} aria-controls="response-content" aria-expanded={expanded}
          aria-label={expanded ? "Collapse response" : "Expand response"} title={expanded ? "Collapse response" : "Expand response"}>
          <Icon name={expanded ? "collapse" : "expand"} size={15} />
        </button>
      </div>}
    </div>
    <div id="response-content" className="response-content" tabIndex={answer ? 0 : undefined} role="region" aria-label="Response content">
      {answer ? <>
        {answer.provisional && <p className="response-flag">Streaming response</p>}
        {answer.status !== "success" && <p className={"response-flag " + answer.status}>{answer.status === "partial" ? "Partial result" : "Response error"}</p>}
        <FormattedReply text={answer.result} />
        {answer.citations?.map(({ label, source }, index) => <p className="citation" key={index}>
          [{index + 1}] {label} <span>· {source}</span>
        </p>)}
        {answer.needs_followup && <p className="response-flag">Follow-up requested</p>}
      </> : <p className="muted">No response yet.</p>}
    </div>
    {copyStatus && <p className="copy-feedback" role="status">{copyStatus}</p>}
  </section>;
}
