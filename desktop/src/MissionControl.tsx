import { historyPeriod } from "./fixtures";
import { Icon } from "./Icon";
import { currentRuntime, type Dispatch, type HistoryState, type Period, type RuntimeView, type State } from "./state";

const metrics = [
  ["gpu", "GPU utilization"], ["vram", "GPU memory"], ["cpu", "CPU utilization"],
  ["ram", "System RAM"], ["ttft", "Time to first token"], ["speed", "Generation rate"],
] as const;
const periods: Period[] = ["day", "week", "month"];
const unavailable = { unavailable: "Unavailable", stale: "Stale", error: "Read error" } as const;
const historyMessage: Record<Exclude<HistoryState, "populated">, string> = {
  empty: "No activity in this period.",
  disabled: "Sample activity history is disabled.",
  expired: "This sample period is outside the retention window.",
  error: "Sample activity could not be read.",
};

function Telemetry({ runtime }: { runtime: RuntimeView }) {
  return <section aria-labelledby="telemetry-title" className="telemetry">
    <h3 id="telemetry-title">Telemetry</h3>
    <dl>
      {metrics.map(([id, label]) => {
        const measurement = runtime.measurements?.[id];
        if (measurement?.state !== "available") return <div className="telemetry-row" key={id}>
          <dt>{label}</dt>
          <dd><span className="metric-value" aria-hidden="true">—</span> <span className="metric-note">
            {unavailable[measurement?.state ?? "unavailable"]}
          </span></dd>
        </div>;
        const { value, unit } = measurement.sample;
        const formatted = unit === "MiB" ? (value / 1024).toFixed(2) + " GiB" :
          unit === "percent" ? value + "%" : value + " " + unit;
        return <div className="telemetry-row" key={id}>
          <dt>{label}</dt>
          <dd><span className="metric-value">{formatted}</span>
            {unit === "percent" && <meter aria-label={label} min={0} max={100} value={value} />}</dd>
        </div>;
      })}
    </dl>
  </section>;
}

function ActivityHistory({ state, dispatch }: { state: State; dispatch: Dispatch }) {
  const { period, periodOffset, review } = state;
  const view = currentRuntime(state).history ?? "disabled";
  const { label, rows } = historyPeriod(period, periodOffset);
  return <section aria-labelledby="history-title" className="activity-history">
    <h3 id="history-title">Activity history</h3>
    <div className="periods" role="group" aria-label="History period">
      {periods.map(item => <button key={item} type="button" disabled={!review} aria-pressed={period === item}
        onClick={() => dispatch({ type: "period", period: item })}>{item[0].toUpperCase() + item.slice(1)}</button>)}
    </div>
    {review ? <>
      <div className="period-date">
        <button type="button" className="icon-button" aria-label="Previous period" disabled={periodOffset <= -12}
          onClick={() => dispatch({ type: "periodOffset", delta: -1 })}><Icon name="left" size={15} /></button>
        <span aria-live="polite">{label}</span>
        <button type="button" className="icon-button" aria-label="Next period" disabled={periodOffset === 0}
          onClick={() => dispatch({ type: "periodOffset", delta: 1 })}><Icon name="right" size={15} /></button>
      </div>
      {view === "populated" && rows.length ? <>
        <p className="history-count">{rows.length} {rows.length === 1 ? "event" : "events"} <span>·</span> {rows.filter(row => row.outcome === "Completed").length} completed</p>
        <ul className="history-list">
          {rows.map(row => <li key={row.date + row.time}>
            <span className={row.outcome === "Completed" ? "history-dot completed" : "history-dot"} aria-hidden="true" />
            <div><span>{row.action}</span><small>{row.outcome} <span>·</span> <time dateTime={row.date + "T" + row.time + ":00Z"}>{period === "day" ? row.time : row.date.slice(5)}</time></small></div>
          </li>)}
        </ul>
      </> : <p className="history-empty">{historyMessage[view === "populated" ? "empty" : view]}</p>}
    </> : <p className="history-empty">Activity history is unavailable in this release.</p>}
  </section>;
}

export function MissionControl({ state, dispatch }: { state: State; dispatch: Dispatch }) {
  const runtime = currentRuntime(state);
  return <>
    <h2 id="mission-title" className="panel-title"><Icon name="activity" />Mission Control</h2>
    <p className="panel-source"><span className="status-dot" />{state.review ? "Synthetic data" : state.snapshot?.synthetic ? "Local worker · Synthetic input" : "Runtime status only"}</p>
    <section className="operation-card" aria-labelledby="operation-title">
      <h3 id="operation-title">Runtime</h3>
      <dl>
        <div><dt>Active model</dt><dd>{runtime.model ?? "—"}</dd></div>
        <div><dt>Model placement</dt><dd>{runtime.placement ?? "—"}</dd></div>
        <div><dt>Current operation</dt><dd>{runtime.activeTurn?.operation ?? "—"}</dd></div>
        <div><dt>Execution stage</dt><dd className="stage-value">{runtime.activeTurn?.stage ?? "—"}</dd></div>
      </dl>
    </section>
    <Telemetry runtime={runtime} />
    <ActivityHistory state={state} dispatch={dispatch} />
  </>;
}
