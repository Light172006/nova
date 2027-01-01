import { useEffect, useRef } from "react";
import { Icon } from "./Icon";
import { canStop, canSubmit, type Dispatch, type State } from "./state";

export function Composer({ state, dispatch, submitText, stopTurn }: {
  state: State; dispatch: Dispatch; submitText: () => void; stopTurn: () => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const restore = useRef(false);
  const submitEnabled = canSubmit(state);
  const stopEnabled = canStop(state);
  useEffect(() => {
    if (!submitEnabled || !restore.current) return;
    restore.current = false;
    if (document.activeElement === document.body || document.activeElement === input.current) input.current?.focus();
  }, [submitEnabled]);
  const submit = () => {
    if (!submitEnabled || !state.draft.trim()) return;
    if (state.review) dispatch({ type: "submit" });
    else {
      restore.current = true;
      submitText();
    }
  };
  return <form className="composer" aria-label="Message composer" onSubmit={event => {
    event.preventDefault();
    submit();
  }}>
    <div className="input-surface">
      <label className="sr-only" htmlFor="composer-input">Ask NOVA</label>
      <textarea ref={input} id="composer-input" rows={1} maxLength={4096} placeholder="Ask NOVA…" value={state.draft}
        disabled={!submitEnabled} aria-describedby="composer-help" onChange={event => dispatch({ type: "draft", value: event.target.value })}
        onKeyDown={event => {
          if (event.nativeEvent.isComposing) return;
          if (event.key === "Enter" && !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey) {
            event.preventDefault();
            submit();
          }
          if (event.key === "Escape" && state.draft) {
            event.preventDefault();
            dispatch({ type: "draft", value: "" });
          }
        }} />
      <div className="composer-actions">
        <button type="button" className="icon-button" aria-label="Microphone unavailable" title="Microphone unavailable" disabled>
          <Icon name="mic" size={18} />
        </button>
        <button type="button" className="icon-button" aria-label="Stop" title={stopEnabled ? "Stop active turn" : "Stop unavailable"}
          disabled={!stopEnabled} onClick={() => {
            if (state.review) {
              dispatch({ type: "stop" });
              requestAnimationFrame(() => input.current?.focus());
            } else {
              restore.current = true;
              stopTurn();
            }
          }}><Icon name="stop" size={17} /></button>
        <button type="submit" className="send-button" aria-label="Submit" disabled={!submitEnabled || !state.draft.trim()}>
          <Icon name="arrow" size={18} />
        </button>
      </div>
    </div>
    <div className="composer-footer" id="composer-help">
      <span>{state.review ? submitEnabled ? "Fixture input · Microphone unavailable" : "Input paused in this phase · Microphone unavailable" :
        state.snapshot?.synthetic ? "Synthetic verification only. Use the documented prompts." : "Chat controls unavailable · Microphone unavailable"}</span>
      {submitEnabled && <span className="key-hint"><kbd>Enter</kbd> to send <span>·</span> <kbd>Shift+Enter</kbd> for a new line</span>}
    </div>
  </form>;
}
