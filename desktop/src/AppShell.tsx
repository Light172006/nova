import { useEffect, useReducer, useRef, useSyncExternalStore, type ReactNode } from "react";
import { isTauri } from "@tauri-apps/api/core";
import { ApprovalReview } from "./ApprovalReview";
import { Composer } from "./Composer";
import { CustomizationPanel } from "./CustomizationPanel";
import { ParticleGlobe, globePalettes } from "./globe/ParticleGlobe";
import { Icon, NovaMark } from "./Icon";
import { LatestResponse } from "./LatestResponse";
import { MissionControl } from "./MissionControl";
import type { RuntimePhase } from "./protocol";
import { useRuntimeCommand, useRuntimeStatus } from "./runtime-status";
import { canSubmit, currentRuntime, initialState, loadLayout, panelPresentation, phases, reducer, saveLayout,
  type Dispatch, type Panel, type State } from "./state";

const panelNames = { customization: "Customization", mission: "Mission Control" };
const panels = ["customization", "mission"] as const;
const reducedMotionQuery = "(prefers-reduced-motion: reduce)";
const narrowQuery = "(max-width: 1039.99px)";
const foldedQuery = "(max-width: 1199.99px)";
const matches = (query: string) => window.matchMedia(query).matches;

function subscribeLayout(change: () => void) {
  const queries = [narrowQuery, foldedQuery, reducedMotionQuery].map(query => window.matchMedia(query));
  queries.forEach(query => query.addEventListener("change", change));
  return () => queries.forEach(query => query.removeEventListener("change", change));
}
const viewport = () => matches(narrowQuery) ? 960 : matches(foldedQuery) ? 1040 : 1200;
const reducedMotion = () => matches(reducedMotionQuery);

function Header({ state, dispatch, width }: { state: State; dispatch: Dispatch; width: number }) {
  const runtime = currentRuntime(state);
  return <header className="app-header">
    <div className="brand"><NovaMark /><span>NOVA</span></div>
    <div className="header-runtime" data-phase={runtime.phase}>
      <span className="header-mode">{state.review ? "Review mode" : state.snapshot?.synthetic ? "Synthetic verification" : "Local runtime"}</span>
      <span className="header-health"><span className="status-dot" />{runtime.status}</span>
    </div>
    <div className="header-actions">
      {state.review && <label className="scenario">
        <span className="sr-only">Review phase</span>
        <select id="review-phase" aria-label="Review phase" value={state.review.scenario}
          onChange={event => dispatch({ type: "scenario", phase: event.target.value as RuntimePhase })}>
          {Object.entries(phases).map(([phase, label]) => <option key={phase} value={phase}>{label}</option>)}
        </select>
      </label>}
      <button className="text-button review-button" type="button" aria-pressed={!!state.review}
        disabled={!!state.request || !!state.snapshot?.activeTurn}
        aria-label={state.review ? "Exit review mode" : "Enter review mode"} onClick={() => dispatch({ type: "review", enabled: !state.review })}>
        <Icon name="terminal" size={15} /><span>{state.review ? "Exit review" : "Review"}</span>
      </button>
      {!state.layout.focus && panels.map(panel => {
        const inline = panelPresentation(panel, width) === "inline";
        return <button key={panel} className="icon-button panel-button" type="button"
          aria-label={panelNames[panel]} title={panelNames[panel]}
          aria-expanded={inline ? state.layout[panel] : state.drawer === panel}
          aria-controls={(inline ? state.layout[panel] : state.drawer === panel) ? panel + "-panel" : undefined}
          aria-haspopup={inline ? undefined : "dialog"}
          onClick={() => dispatch({ type: inline ? "togglePanel" : "openDrawer", panel })}>
          <Icon name={panel === "customization" ? "leftPanel" : "rightPanel"} />
        </button>;
      })}
      <button className="text-button focus-button" type="button" aria-label="Focus mode"
        aria-pressed={state.layout.focus} onClick={() => dispatch({ type: "toggleFocus" })}>
        <Icon name="focus" size={16} /><span>Focus</span>
      </button>
    </div>
  </header>;
}

function Drawer({ panel, close, children }: { panel: Panel; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const opener = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return <dialog ref={ref} className={"panel-drawer " + panel} id={panel + "-panel"}
    aria-labelledby={panel + "-title"} onCancel={event => { event.preventDefault(); close(); }}>
    <button type="button" className="icon-button drawer-close" aria-label={"Close " + panelNames[panel]} onClick={close}>
      <Icon name="close" />
    </button>
    {children}
  </dialog>;
}

function EventHorizon({ state, dispatch, systemReduced }: { state: State; dispatch: Dispatch; systemReduced: boolean }) {
  const runtime = currentRuntime(state);
  const { appearance, expanded } = state;
  const { phase, status, approval, answer } = runtime;
  const request = useRuntimeCommand(state, dispatch);
  const restoreAfterDeny = useRef(false);
  const ready = canSubmit(state);
  useEffect(() => {
    if (!ready || !restoreAfterDeny.current) return;
    restoreAfterDeny.current = false;
    if (document.activeElement === document.body) document.getElementById("composer-input")?.focus();
  }, [ready]);
  const deny = () => {
    if (state.review) {
      dispatch({ type: "deny" });
      document.getElementById("review-phase")?.focus();
    } else {
      restoreAfterDeny.current = true;
      void request("approval.deny");
    }
  };
  return <main className="workspace" id="event-horizon" tabIndex={-1} aria-labelledby="horizon-title"
    data-expanded={expanded} data-approval={!!approval} data-request-error={!!state.requestError && !state.review}>
    <section className="horizon" aria-labelledby="horizon-title">
      <h1 id="horizon-title">Event Horizon</h1>
      <div className="globe-frame">
        <ParticleGlobe phase={phase} palette={globePalettes[appearance.accent]} density={appearance.density}
          reducedMotion={systemReduced || appearance.reducedMotion} />
      </div>
      <div className="horizon-status" role="status" data-phase={phase}>
        <p className="runtime-phase"><span className="status-dot" />{phases[phase]}</p>
        <p className="runtime-description">{status}</p>
      </div>
    </section>
    <div className="console">
      <div className="sr-only" role="status" aria-atomic="true">
        {answer && !answer.provisional && (answer.status === "partial" ? "A partial response is available." :
          answer.status === "error" ? "The response ended with an error." :
          answer.needs_followup ? "Latest response available. A follow-up was requested." : "Latest response available.")}
      </div>
      {runtime.error && !answer && <div className="runtime-error"><Icon name="alert" />{runtime.error}
        {!state.review && state.snapshot?.canRestart && <button className="text-button" type="button" disabled={!!state.request}
          onClick={() => void request("runtime.retry")}>Retry worker</button>}
      </div>}
      {state.requestError && !state.review && <p className="runtime-error" role="alert"><Icon name="alert" />{state.requestError}</p>}
      {approval && <ApprovalReview preview={approval} deny={deny} busy={!!state.request} />}
      {(answer || !approval) && <LatestResponse answer={answer} expanded={expanded}
        expand={() => dispatch({ type: "expand" })} />}
      <Composer state={state} dispatch={dispatch} submitText={() => void request("submit")} stopTurn={() => void request("turn.cancel")} />
    </div>
  </main>;
}

export function AppShell() {
  const [state, dispatch] = useReducer(reducer, undefined, () => initialState(!isTauri(), loadLayout()));
  const width = useSyncExternalStore(subscribeLayout, viewport);
  const systemReduced = useSyncExternalStore(subscribeLayout, reducedMotion);
  useRuntimeStatus(dispatch);
  useEffect(() => saveLayout(state.layout), [state.layout]);
  const activeDrawer = !state.layout.focus && state.drawer && panelPresentation(state.drawer, width) !== "inline" ? state.drawer : undefined;
  useEffect(() => {
    if (state.drawer && !activeDrawer) dispatch({ type: "closeDrawer" });
  }, [state.drawer, activeDrawer]);
  const left = width >= 1200 && !state.layout.focus && state.layout.customization;
  const right = width >= 1040 && !state.layout.focus && state.layout.mission;
  const content = (panel: Panel) => panel === "customization" ? <CustomizationPanel state={state} dispatch={dispatch} /> :
    <MissionControl state={state} dispatch={dispatch} />;
  return <div className="app-shell" data-contrast={state.appearance.contrast} data-text={state.appearance.text}>
    <a className="skip-link" href="#event-horizon" onClick={event => {
      event.preventDefault();
      document.getElementById("event-horizon")?.focus();
    }}>Skip to Event Horizon</a>
    <Header state={state} width={width} dispatch={dispatch} />
    <div className="app-body" data-left={left} data-right={right} data-focus={state.layout.focus}>
      {left && <aside className="side-panel customization" id="customization-panel" aria-labelledby="customization-title">{content("customization")}</aside>}
      <EventHorizon state={state} dispatch={dispatch} systemReduced={systemReduced} />
      {right && <aside className="side-panel mission" id="mission-panel" aria-labelledby="mission-title">{content("mission")}</aside>}
    </div>
    {activeDrawer && <Drawer key={activeDrawer} panel={activeDrawer} close={() => dispatch({ type: "closeDrawer" })}>
      {content(activeDrawer)}
    </Drawer>}
  </div>;
}
