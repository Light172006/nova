import { useEffect, useRef } from "react";
import { Icon } from "./Icon";
import type { ApprovalPreview } from "./state";

export function ApprovalReview({ preview, deny, busy }: { preview: ApprovalPreview; deny: () => void; busy?: boolean }) {
  const denyButton = useRef<HTMLButtonElement>(null);
  const pending = preview.validity === "pending";
  useEffect(() => {
    if (!pending) return;
    // Let the native phase picker close before moving focus into the review.
    const frame = requestAnimationFrame(() => denyButton.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [pending]);
  return <section className="approval" aria-labelledby="approval-title">
    <div className="approval-heading">
      <h2 id="approval-title"><Icon name="permissions" size={17} />Operation review</h2>
      <span className="approval-badge">{preview.native ? "Pending review" : pending ? "Synthetic preview" : "Expired fixture"}</span>
    </div>
    <dl>
      <div><dt>Category</dt><dd className="stage-value">{preview.category}</dd></div>
      <div><dt>Proposed target</dt><dd>{preview.target}</dd></div>
    </dl>
    <p className="consequence">{preview.consequences[0]}</p>
    {preview.consequences.length > 1 && <details>
      <summary>Review all consequences <Icon name="chevron" size={14} /></summary>
      <ul tabIndex={0} aria-label="Additional consequences">{preview.consequences.slice(1).map(item => <li key={item}>{item}</li>)}</ul>
    </details>}
    <div className="approval-actions">
      <span id="confirmation-help">{pending ? "Trusted native confirmation required" : "This request has been invalidated"}</span>
      <button className="text-button deny-button" type="button" ref={denyButton} disabled={busy} onClick={deny}>Deny</button>
      <button className="text-button" type="button" aria-describedby="confirmation-help" disabled>{preview.action}</button>
    </div>
  </section>;
}
