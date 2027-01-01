import type { Message } from "../protocol/message";
import type { RuntimePhase, RuntimeSnapshot, Status } from "./protocol";
import { fixtures, followup, longAnswer } from "./fixtures";

export type Answer = NonNullable<RuntimeSnapshot["visible"]> & {
  citations?: readonly { label: string; source: string }[];
};
export type OperationStage = Extract<Message, { name: "phase.changed" }>["payload"]["stage"];
export type Panel = "customization" | "mission";
export type Period = Extract<Message, { name: "history.period"; kind: "command" }>["payload"]["tier"];
export type Category = "Appearance" | "Intelligence" | "Personality" | "Voice" | "Memory" | "Activity" | "Automation" | "Permissions" | "Advanced settings";
export type Density = "low" | "standard" | "high";
export type Appearance = { density: Density; accent: "cyan" | "violet"; text: number; reducedMotion: boolean; contrast: boolean };
export type Layout = Record<Panel, boolean> & { focus: boolean };
export type ApprovalPreview = {
  category: Extract<Message, { name: "approval.required" }>["payload"]["category"];
  target: string;
  consequences: string[];
  action: string;
  validity: "pending" | "expired";
};
type Sample = Extract<Message, { name: "metrics.sample" }>["payload"]["samples"][number];
export type Measurement = { state: "available"; sample: Sample } | { state: "unavailable" | "stale" | "error" };
export type HistoryState = "populated" | "empty" | "disabled" | "expired" | "error";
export type RuntimeView = {
  phase: RuntimePhase;
  status: string;
  capabilities: RuntimeSnapshot["capabilities"];
  activeTurn?: { stage: OperationStage; operation: string };
  answer?: Answer;
  error?: string;
  approval?: ApprovalPreview;
  placement?: string;
  model?: string;
  measurements?: Partial<Record<Sample["metric"], Measurement>>;
  history?: HistoryState;
};
type Review = { runtime: RuntimeView; scenario: RuntimePhase };
export type State = {
  native: RuntimeView;
  review?: Review;
  layout: Layout;
  drawer?: Panel;
  category: Category;
  appearance: Appearance;
  fixtureSettings: Partial<Record<Category, Record<string, boolean | number | string>>>;
  draft: string;
  expanded: boolean;
  period: Period;
  periodOffset: number;
};

export const phases = {
  booting: "Booting", idle: "Idle", listening: "Listening", thinking: "Thinking",
  speaking: "Speaking", executing: "Executing", awaiting_confirmation: "Awaiting confirmation",
  error: "Error", reloading: "Reloading", shutting_down: "Shutting down",
} satisfies Record<RuntimePhase, string>;

export const defaultLayout: Layout = { customization: true, mission: true, focus: false };
export const defaultAppearance: Appearance = { density: "standard", accent: "cyan", text: 100, reducedMotion: false, contrast: false };
const layoutKey = "nova.event-horizon.layout.v1";

export function loadLayout(): Layout {
  try {
    const value = JSON.parse(localStorage.getItem(layoutKey) ?? "null");
    const keys = Object.keys(defaultLayout) as (keyof Layout)[];
    if (value && keys.every(key => typeof value[key] === "boolean")) {
      return { customization: value.customization, mission: value.mission, focus: value.focus };
    }
  } catch { /* Storage can be disabled. */ }
  return defaultLayout;
}

export function saveLayout(layout: Layout) {
  try { localStorage.setItem(layoutKey, JSON.stringify(layout)); } catch { /* Keep the current in-memory layout. */ }
}

function projection(snapshot: Status): RuntimeView {
  const { phase, degraded } = snapshot;
  const status = degraded ? "Worker unresponsive" : phase === "idle" ? "Local worker ready" :
    phase === "error" ? "Worker unavailable · Restart NOVA" :
    phase === "booting" ? "Local worker starting" : "Local worker";
  return { phase, status, capabilities: [], error: degraded || phase === "error" ? status : undefined };
}

export function initialState(preview: boolean, layout = defaultLayout): State {
  return {
    native: projection({ phase: "booting" }),
    review: preview ? { runtime: fixtures.idle, scenario: "idle" } : undefined,
    layout, category: "Appearance", appearance: defaultAppearance, fixtureSettings: {},
    draft: "", expanded: false, period: "day", periodOffset: 0,
  };
}

export const currentRuntime = (state: State) => state.review?.runtime ?? state.native;
export const canSubmit = (state: State) => !!state.review && currentRuntime(state).capabilities.includes("submit");
export const canStop = (state: State) => !!state.review && currentRuntime(state).capabilities.includes("turn.cancel");
export const panelPresentation = (panel: Panel, width: number): "inline" | "folded" | "drawer" => {
  if (width < 1040) return "drawer";
  return panel === "customization" && width < 1200 ? "folded" : "inline";
};

type Action =
  | { type: "native"; snapshot: Status }
  | { type: "review"; enabled: boolean }
  | { type: "scenario"; phase: RuntimePhase }
  | { type: "draft"; value: string }
  | { type: "submit" | "stop" | "deny" | "expand" | "toggleFocus" | "closeDrawer" }
  | { type: "togglePanel" | "openDrawer"; panel: Panel }
  | { type: "category"; category: Category }
  | { type: "appearance"; value: Partial<Appearance> }
  | { type: "fixtureSetting"; category: Category; label: string; value: boolean | number | string }
  | { type: "period"; period: Period }
  | { type: "periodOffset"; delta: number };

export type Dispatch = (action: Action) => void;

function showReview(state: State, runtime: RuntimeView, scenario: RuntimePhase): State {
  return { ...state, review: { runtime, scenario }, expanded: false };
}

export function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "native": {
      const native = projection(action.snapshot);
      return native.phase === state.native.phase && native.status === state.native.status ? state : { ...state, native };
    }
    case "review":
      return { ...state, review: action.enabled ? { runtime: fixtures.idle, scenario: "idle" } : undefined,
        draft: "", expanded: false, periodOffset: 0 };
    case "scenario":
      return state.review ? showReview({ ...state, periodOffset: 0 }, fixtures[action.phase], action.phase) : state;
    case "draft": return canSubmit(state) ? { ...state, draft: action.value } : state;
    case "submit": {
      if (!canSubmit(state) || !state.draft.trim()) return state;
      const answer = /\b(long|detail|guide)\b/i.test(state.draft) ? longAnswer : followup;
      return showReview({ ...state, draft: "" }, { ...fixtures.idle, status: "Fixture response ready", answer }, "idle");
    }
    case "stop":
      return canStop(state) ? showReview(state, { ...fixtures.idle, answer: currentRuntime(state).answer, status: "Fixture stopped" }, "idle") : state;
    case "deny":
      return state.review && state.review.runtime.approval ?
        showReview(state, { ...fixtures.idle, answer: undefined, status: "Fixture request denied" }, "idle") : state;
    case "expand": return currentRuntime(state).answer ? { ...state, expanded: !state.expanded } : state;
    case "toggleFocus": return { ...state, drawer: undefined, layout: { ...state.layout, focus: !state.layout.focus } };
    case "togglePanel": return { ...state, layout: { ...state.layout, [action.panel]: !state.layout[action.panel] } };
    case "openDrawer": return { ...state, drawer: action.panel };
    case "closeDrawer": return { ...state, drawer: undefined };
    case "category": return { ...state, category: action.category };
    case "appearance": return { ...state, appearance: { ...state.appearance, ...action.value } };
    case "fixtureSetting": return { ...state, fixtureSettings: { ...state.fixtureSettings,
      [action.category]: { ...state.fixtureSettings[action.category], [action.label]: action.value } } };
    case "period": return { ...state, period: action.period, periodOffset: 0 };
    case "periodOffset": return { ...state, periodOffset: Math.max(-12, Math.min(0, state.periodOffset + action.delta)) };
  }
}
