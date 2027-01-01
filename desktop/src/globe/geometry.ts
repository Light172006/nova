import type { Density } from "../state";

type Vector = { x: number; y: number; z: number };
export type Node = Vector & { id: number; depth: number; energy: number; core: boolean; seed: number };
export type Link = { a: Node; b: Node; depth: number; energy: number; seed: number };
const tau = Math.PI * 2;
const budgets = { low: 460, standard: 875, high: 1030 } satisfies Record<Density, number>;

function generator(seed: number) {
  return () => {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}

function sphere(longitude: number, latitude: number): Vector {
  const horizontal = Math.cos(latitude);
  return { x: horizontal * Math.cos(longitude), y: Math.sin(latitude), z: horizontal * Math.sin(longitude) };
}

function radius({ x, y, z }: Vector) {
  // Broad lobes set the silhouette. Lower-amplitude oblique waves break up the ridges.
  return 1 + .115 * Math.sin(4.9 * x + 2.8 * y - 2.5 * z) * Math.cos(3.6 * y + 1.25 * z)
    + .079 * Math.cos(6 * z + 2.5 * x - 2 * y)
    + .048 * Math.sin(10 * x - 7 * y + 3 * z) * Math.cos(6 * y + 4 * z);
}

const distanceSquared = (a: Vector, b: Vector) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2;

export function generateGlobe(density: Density) {
  const random = generator(0x21c097bb);
  const count = budgets[density];
  const nodes: Node[] = [];
  const links: Link[] = [];

  function add(vector: Vector, scale: number, energy: number, core = false) {
    const { x, y, z } = vector;
    const depth = Math.min(1, Math.max(0, .5 + z * scale * .46));
    const perspective = 201 * scale / (1 - z * scale * .155);
    nodes.push({ id: nodes.length, x: 280 + x * perspective, y: 280 - y * perspective,
      z: z * scale * 201, depth, energy, core, seed: random() });
  }

  for (let i = 0; i < Math.floor(count * .42); i++) {
    const direction = sphere(random() * tau, Math.asin(random() * 2 - 1));
    add(direction, radius(direction) + (random() - .5) * .075, random() * .54);
  }

  // Follow a handful of tilted, broken surface folds with uneven falloff and gaps.
  const folds = [
    { start: .05, sweep: 5.5, height: .12, bend: .81, frequency: 1.1, shift: .7 },
    { start: .3, sweep: 4.5, height: -.24, bend: .72, frequency: 1.34, shift: 2.2 },
    { start: 1.8, sweep: 4.7, height: .22, bend: .91, frequency: .95, shift: 3.9 },
    { start: 3.4, sweep: 3.2, height: -.18, bend: .67, frequency: 1.38, shift: 1.5 },
  ];
  for (const fold of folds) {
    for (let i = 0; i < Math.floor(count * .067); i++) {
      const fraction = random();
      const t = fold.start + fraction * fold.sweep;
      const peak = (1 + Math.sin(t * 2.4 + fold.shift)) / 2;
      if (peak < .21 && random() < .66) continue;
      const width = (.045 + .2 * (1 - peak)) * (random() + random() - 1);
      const latitude = fold.height + fold.bend * Math.sin(t * fold.frequency + fold.shift) + .14 * Math.sin(t * 3.3) + width;
      const direction = sphere(t + .12 * Math.sin(t * 2) + width, latitude);
      add(direction, radius(direction) + (random() - .5) * (.055 + .08 * (1 - peak)), .3 + peak * random() * .7);
    }
  }
  // Local clusters trace three separate folds rising toward the viewer. Gaps between
  // the folds expose the rear filaments and prevent a bright, closed perimeter.
  const ridges = [
    { start: 2.23, end: 4.74, depth: .32, lift: .22, offset: .43 },
    { start: -.68, end: 1.56, depth: .34, lift: .28, offset: 1.8 },
    { start: .79, end: 2.94, depth: .61, lift: .26, offset: -.6 },
  ];
  for (const ridge of ridges) {
    for (let i = 0; i < Math.floor(count * .082); i++) {
      const t = random();
      const envelope = Math.sin(Math.PI * t);
      const width = (random() + random() - 1) * (.08 + .08 * (1 - envelope));
      const angle = ridge.start + t * (ridge.end - ridge.start) + width * .53;
      const z = ridge.depth + ridge.lift * Math.sin(5.4 * t + ridge.offset) + width;
      const span = Math.sqrt(1 - z * z);
      const direction = { x: span * Math.cos(angle), y: span * Math.sin(angle), z };
      add(direction, radius(direction) + width * .56, .46 + envelope * (.2 + random() * .34));
    }
  }
  for (let i = 0; i < Math.floor(count * .09); i++) {
    const direction = sphere(random() * tau, Math.asin(random() * 2 - 1));
    add(direction, .18 + Math.sqrt(random()) * .79, random() * .5, true);
  }

  const cell = 64;
  const key = (x: number, y: number, z: number) => [x, y, z].join(",");
  const buckets = new Map<string, Node[]>();
  const grid = ({ x, y, z }: Vector) => [Math.floor(x / cell), Math.floor(y / cell), Math.floor(z / cell)] as const;
  for (const node of nodes) {
    const bucket = key(...grid(node));
    if (!buckets.has(bucket)) buckets.set(bucket, []);
    buckets.get(bucket)!.push(node);
  }
  const degree = new Uint8Array(nodes.length);
  for (const a of nodes) {
    const [x, y, z] = grid(a);
    const neighbors: { b: Node; distance: number }[] = [];
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (let dz = -1; dz <= 1; dz++) {
          for (const b of buckets.get(key(x + dx, y + dy, z + dz)) ?? []) {
            if (b.id <= a.id || degree[b.id] >= 7) continue;
            const distance = distanceSquared(a, b);
            if (distance < cell ** 2 && distance > 18) neighbors.push({ b, distance });
          }
        }
      }
    }
    neighbors.sort((left, right) => left.distance - right.distance);
    const limit = a.energy > .68 ? 4 : a.energy > .42 ? 3 : a.seed > .32 ? 2 : 1;
    for (const { b, distance } of neighbors.slice(0, Math.min(limit, 7 - degree[a.id]))) {
      const energy = (a.energy + b.energy) * .5 * (1 - .3 * Math.sqrt(distance) / cell);
      links.push({ a, b, depth: (a.depth + b.depth) / 2, energy, seed: random() });
      degree[a.id]++;
      degree[b.id]++;
    }
    // A few longer, dim connections give open regions depth without filling their gaps.
    const bridge = neighbors.at(-1);
    if (bridge && neighbors.length > limit && a.seed > .81 && bridge.distance > 1000 && degree[a.id] < 7 && degree[bridge.b.id] < 7) {
      const { b } = bridge;
      links.push({ a, b, depth: (a.depth + b.depth) / 2, energy: a.energy * .38, seed: random() });
      degree[a.id]++;
      degree[b.id]++;
    }
  }
  return { nodes: nodes.sort((a, b) => a.depth - b.depth), links: links.sort((a, b) => a.depth - b.depth) };
}
