import schema from "../protocol/v1.json" with { type: "json" };
import type { Message } from "../protocol/message";

type Dict = Record<string, unknown>;
const object = (v: unknown): v is Dict =>
  !!v && typeof v === "object" && Object.getPrototypeOf(v) === Object.prototype;
const lookup = (table: Dict, key: string) => Object.hasOwn(table, key) ? table[key] : undefined;
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const encoder = new TextEncoder();

function matches(rule: unknown, value: unknown): boolean {
  if (Array.isArray(rule)) return rule.includes(value);
  if (object(rule)) {
    if ("items" in rule) return Array.isArray(value) && value.length <= Number(rule.max)
      && value.length >= Number(rule.min ?? 0) && value.every(item => matches(rule.items, item));
    return object(value) && Object.keys(value).every(key => !key.endsWith("?") &&
        (Object.hasOwn(rule,key) || Object.hasOwn(rule,key+"?")))
      && Object.entries(rule).every(([key,t]) => {
        const field = key.replace(/\?$/, "");
        return Object.hasOwn(value,field) ? matches(t,value[field]) : key.endsWith("?");
      });
  }
  if (typeof rule !== "string") return false;
  const ref = lookup(schema.types,rule);
  if (ref) return matches(ref,value);
  if (rule === "bool") return typeof value === "boolean";
  const bounds = lookup(schema.numbers,rule);
  if (Array.isArray(bounds)) return typeof value === "number" && (rule === "ratio" || Number.isSafeInteger(value))
    && value >= bounds[0] && value <= bounds[1];
  if (typeof value !== "string") return false;
  const limit = lookup(schema.limits,rule);
  if (typeof limit === "number") return value.length > 0 && !/[\0\uD800-\uDFFF]/u.test(value)
    && encoder.encode(value).length <= limit && (rule !== "id" || /^[A-Za-z0-9_-]+$/.test(value));
  if (rule === "uuid") return uuid.test(value);
  if (rule === "date") return value.length === 10 && matches("utc",value+"T00:00:00Z");
  return rule === "utc" && !value.startsWith("0000") && Number.isFinite(Date.parse(value))
    && new Date(value).toISOString().replace(".000Z","Z") === value;
}

export function valid(record: unknown): record is Message {
  if (!object(record)) return false;
  const {kind, name, payload} = record;
  if (typeof kind !== "string" || typeof name !== "string" || !object(payload)) return false;
  const extra = lookup(schema.kinds,kind);
  const family = lookup(schema,kind);
  if (!object(extra) || !object(family) || !Object.hasOwn(family,name)) return false;
  const turn = schema.turn.includes(name) ? {turnId:"uuid"} : {};
  return matches({...schema.common,...extra,kind:[kind],name:[name],payload:family[name],...turn},record)
    && (name !== "runtime.snapshot" || payload.lastSequence === record.sequence)
    && (name !== "approval.required" || Number(payload.page) < Number(payload.pages));
}

// The renderer receives only this projection. Worker records stay in the host.
export type RuntimeSnapshot = Extract<Message, { name: "runtime.snapshot" }>["payload"];
export type RuntimePhase = RuntimeSnapshot["phase"];
export type NativeCommand = "submit" | "turn.cancel" | "approval.deny" | "runtime.retry";
export type Status = {
  phase: RuntimePhase;
  sessionId?: string;
  revision?: number;
  degraded?: boolean;
  synthetic?: true;
  activeTurn?: string | null;
  outcome?: NonNullable<RuntimeSnapshot["lastTurn"]>["outcome"] | "none" | null;
  reason?: NonNullable<RuntimeSnapshot["lastTurn"]>["reason"];
  stage?: RuntimeSnapshot["stage"];
  canSubmit?: boolean;
  canCancel?: boolean;
  canRestart?: boolean;
  provisional?: string;
  visible?: RuntimeSnapshot["visible"];
  approval?: NonNullable<RuntimeSnapshot["approval"]>["category"];
};
export function status(value: unknown): Status {
  const common = ["phase", "sessionId", "activeTurn", "outcome", "degraded", "revision"];
  const synthetic = { stage: "stage", canSubmit: "bool", canCancel: "bool", canRestart: "bool", provisional: "text",
    visible: "answer", approval: "approvalCategory", reason: "terminalReason" };
  if (!object(value) || !matches("phase",value.phase) ||
      !Object.keys(value).every(k => common.includes(k) || (value.synthetic === true && (k === "synthetic" || Object.hasOwn(synthetic, k)))) ||
      ("sessionId" in value && !matches("uuid",value.sessionId)) ||
      (value.activeTurn != null && !matches("uuid",value.activeTurn)) ||
      (value.outcome != null && value.outcome !== "none" && !matches("outcome",value.outcome)) ||
      ("revision" in value && !matches("index", value.revision)) ||
      !Object.entries(synthetic).every(([key, rule]) => !(key in value) || matches(rule, value[key])) ||
      ("degraded" in value && typeof value.degraded !== "boolean")) throw Error("Invalid runtime status");
  return value as Status;
}
