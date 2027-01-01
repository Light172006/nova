import { useEffect, useRef } from "react";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { status, type NativeCommand } from "./protocol";
import { canStop, canSubmit, type Dispatch, type State } from "./state";

const errors: Record<string, string> = {
  busy: "A turn is already active. Wait for it to finish or use Stop.",
  duplicate: "This request was already received. Check the current turn.",
  stale: "The active turn or worker session changed. Check the current status and try again.",
  expired: "This review expired. Check the current turn before submitting again.",
  not_ready: "The worker is recovering or the model is unavailable. Check the runtime status.",
  invalid_request: "Enter a valid message or select the current turn control.",
  restricted_input: "Use one of the documented synthetic verification prompts.",
  restricted: "Private desktop chat is restricted pending the privacy review.",
  worker: "The worker disconnected. Check the runtime status before sending another request.",
  uncertain: "The worker acknowledgement was lost. Check the current turn before retrying.",
};

export function useRuntimeStatus(dispatch: Dispatch) {
  useEffect(() => {
    if (!isTauri()) return;
    let stopped = false;
    let sessionId: string | undefined;
    let timer: number;
    let delay = 500;
    async function check() {
      try {
        const snapshot = status(await invoke("runtime_snapshot", { version: 1, sessionId }));
        sessionId = snapshot.sessionId;
        delay = snapshot.synthetic ? snapshot.activeTurn ? 50 : 150 : 1000;
        if (!stopped) dispatch({ type: "native", snapshot });
      } catch {
        // Rediscover the session on the next poll if the worker restarted.
        sessionId = undefined;
        delay = 100;
      }
      if (!stopped) timer = window.setTimeout(check, delay);
    }
    void check();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [dispatch]);
}

export function useRuntimeCommand(state: State, dispatch: Dispatch) {
  const inFlight = useRef(false);
  return async (command: NativeCommand) => {
    const snapshot = state.snapshot;
    if (!snapshot || state.review || inFlight.current) return;
    let args;
    if (command === "runtime.retry") {
      if (!snapshot.canRestart) return;
      args = { version: 1, command };
    } else {
      if (!snapshot.sessionId) return;
      if (command === "submit" ? !canSubmit(state) || !state.draft.trim() :
          command === "turn.cancel" ? !canStop(state) : !state.native.approval) return;
      const data = command === "submit" ? { text: state.draft } : { turnId: snapshot.activeTurn };
      args = { version: 1, sessionId: snapshot.sessionId, command, ...data };
    }
    inFlight.current = true;
    dispatch({ type: "nativeRequest", command });
    try {
      const result = status(await invoke("runtime_text", args));
      dispatch({ type: "nativeAccepted", command, snapshot: result });
    } catch (error) {
      const message = typeof error === "string" && Object.hasOwn(errors, error) ? errors[error] : errors.uncertain;
      dispatch({ type: "nativeRejected", message });
    } finally {
      inFlight.current = false;
    }
  };
}
