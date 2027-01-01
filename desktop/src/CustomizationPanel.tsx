import { Icon, type IconName } from "./Icon";
import type { Appearance, Category, Dispatch, State } from "./state";

const categories: Record<Category, IconName> = {
  Appearance: "appearance", Intelligence: "intelligence", Personality: "personality",
  Voice: "mic", Memory: "memory", Activity: "activity", Automation: "automation",
  Permissions: "permissions", "Advanced settings": "settings",
};

type Setting =
  | { label: string; initial: boolean; description: string }
  | { label: string; options: readonly string[] }
  | { label: string; range: readonly [min: number, max: number, step: number, initial: number]; unit?: string };
const settings: Record<Exclude<Category, "Appearance">, { group: string; fields: Setting[] }> = {
  Intelligence: { group: "Model and generation", fields: [
    { label: "Local model", options: ["Gemma 2 · 2B", "Example compact model"] },
    { label: "Reply token limit", range: [128, 2048, 128, 512] },
    { label: "Context budget", range: [2048, 32768, 2048, 8192] },
  ] },
  Personality: { group: "Response style", fields: [
    { label: "Tone", options: ["Balanced", "Direct", "Conversational"] },
    { label: "Detail level", options: ["Concise", "Standard", "Detailed"] },
  ] },
  Voice: { group: "Audio preferences", fields: [
    { label: "Speech playback", initial: false, description: "Preview the playback preference." },
    { label: "Voice", options: ["Example voice", "Example alternate voice"] },
    { label: "Playback speed", range: [75, 150, 5, 100], unit: "%" },
    { label: "Wake phrase", initial: false, description: "Preview the opt-in setting." },
  ] },
  Memory: { group: "Recall preferences", fields: [
    { label: "Recall", initial: false, description: "Preview semantic recall." },
    { label: "Recall limit", range: [1, 20, 1, 5] },
    { label: "Profile", initial: false, description: "Preview explicit profile facts." },
  ] },
  Activity: { group: "History preferences", fields: [
    { label: "Activity history", initial: true, description: "Preview activity summaries." },
    { label: "Retention", range: [30, 3650, 10, 90], unit: " days" },
  ] },
  Automation: { group: "Workspace preferences", fields: [
    { label: "Automation", initial: false, description: "Preview the workflow toggle." },
    { label: "Coding workspace", options: ["None selected", "Example workspace"] },
  ] },
  Permissions: { group: "Capability preferences", fields: [
    { label: "Web research", initial: false, description: "Preview access to online sources." },
    { label: "Hosted models", initial: false, description: "Preview external model access." },
    { label: "Microphone consent", initial: false, description: "Preview the consent control." },
  ] },
  "Advanced settings": { group: "Configuration preview", fields: [
    { label: "Settings view", options: ["Structured fields", "YAML preview", "Credential presence"] },
    { label: "Show setting sources", initial: true, description: "Preview default, configuration, and environment labels." },
  ] },
};

function Toggle({ label, description, checked, change }: {
  label: string; description?: string; checked: boolean; change: (value: boolean) => void;
}) {
  return <label className="toggle-row">
    <span>{label}{description && <small>{description}</small>}</span>
    <input type="checkbox" role="switch" aria-label={label} checked={checked} onChange={event => change(event.target.checked)} />
  </label>;
}

function AppearanceControls({ appearance, dispatch }: { appearance: Appearance; dispatch: Dispatch }) {
  return <>
    <details open>
      <summary>Globe <Icon name="chevron" size={14} /></summary>
      <div className="settings-fields">
        <label className="field">Particle density
          <select value={appearance.density} onChange={event => dispatch({ type: "appearance", value: { density: event.target.value as Appearance["density"] } })}>
            <option value="low">Low</option><option value="standard">Standard</option><option value="high">High</option>
          </select>
        </label>
        <fieldset className="accents">
          <legend>Globe accent</legend>
          <label><input name="accent" type="radio" checked={appearance.accent === "cyan"} onChange={() => dispatch({ type: "appearance", value: { accent: "cyan" } })} />
            <span className="swatch cyan" />Ice cyan</label>
          <label><input name="accent" type="radio" checked={appearance.accent === "violet"} onChange={() => dispatch({ type: "appearance", value: { accent: "violet" } })} />
            <span className="swatch violet" />Periwinkle</label>
        </fieldset>
      </div>
    </details>
    <details>
      <summary>Accessibility <Icon name="chevron" size={14} /></summary>
      <div className="settings-fields">
        <label className="field"><span>Response text size <output>{appearance.text}%</output></span>
          <input type="range" aria-label="Response text size" min="90" max="150" step="5" value={appearance.text} onChange={event => dispatch({ type: "appearance", value: { text: Number(event.target.value) } })} />
        </label>
        <Toggle label="Reduce motion" checked={appearance.reducedMotion} change={reducedMotion => dispatch({ type: "appearance", value: { reducedMotion } })} />
        <Toggle label="High contrast" checked={appearance.contrast} change={contrast => dispatch({ type: "appearance", value: { contrast } })} />
      </div>
    </details>
  </>;
}

function FixtureSettings({ category, values = {}, dispatch }: {
  category: Exclude<Category, "Appearance">; values?: State["fixtureSettings"][Category]; dispatch: Dispatch;
}) {
  const { group, fields } = settings[category];
  return <details open>
    <summary>{group} <Icon name="chevron" size={14} /></summary>
    <div className="settings-fields">
      {fields.map((setting) => {
        const { label } = setting;
        const set = (value: boolean | number | string) => dispatch({ type: "fixtureSetting", category, label, value });
        if ("initial" in setting) return <Toggle key={label} label={label} description={setting.description}
          checked={Boolean(values[label] ?? setting.initial)} change={set} />;
        if ("options" in setting) return <label key={label} className="field">{label}
          <select value={String(values[label] ?? setting.options[0])} onChange={event => set(event.target.value)}>
            {setting.options.map(option => <option key={option}>{option}</option>)}
          </select></label>;
        const [min, max, step, initial] = setting.range;
        const value = Number(values[label] ?? initial);
        return <label key={label} className="field"><span>{label} <output>{value}{setting.unit}</output></span>
          <input type="range" aria-label={label} min={min} max={max} step={step} value={value} onChange={event => set(Number(event.target.value))} />
        </label>;
      })}
    </div>
  </details>;
}

export function CustomizationPanel({ state, dispatch }: { state: State; dispatch: Dispatch }) {
  const { category, appearance } = state;
  return <>
    <h2 id="customization-title" className="panel-title"><Icon name="settings" />Customization</h2>
    <nav aria-label="Customization categories" className="settings-nav">
      {(Object.keys(categories) as Category[]).map(item => <button key={item} type="button"
        aria-current={item === category ? "true" : undefined} onClick={() => dispatch({ type: "category", category: item })}>
        <Icon name={categories[item]} size={16} />{item}
      </button>)}
    </nav>
    <section className="selected-settings" aria-labelledby="category-title">
      <h3 id="category-title">{category}</h3>
      {category === "Appearance" ? <AppearanceControls appearance={appearance} dispatch={dispatch} /> : <>
        <p className="muted settings-note">Fixture settings · changes stay in this preview</p>
        <FixtureSettings key={category} category={category} values={state.fixtureSettings[category]} dispatch={dispatch} />
      </>}
    </section>
  </>;
}
