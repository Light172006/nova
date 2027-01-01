import { useEffect } from "react";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { status } from "./protocol";
import type { Dispatch } from "./state";

export function useRuntimeStatus(dispatch: Dispatch) {
  useEffect(() => {
    if (!isTauri()) return;
    let stopped = false;
    let sessionId: string | undefined;
    let timer: number;
    async function check() {
      try {
        const snapshot = status(await invoke("runtime_snapshot", { version: 1, sessionId }));
        sessionId = snapshot.sessionId;
        if (!stopped) dispatch({ type: "native", snapshot });
      } catch {
        // Rediscover the session on the next poll if the worker restarted.
        sessionId = undefined;
        if (!stopped) dispatch({ type: "native", snapshot: { phase: "error" } });
      }
      if (!stopped) timer = window.setTimeout(check, 2000);
    }
    void check();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [dispatch]);
}
