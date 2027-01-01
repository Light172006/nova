import type { RuntimePhase } from "./protocol";
import type { Answer, Measurement, Period, RuntimeView } from "./state";

const answer: Answer = {
  status: "success", needs_followup: false,
  result: "Event Horizon is ready for review. Choose a runtime phase above or try a message in the composer.",
};
export const followup: Answer = {
  status: "success", needs_followup: true,
  result: "This is a local example response. Would you like a short summary or a detailed guide?",
};
export const longAnswer: Answer = {
  status: "success", needs_followup: false,
  citations: [{ label: "Event Horizon field guide", source: "Bundled review fixture" }],
  result: [
    "**Event Horizon field guide**\nThe globe and the activity panel respond to the selected example phase. Use Focus mode to give the globe more room.",
    "- Open Customization to change the globe density.\n- Open Mission Control to compare available and missing measures.\n- Use Escape to close a drawer and return to its control.",
    "An example of a read-only status record:",
    "```json\n{\n  \"phase\": \"idle\",\n  \"source\": \"synthetic\"\n}\n```",
    "Review states illustrate the information you would need before committing an operation. The target, consequence, and validity are shown separately.",
    "Try a narrow window and compare the same content. The latest answer scrolls independently, and the composer remains available below.",
    "The activity ledger groups outcomes by day, week, or month. Older sample periods show what an empty or expired period looks like.",
    "Example citation [1] is bundled as text for safe reading.",
  ].join("\n\n"),
};

const available = (metric: "cpu" | "gpu" | "vram" | "ram" | "ttft" | "speed", value: number,
  unit: "percent" | "MiB" | "ms" | "tokens/s"): Measurement => ({ state: "available", sample: { metric, value, unit } });

const base = {
  capabilities: [], model: "Gemma 2 · 2B", placement: "Local GPU", history: "populated",
  measurements: {
    gpu: available("gpu", 12, "percent"), vram: available("vram", 2432, "MiB"),
    cpu: available("cpu", 4, "percent"), ram: available("ram", 7854, "MiB"),
    ttft: { state: "unavailable" }, speed: { state: "unavailable" },
  },
} satisfies Partial<RuntimeView>;

export const fixtures: Record<RuntimePhase, RuntimeView> = {
  booting: { ...base, phase: "booting", status: "Preparing local runtime", model: undefined, placement: undefined, measurements: {}, history: "empty" },
  idle: { ...base, phase: "idle", status: "Ready for input", capabilities: ["submit"], answer },
  listening: { ...base, phase: "listening", status: "Listening preview", capabilities: ["turn.cancel"],
    activeTurn: { operation: "Voice input", stage: "transcription" } },
  thinking: { ...base, phase: "thinking", status: "Preparing an answer", capabilities: ["turn.cancel"],
    activeTurn: { operation: "Local response", stage: "generation" },
    answer: { status: "partial", needs_followup: false, result: "**Partial result**\nThe workspace overview is ready. The example checklist is still in progress." },
    measurements: { ...base.measurements, gpu: available("gpu", 46, "percent"), ttft: available("ttft", 680, "ms") } },
  speaking: { ...base, phase: "speaking", status: "Playback preview", capabilities: ["turn.cancel"],
    activeTurn: { operation: "Read answer aloud", stage: "playback" }, answer: longAnswer,
    measurements: { ...base.measurements, ttft: available("ttft", 680, "ms"), speed: available("speed", 48, "tokens/s") } },
  executing: { ...base, phase: "executing", status: "Running a sample operation", capabilities: ["turn.cancel"],
    activeTurn: { operation: "Review workspace", stage: "execution" } },
  awaiting_confirmation: {
    ...base, phase: "awaiting_confirmation", status: "Review the operation below",
    activeTurn: { operation: "Move sample report", stage: "review" },
    approval: {
      category: "automation", target: "Example workspace / Archive / sample-report.txt",
      consequences: [
        "The example report would move from Inbox to Archive.",
        "A file already at the destination would remain in place. The move would be refused.",
        "Any shortcuts that point to the previous example location would need to be updated.",
      ],
      action: "Confirm move", validity: "pending",
    },
  },
  error: { ...base, phase: "error", status: "Sample worker unavailable", error: "The sample worker stopped responding.",
    answer: { status: "error", needs_followup: false, result: "The example operation could not finish. Select another review phase to continue." },
    history: "error", measurements: { gpu: { state: "error" }, vram: { state: "stale" }, cpu: { state: "error" }, ram: { state: "stale" } } },
  reloading: {
    ...base, phase: "reloading", status: "Preparing a sample model", placement: undefined, history: "expired",
    measurements: { gpu: { state: "stale" }, vram: { state: "stale" } },
    approval: { category: "automation", target: "Example workspace / Archive / sample-report.txt",
      consequences: ["Reloading invalidated the example move request."], action: "Confirm move", validity: "expired" },
  },
  shutting_down: { ...base, phase: "shutting_down", status: "Releasing sample resources", measurements: {}, history: "disabled" },
};

export const sampleHistory = [
  { date: "2027-01-01", time: "14:32", action: "Local response", outcome: "Completed" },
  { date: "2027-01-01", time: "14:18", action: "Workspace review", outcome: "Denied" },
  { date: "2027-01-01", time: "13:54", action: "Runtime check", outcome: "Completed" },
  { date: "2026-12-31", time: "16:10", action: "Local response", outcome: "Completed" },
  { date: "2026-12-27", time: "09:25", action: "Workspace review", outcome: "Completed" },
  { date: "2026-12-02", time: "11:40", action: "Runtime check", outcome: "Interrupted" },
] as const;

export function historyPeriod(period: Period, offset: number) {
  const end = new Date(Date.UTC(2027, 0, 1));
  const start = new Date(end);
  if (period === "month") {
    start.setUTCMonth(offset, 1);
    end.setUTCMonth(offset + 1, 0);
  } else {
    const days = period === "week" ? 7 : 1;
    end.setUTCDate(1 + offset * days);
    start.setUTCDate(2 + offset * days - days);
  }
  const format = new Intl.DateTimeFormat("en", { month: "short", day: period === "month" ? undefined : "numeric", year: period === "week" ? undefined : "numeric", timeZone: "UTC" });
  const label = period === "week" ? format.formatRange(start, end) : format.format(end);
  const rows = sampleHistory.filter(row => Date.parse(row.date) >= start.valueOf() && Date.parse(row.date) <= end.valueOf());
  return { label, rows };
}
