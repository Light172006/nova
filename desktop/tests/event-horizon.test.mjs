import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { after, before, test } from "node:test";
import { chromium } from "playwright";
import { createServer, preview } from "vite";
import tauri from "../src-tauri/tauri.conf.json" with { type: "json" };

const origin = "http://127.0.0.1:1427";
const evidence = process.env.NOVA_UI_SCREENSHOTS;
let browser, server, source, state, geometry;
before(async () => {
  server = await preview({ logLevel: "error", preview: { host: "127.0.0.1", port: 1427, strictPort: true,
    headers: { "Content-Security-Policy": tauri.app.security.csp } } });
  source = await createServer({ logLevel: "error", server: { middlewareMode: true, hmr: false, watch: null } });
  [state, geometry] = await Promise.all([source.ssrLoadModule("/src/state.ts"), source.ssrLoadModule("/src/globe/geometry.ts")]);
  browser = await chromium.launch({ channel: "msedge" });
  if (evidence) await mkdir(evidence, { recursive: true });
});
after(async () => {
  await browser?.close();
  await source?.close();
  await server?.close();
});

async function app(action, options = {}, prepare) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...options });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await prepare?.(page);
    await page.goto(origin, { waitUntil: "domcontentloaded", timeout: 15000 });
    await page.getByRole("heading", { name: "Event Horizon" }).waitFor();
    await action(page);
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
  }
}

async function shot(target, name) {
  if (evidence) await target.screenshot({ path: join(evidence, name + ".png") });
}
const button = (page, name) => page.getByRole("button", { name, exact: true });
const scenario = page => page.getByRole("combobox", { name: "Review phase" });

test("authoritative reducer isolates fixture actions, replaces replies and preserves panel choices", () => {
  const { initialState, reducer, currentRuntime, panelPresentation } = state;
  const native = initialState(false);
  for (const action of [{ type: "draft", value: "example" }, { type: "submit" }, { type: "stop" },
    { type: "deny" }, { type: "scenario", phase: "thinking" }]) assert.equal(reducer(native, action), native);
  let review = initialState(true);
  const first = currentRuntime(review).answer;
  review = reducer(review, { type: "draft", value: "a detailed guide" });
  review = reducer(review, { type: "expand" });
  review = reducer(review, { type: "submit" });
  assert.notEqual(currentRuntime(review).answer, first);
  assert.equal(review.expanded, false);
  assert.equal(review.draft, "");
  review = reducer(review, { type: "togglePanel", panel: "mission" });
  const layout = review.layout;
  assert.equal(panelPresentation("customization", 1200), "inline");
  assert.equal(panelPresentation("customization", 1199), "folded");
  assert.equal(panelPresentation("mission", 1039), "drawer");
  review = reducer(review, { type: "openDrawer", panel: "mission" });
  assert.equal(review.layout, layout);
  review = reducer(review, { type: "toggleFocus" });
  assert.deepEqual(review.layout, { ...layout, focus: true });
  assert.equal(review.drawer, undefined);
  review = reducer(review, { type: "native", snapshot: { phase: "error" } });
  assert.equal(currentRuntime(review).phase, "idle");
  review = reducer(review, { type: "review", enabled: false });
  assert.equal(currentRuntime(review).phase, "error");
});

test("geometry is seeded, bounded, organically distributed and has sparse internal particles", () => {
  for (const density of ["low", "standard", "high"]) {
    const sample = geometry.generateGlobe(density);
    assert.deepEqual(sample, geometry.generateGlobe(density));
    assert.ok(sample.nodes.length >= 350 && sample.nodes.length <= 1030);
    assert.ok(sample.links.length > sample.nodes.length && sample.links.length < sample.nodes.length * 3);
    assert.ok(sample.nodes.some(node => node.core));
    assert.ok(sample.nodes.some(node => node.depth < .1));
    assert.ok(sample.nodes.some(node => node.depth > .9));
    const radii = sample.nodes.filter(node => !node.core)
      .map(node => Math.hypot((node.x - 280) * (1 - node.z * .155 / 201), (node.y - 280) * (1 - node.z * .155 / 201), node.z));
    assert.ok(Math.max(...radii) - Math.min(...radii) > 60);
  }
});

test("all phase labels have unique static artwork and an explicit synthetic source", async () => {
  await app(async page => {
    await shot(page, "browser-default-1440x900");
    await shot(page.locator(".globe-frame"), "browser-globe");
    assert.equal(await page.getByText("Synthetic data", { exact: true }).count(), 1);
    const artwork = new Set();
    for (const [phase, label] of Object.entries(state.phases)) {
      await scenario(page).selectOption(phase);
      const globe = page.locator(".particle-globe");
      assert.equal(await globe.getAttribute("data-phase"), phase);
      assert.equal(await page.locator(".runtime-phase").innerText(), label);
      artwork.add(await globe.innerHTML());
      if (phase === "awaiting_confirmation") await shot(page, "browser-awaiting-confirmation");
      if (phase === "error") await shot(page, "browser-error");
    }
    assert.equal(artwork.size, 10);
  });
});

test("composer keyboard, response replacement, long-content scrolling, expansion and stop", async () => {
  await app(async page => {
    const input = page.getByRole("textbox", { name: "Ask NOVA" });
    await input.focus();
    await page.keyboard.type("one");
    await page.keyboard.press("Shift+Enter");
    await page.keyboard.type("two");
    assert.equal(await input.inputValue(), "one\ntwo");
    await page.keyboard.press("Escape");
    assert.equal(await input.inputValue(), "");
    assert.equal(await button(page, "Submit").isDisabled(), true);
    assert.equal(await button(page, "Microphone unavailable").isDisabled(), true);
    await page.keyboard.type("short");
    await page.keyboard.press("Enter");
    assert.equal(await input.inputValue(), "");
    assert.equal(await page.getByText("Follow-up requested", { exact: true }).count(), 1);
    await input.fill("Detailed guide");
    await page.keyboard.press("Enter");
    assert.equal(await page.getByText("Follow-up requested", { exact: true }).count(), 0);
    const response = page.getByRole("region", { name: "Response content" });
    assert.equal(await response.getByRole("list").count(), 1);
    assert.equal(await response.getByRole("link").count(), 0);
    assert.ok(await response.locator("pre code").innerText().then(text => text.includes('"source": "synthetic"')));
    assert.ok(await response.evaluate(element => element.scrollHeight > element.clientHeight));
    await response.focus();
    await response.press("End");
    await page.waitForFunction(() => document.getElementById("response-content").scrollTop > 0);
    const collapsed = await response.evaluate(element => element.clientHeight);
    await button(page, "Expand response").click();
    const expanded = await response.evaluate(element => { element.scrollTop = 0; return element.clientHeight; });
    assert.ok(expanded > collapsed);
    await shot(page, "browser-expanded-response");
    await button(page, "Copy response").click();
    await page.getByText("Response copied.", { exact: true }).waitFor();
    assert.match(await page.evaluate(() => window.novaCopiedText), /Event Horizon field guide/);
    await scenario(page).selectOption("thinking");
    assert.equal(await input.isDisabled(), true);
    await button(page, "Stop").click();
    assert.equal(await page.locator(".runtime-description").innerText(), "Fixture stopped");
    assert.equal(await input.isEnabled(), true);
  }, {}, page => page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async text => { window.novaCopiedText = text; } } });
  }));
});

test("allowlisted formatting escapes markup and leaves supplied URLs inert", async () => {
  const { renderToStaticMarkup } = await import("react-dom/server");
  const { createElement } = await import("react");
  const { FormattedReply } = await source.ssrLoadModule("/src/LatestResponse.tsx");
  const hostile = '<img src="example.invalid/test">\n\n[Link](https://example.invalid)\n\n**Valid emphasis**\n\n- Item';
  const markup = renderToStaticMarkup(createElement(FormattedReply, { text: hostile }));
  assert.ok(markup.includes("&lt;img"));
  assert.ok(markup.includes("<strong>Valid emphasis</strong>"));
  assert.ok(markup.includes("<li>Item</li>"));
  assert.doesNotMatch(markup, /<img|<a\b|href=/);
});

test("responsive panels retain manual preferences and focus mode across reload", async () => {
  await app(async page => {
    await button(page, "Customization").click();
    assert.equal(await page.locator("aside.customization").count(), 0);
    await page.setViewportSize({ width: 1100, height: 700 });
    assert.equal(await button(page, "Customization").getAttribute("aria-haspopup"), "dialog");
    assert.equal(await page.locator("aside.mission").count(), 1);
    await button(page, "Customization").click();
    assert.equal(await page.getByRole("dialog").isVisible(), true);
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Customization");
    await page.setViewportSize({ width: 1440, height: 900 });
    assert.equal(await page.locator("aside.customization").count(), 0);
    await button(page, "Customization").click();
    await button(page, "Focus mode").click();
    assert.equal(await page.locator("aside").count(), 0);
    await shot(page, "browser-focus");
    await page.reload();
    assert.equal(await button(page, "Focus mode").getAttribute("aria-pressed"), "true");
    await button(page, "Focus mode").click();
    assert.equal(await page.locator("aside").count(), 2);
  });
});

test("narrow drawers trap keyboard focus and restore it on dismissal", async () => {
  await app(async page => {
    assert.equal(await page.locator("aside").count(), 0);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 960);
    await shot(page, "browser-narrow-960x640");
    const toggle = button(page, "Customization");
    await toggle.focus();
    await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog", { name: "Customization" });
    await drawer.waitFor();
    for (let i = 0; i < 16; i++) {
      await page.keyboard.press("Tab");
      assert.equal(await drawer.evaluate(element => element.contains(document.activeElement) || document.activeElement === document.body), true);
    }
    await shot(page, "browser-customization-drawer");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.activeElement?.getAttribute("aria-label") === "Customization");
    await button(page, "Mission Control").click();
    await page.getByRole("dialog", { name: "Mission Control" }).waitFor();
    await button(page, "Close Mission Control").click();
    assert.equal(await page.getByRole("dialog").count(), 0);
    assert.equal(await button(page, "Mission Control").evaluate(element => element === document.activeElement), true);
  }, { viewport: { width: 960, height: 640 } });
});

test("approval starts on Deny and remains reachable with expanded details and reduced viewport", async () => {
  await app(async page => {
    await scenario(page).selectOption("awaiting_confirmation");
    const deny = button(page, "Deny");
    await page.waitForFunction(() => document.activeElement?.textContent === "Deny");
    assert.equal(await button(page, "Confirm move").isDisabled(), true);
    assert.equal(await page.getByRole("textbox", { name: "Ask NOVA" }).isDisabled(), true);
    await page.getByText("Review all consequences", { exact: true }).click();
    await deny.focus();
    const box = await deny.boundingBox();
    assert.ok(box.y >= 0 && box.y + box.height <= 320);
    await page.keyboard.press("Enter");
    assert.equal(await page.getByText("Fixture request denied").count(), 2);
    await scenario(page).selectOption("reloading");
    assert.equal(await page.getByText("Expired fixture").isVisible(), true);
    assert.equal(await button(page, "Confirm move").isDisabled(), true);
  }, { viewport: { width: 480, height: 320 }, deviceScaleFactor: 2 });
});

test("emulated 100–200% display density keeps composer and Deny reachable", async () => {
  for (const scale of [1, 1.25, 1.5, 1.75, 2]) {
    const viewport = { width: Math.floor(1440 / scale), height: Math.floor(900 / scale) };
    await app(async page => {
      assert.equal(await page.evaluate(() => devicePixelRatio), scale);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), viewport.width);
      const composer = page.getByRole("textbox", { name: "Ask NOVA" });
      await composer.focus();
      const input = await composer.boundingBox();
      assert.ok(input.y >= 0 && input.y + input.height <= viewport.height);
      await scenario(page).selectOption("awaiting_confirmation");
      const deny = button(page, "Deny");
      await deny.focus();
      const box = await deny.boundingBox();
      assert.ok(box.y >= 0 && box.y + box.height <= viewport.height);
    }, { viewport, deviceScaleFactor: scale });
  }
});

test("short Windows client keeps review input, response and approval usable", async () => {
  const viewport = { width: 962, height: 520 };
  await app(async page => {
    await button(page, "Enter review mode").click();
    const composer = page.getByRole("textbox", { name: "Ask NOVA" });
    const input = await composer.boundingBox();
    assert.ok(input.y >= 0 && input.y + input.height <= viewport.height);
    await page.mouse.click(input.x + input.width / 2, input.y + input.height / 2);
    assert.ok(await composer.evaluate(element => document.activeElement === element));
    await page.keyboard.type("detailed guide");
    await page.keyboard.press("Enter");
    await button(page, "Expand response").click();
    const expandedInput = await composer.boundingBox();
    assert.ok(expandedInput.y + expandedInput.height <= viewport.height, "Expanded response clips the composer");
    await page.keyboard.press("Tab");
    const response = page.getByRole("region", { name: "Response content" });
    assert.ok(await response.evaluate(element => document.activeElement === element));
    await page.keyboard.press("End");
    await page.waitForFunction(() => document.getElementById("response-content").scrollTop > 0);
    for (const name of ["Customization", "Mission Control"]) {
      const opener = button(page, name);
      await opener.press("Enter");
      await page.getByRole("dialog", { name }).waitFor();
      await page.keyboard.press("Escape");
      assert.ok(await opener.evaluate(element => document.activeElement === element));
    }
    await scenario(page).selectOption("awaiting_confirmation");
    const deny = button(page, "Deny");
    await page.waitForFunction(() => document.activeElement?.textContent === "Deny");
    const bounds = await deny.boundingBox();
    assert.ok(bounds.y >= 0 && bounds.y + bounds.height <= viewport.height);
    assert.ok(await button(page, "Confirm move").isDisabled());
    await page.keyboard.press("Enter");
    assert.ok(await scenario(page).evaluate(element => document.activeElement === element));
  }, { viewport, deviceScaleFactor: 2 }, page => page.addInitScript(() => {
    window.isTauri = true;
    window.__TAURI_INTERNALS__ = { invoke: async () => ({ phase: "idle" }) };
  }));
});

test("telemetry reports unavailable, stale and failed metrics with a dash and source context", async () => {
  await app(async page => {
    const metrics = page.locator(".telemetry");
    assert.match(await metrics.innerText(), /GPU utilization\s+12%/);
    assert.match(await metrics.innerText(), /Time to first token\s+—\s+Unavailable/);
    await scenario(page).selectOption("error");
    assert.match(await metrics.innerText(), /GPU memory\s+—\s+Stale/);
    assert.match(await metrics.innerText(), /GPU utilization\s+—\s+Read error/);
    assert.equal(await page.getByText("Sample activity could not be read.").isVisible(), true);
    await scenario(page).selectOption("idle");
    const history = page.locator(".activity-history");
    assert.equal(await history.getByRole("listitem").count(), 3);
    await button(page, "Week").click();
    assert.equal(await history.getByRole("listitem").count(), 5);
    await button(page, "Month").click();
    await button(page, "Previous period").click();
    assert.equal(await history.getByRole("listitem").count(), 3);
    await button(page, "Previous period").click();
    assert.equal(await history.getByText("No activity in this period.").isVisible(), true);
    await scenario(page).selectOption("shutting_down");
    assert.equal(await history.getByText("Sample activity history is disabled.").isVisible(), true);
  });
});

test("reduced motion is static, forced colors apply, fixture settings stay in memory", async () => {
  await app(async page => {
    const globe = page.locator(".particle-globe");
    assert.equal(await globe.getAttribute("data-motion"), "reduced");
    assert.equal(await globe.evaluate(element => getComputedStyle(element).animationName), "none");
    assert.equal(await page.evaluate(() => matchMedia("(forced-colors: active)").matches), true);
    await button(page, "Voice").click();
    const speech = page.getByRole("switch", { name: "Speech playback" });
    await speech.check();
    await button(page, "Permissions").click();
    await button(page, "Voice").click();
    assert.equal(await speech.isChecked(), true);
    await button(page, "Appearance").click();
    await page.getByText("Accessibility", { exact: true }).click();
    const before = await page.locator(".response-content").evaluate(element => getComputedStyle(element).fontSize);
    await page.getByRole("slider", { name: "Response text size" }).fill("150");
    const after = await page.locator(".response-content").evaluate(element => getComputedStyle(element).fontSize);
    assert.equal(parseFloat(after), parseFloat(before) * 1.5);
    await page.getByRole("switch", { name: "High contrast" }).check();
    assert.equal(await page.locator(".app-shell").getAttribute("data-contrast"), "true");
  }, { reducedMotion: "reduce", forcedColors: "active" });
});

test("normal launch and synthetic review keep the status-only Tauri boundary", async () => {
  await app(async page => {
    const runtime = page.getByText("Local worker ready", { exact: true });
    await runtime.first().waitFor();
    assert.equal(await button(page, "Submit").isDisabled(), true);
    await button(page, "Enter review mode").click();
    await scenario(page).selectOption("awaiting_confirmation");
    await button(page, "Deny").click();
    await page.getByRole("textbox", { name: "Ask NOVA" }).fill("test input");
    await button(page, "Submit").click();
    await scenario(page).selectOption("thinking");
    await button(page, "Stop").click();
    await button(page, "Exit review mode").click();
    await runtime.first().waitFor();
    const calls = await page.evaluate(() => window.novaTestCalls);
    assert.ok(calls.length >= 1);
    assert.ok(calls.every(([command, args]) => command === "runtime_snapshot" &&
      args.version === 1 && Object.keys(args).every(key => key === "version" || key === "sessionId")));
  }, {}, page => page.addInitScript(() => {
    window.isTauri = true;
    window.novaTestCalls = [];
    window.__TAURI_INTERNALS__ = { invoke: async (command, args) => {
      window.novaTestCalls.push([command, args]);
      return { phase: "idle" };
    } };
  }));
});

test("native controls wait for acceptance and display snapshots through Stop and recovery", async () => {
  await app(async page => {
    const input = page.getByRole("textbox", { name: "Ask NOVA" });
    const response = page.getByRole("region", { name: "Response content" });
    await button(page, "Expand response").click();
    await input.fill("fictional one");
    await input.press("Shift+Enter");
    await input.pressSequentially("two");
    await input.press("Enter");
    await page.getByRole("alert").getByText(/documented synthetic/).waitFor();
    assert.equal(await input.inputValue(), "fictional one\ntwo");
    assert.match(await response.innerText(), /Previous answer/);
    assert.ok(await input.evaluate(element => element.getBoundingClientRect().bottom <= innerHeight));

    await input.press("Enter");
    await page.waitForFunction(() => window.calls.length === 2);
    assert.match(await response.innerText(), /Previous answer/);
    assert.equal(await button(page, "Submit").isDisabled(), true);
    await page.keyboard.press("Enter");
    await page.evaluate(() => window.accept());
    await page.getByText("Streaming response").waitFor();
    assert.equal(await input.inputValue(), "");
    assert.equal(await button(page, "Copy response").isDisabled(), true);
    assert.equal(await page.evaluate(() => window.calls.length), 2);

    await page.evaluate(() => window.advance({
      phase: "idle", activeTurn: null, outcome: "completed", provisional: undefined, canCancel: false,
      visible: { status: "partial", result: "Final <img src=canary> https://example.invalid", needs_followup: true },
    }));
    await response.getByText("Partial result").waitFor();
    assert.doesNotMatch(await response.innerText(), /Streaming response|Provisional/);
    assert.equal(await response.locator("img,a").count(), 0);
    assert.equal(await response.getByText("Follow-up requested").count(), 1);

    await page.evaluate(() => window.turn());
    await page.getByText("Streaming response").waitFor();
    await button(page, "Stop").click();
    await page.getByText("Stop requested…", { exact: true }).first().waitFor();
    assert.equal(await page.getByText("Streaming response").count(), 0);
    assert.equal(await response.isVisible(), true);
    await page.evaluate(() => window.stopped());
    await page.getByText("Turn cancelled", { exact: true }).first().waitFor();

    await page.evaluate(() => window.advance({ phase: "reloading", outcome: "unknown", canSubmit: false }));
    await page.getByText("Restarting the local worker", { exact: true }).first().waitFor();
    await page.evaluate(() => window.advance({ phase: "idle", canSubmit: true, sessionId: "aaaaaaaa-0000-4000-8000-000000000000" }));
    await page.getByText(/Turn outcome unknown/).first().waitFor();
    assert.equal(await input.isEnabled(), true);
    assert.deepEqual(await page.evaluate(() => window.calls.map(([, args]) => args.command)), ["submit", "submit", "turn.cancel"]);

    await page.evaluate(() => window.advance({ phase: "error", sessionId: undefined, outcome: "none", canSubmit: false, canRestart: true }));
    await button(page, "Retry worker").click();
    await page.getByText("Restarting the local worker", { exact: true }).first().waitFor();
    assert.deepEqual(await page.evaluate(() => window.calls.at(-1)[1]), { command: "runtime.retry", version: 1 });
  }, { viewport: { width: 960, height: 518 } }, page => page.addInitScript(() => {
    window.isTauri = true;
    window.calls = [];
    let snapshot = { phase: "idle", revision: 1, synthetic: true, canSubmit: true,
      sessionId: "bbbbbbbb-0000-4000-8000-000000000000",
      visible: { status: "success", result: "Previous answer\n\n".repeat(24), needs_followup: false } };
    window.advance = changes => {
      snapshot = { ...snapshot, ...changes, revision: snapshot.revision + 1 };
      return JSON.parse(JSON.stringify(snapshot));
    };
    window.turn = () => window.advance({ phase: "thinking", stage: "generation", canCancel: true,
      activeTurn: "cccccccc-0000-4000-8000-000000000000", visible: undefined, provisional: "Provisional" });
    window.__TAURI_INTERNALS__ = { invoke: async (command, args) => {
      if (command === "runtime_snapshot") return JSON.parse(JSON.stringify(snapshot));
      window.calls.push([command, args]);
      if (window.calls.length === 1) throw "restricted_input";
      if (args.command === "runtime.retry") return window.advance({ phase: "reloading", canRestart: undefined });
      return new Promise(resolve => {
        if (args.command === "submit") window.accept = () => resolve(window.turn());
        else window.stopped = () => resolve(window.advance({ phase: "idle", activeTurn: null,
          stage: undefined, canCancel: false, outcome: "cancelled", provisional: undefined }));
      });
    } };
  }));
});
