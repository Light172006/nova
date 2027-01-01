import { memo, useMemo } from "react";
import type { RuntimePhase } from "../protocol";
import type { Density } from "../state";
import { generateGlobe, type Node } from "./geometry";

type Palette = readonly [shadow: string, filament: string, bright: string, highlight: string];
const cyan: Palette = ["#3479a8", "#4e98d3", "#76d8ff", "#e7fbff"];
const violet: Palette = ["#564f94", "#7977c3", "#a8a8ff", "#eeeaff"];
const amber: Palette = ["#765329", "#b7873d", "#ffcb66", "#fff0cd"];
const rose: Palette = ["#713745", "#a64e67", "#f5889c", "#ffe7ed"];

type GlobeProps = {
  phase: RuntimePhase;
  density: Density;
  reducedMotion: boolean;
  palette?: Palette;
  /** Reserved for a future renderer. Static fallback has no audio-driven updates. */
  audioLevel?: number;
};

type Look = {
  palette?: Palette;
  gain: number;
  links: number;
  retain?: (node: Node) => boolean;
  light?: (node: Node) => number;
  scale?: number;
};
const looks: Record<RuntimePhase, Look> = {
  booting: { gain: .58, links: .62, retain: n => n.y > 155 + n.x * .18 || n.seed > .78, scale: .96 },
  idle: { gain: 1, links: 1 },
  listening: { gain: 1.29, links: .92, light: n => .75 + (1 - Math.abs(n.x - 335) / 350) * .65 },
  thinking: { palette: violet, gain: 1.12, links: 1.4, light: n => n.core ? 1.9 : .97 },
  speaking: { gain: 1.24, links: .94, light: n => n.core ? .6 : 1 + Math.hypot(n.x - 280, n.y - 280) / 420, scale: 1.025 },
  executing: { gain: 1.18, links: 1.16, light: n => Math.abs(n.y - 274 + (n.x - 280) * .46) < 57 ? 1.75 : .72 },
  awaiting_confirmation: { palette: amber, gain: .9, links: .85 },
  error: { palette: rose, gain: .81, links: .64, retain: n => n.x + n.y < 512 || n.seed > .32 },
  reloading: { palette: violet, gain: .65, links: .61, light: n => n.y > 282 ? 1.32 : .78, scale: .92 },
  shutting_down: { gain: .37, links: .44, retain: n => n.seed > .44, scale: .955 },
};
const geometries = new Map<Density, ReturnType<typeof generateGlobe>>();
const rounded = (n: number) => n.toFixed(1);

function artwork(phase: RuntimePhase, density: Density, base: Palette) {
  if (!geometries.has(density)) geometries.set(density, generateGlobe(density));
  const { nodes, links } = geometries.get(density)!;
  const look = looks[phase];
  const palette = look.palette ?? base;
  const retained = (n: Node) => !look.retain || look.retain(n);
  const light = (n: Node) => look.light?.(n) ?? 1;
  return ["far", "near"].map((layer, i) => {
    const inLayer = (depth: number) => i === 0 ? depth < .51 : depth >= .51;
    const paths = new Map<string, { color: string; opacity: number; width: number; segments: string[] }>();
    for (const { a, b, depth, energy, seed } of links) {
      if (!inLayer(depth) || !retained(a) || !retained(b) || seed > look.links + .32) continue;
      const glow = energy * (light(a) + light(b)) / 2;
      const color = palette[glow > .36 && depth > .48 ? 2 : depth > .54 ? 1 : 0];
      const internal = a.core || b.core ? (phase === "thinking" ? 1.85 : .65) : 1;
      const opacity = Math.max(.03, Math.round((.038 + .13 * depth + .57 * glow ** 1.65) * look.links * internal * 30) / 30);
      const width = glow > .48 ? .82 : depth > .5 ? .62 : .48;
      const key = [color, opacity, width].join("/");
      if (!paths.has(key)) paths.set(key, { color, opacity, width, segments: [] });
      paths.get(key)!.segments.push("M" + rounded(a.x) + " " + rounded(a.y) + "L" + rounded(b.x) + " " + rounded(b.y));
    }
    return <g key={layer}>
      {[...paths.entries()].map(([key, path]) => <path key={key} d={path.segments.join("")}
        fill="none" stroke={path.color} strokeOpacity={path.opacity} strokeWidth={path.width} />)}
      {nodes.filter(node => inLayer(node.depth) && retained(node)).map(node => {
        const { x, y, depth, energy, seed, id, core } = node;
        const intensity = (.22 + depth * .52 + energy * .5) * look.gain * light(node) * (core ? .72 : 1);
        const radius = (.48 + depth * .65 + energy * .82) * (.69 + seed * .5);
        const spark = !core && depth > .48 && seed > (energy > .62 ? .62 : .82) && energy > .45;
        return <g key={id}>
          {spark && <circle cx={rounded(x)} cy={rounded(y)} r={radius * 2.4} fill={palette[2]} opacity={Math.min(.19, intensity * .16)} />}
          <circle cx={rounded(x)} cy={rounded(y)} r={spark ? radius * 1.12 : radius}
            fill={palette[spark ? 3 : depth > .55 || energy > .55 ? 2 : 1]} opacity={Math.min(1, intensity)} />
        </g>;
      })}
    </g>;
  });
}

export const globePalettes = { cyan, violet };

// Keep layout and approval independent of the renderer. This is also the static WebGL fallback.
export const ParticleGlobe = memo(function ParticleGlobe({ phase, density, reducedMotion, palette = cyan }: GlobeProps) {
  const layers = useMemo(() => artwork(phase, density, palette), [phase, density, palette]);
  const scale = looks[phase].scale ?? 1;
  return <svg className="particle-globe" viewBox="18 18 524 524" aria-hidden="true"
    data-phase={phase} data-motion={reducedMotion ? "reduced" : "static"} focusable="false">
    <g transform={scale === 1 ? undefined : "translate(280 280) scale(" + scale + ") translate(-280 -280)"}>{layers}</g>
  </svg>;
});
