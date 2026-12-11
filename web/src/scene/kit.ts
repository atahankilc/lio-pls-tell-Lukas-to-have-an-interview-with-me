/* Shared materials and small helpers for the cardboard world. */
import * as THREE from "three";

export const C = {
  desk: 0x0f211d,
  mat: 0x1d6a57,
  matLine: "#bfe9d8",
  kraft: 0xc89b62,
  kraftDark: 0x9a7242,
  kraftLight: 0xdcb983,
  paper: 0xf5f0e2,
  ink: 0x1c1b18,
  tape: 0xe9dbb2,
  body: 0xf4f2ea,
  signal: 0xf0532d,
  beam: 0xffe9a8,
};

/** Fallback colours for an agent whose appearance has none: picked by role, stable. */
export const ROLE_COLORS = ["#6aa9ff", "#b784f7", "#5fd3a2", "#ff8a5c", "#f5c542", "#ef6f9a", "#57c7d4", "#a3cf52"];

export function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** A small deterministic random stream. */
export function rng(seed: number) {
  let a = seed >>> 0 || 1;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export const clamp = THREE.MathUtils.clamp;
export const lerp = THREE.MathUtils.lerp;
export const rand = (a: number, b: number) => a + Math.random() * (b - a);
export const easeOut = (k: number) => 1 - Math.pow(1 - clamp(k, 0, 1), 3);
export const easeInOut = (k: number) => {
  k = clamp(k, 0, 1);
  return k * k * (3 - 2 * k);
};
/** Rises past 1 and settles: for things that pop into place. */
export const overshoot = (k: number) => {
  k = clamp(k, 0, 1);
  const s = 1.9;
  return 1 + (s + 1) * Math.pow(k - 1, 3) + s * Math.pow(k - 1, 2);
};

/** A damped spring towards a target. */
export class Spring {
  v: number;
  vel = 0;
  constructor(v = 0, private k = 90, private c = 13) {
    this.v = v;
  }
  step(to: number, dt: number) {
    // sub-steps keep it stable when time runs fast in a replay
    const n = Math.max(1, Math.ceil(dt / 0.02));
    const h = dt / n;
    for (let i = 0; i < n; i++) {
      this.vel += ((to - this.v) * this.k - this.vel * this.c) * h;
      this.v += this.vel * h;
    }
    return this.v;
  }
  set(v: number) {
    this.v = v;
    this.vel = 0;
  }
}

export function matte(color: THREE.ColorRepresentation, roughness = 0.9): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({ color, roughness, metalness: 0 });
}

let kraftTex: THREE.CanvasTexture | null = null;
/** Paper fibre: fine speckle and a faint corrugation, multiplied over the kraft colour. */
function kraftTexture(): THREE.CanvasTexture {
  if (kraftTex) return kraftTex;
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d")!;
  g.fillStyle = "#ffffff";
  g.fillRect(0, 0, 256, 256);
  const r = rng(7);
  for (let x = 0; x < 256; x += 4) {
    g.fillStyle = `rgba(90,60,20,${0.03 + 0.03 * Math.sin(x * 0.4)})`;
    g.fillRect(x, 0, 2, 256);
  }
  for (let i = 0; i < 2600; i++) {
    const dark = r() < 0.6;
    g.fillStyle = dark ? `rgba(70,45,15,${0.05 + r() * 0.1})` : `rgba(255,245,220,${0.08 + r() * 0.12})`;
    g.fillRect(r() * 256, r() * 256, 1 + r() * 2.5, 1);
  }
  kraftTex = new THREE.CanvasTexture(c);
  kraftTex.wrapS = kraftTex.wrapT = THREE.RepeatWrapping;
  kraftTex.colorSpace = THREE.SRGBColorSpace;
  return kraftTex;
}

const kraftMats = new Map<number, THREE.MeshStandardMaterial>();
export function kraft(color: number = C.kraft): THREE.MeshStandardMaterial {
  let m = kraftMats.get(color);
  if (!m) {
    m = new THREE.MeshStandardMaterial({ color, roughness: 0.95, metalness: 0, map: kraftTexture() });
    kraftMats.set(color, m);
  }
  return m;
}

const edgeMat = new THREE.LineBasicMaterial({ color: 0x6f4f2a, transparent: true, opacity: 0.55 });

/** A carton panel or box, with its cut edges drawn in. */
export function carton(w: number, h: number, d: number, mat: THREE.Material = kraft(), edges = true): THREE.Mesh {
  const geo = new THREE.BoxGeometry(w, h, d);
  const m = new THREE.Mesh(geo, mat);
  m.castShadow = true;
  m.receiveShadow = true;
  if (edges) addEdges(m);
  return m;
}

/** Draw a mesh's cut edges. Call after any change to its geometry. */
export function addEdges(m: THREE.Mesh) {
  m.add(new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry), edgeMat));
}

/** A flat strip lying on the ground between two points (masking tape, a label). */
export function strip(a: THREE.Vector3, b: THREE.Vector3, width: number, mat: THREE.Material, y = 0.02): THREE.Mesh {
  const len = Math.hypot(b.x - a.x, b.z - a.z);
  const m = new THREE.Mesh(new THREE.BoxGeometry(len, 0.02, width), mat);
  m.position.set((a.x + b.x) / 2, y, (a.z + b.z) / 2);
  m.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x);
  m.receiveShadow = true;
  return m;
}

/** A printed shipping label: bars and a few lines, no words. */
export function labelTexture(seed: number, accent: string): THREE.CanvasTexture {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 160;
  const g = c.getContext("2d")!;
  const r = rng(seed);
  g.fillStyle = "#f5f0e2";
  g.fillRect(0, 0, 256, 160);
  g.fillStyle = accent;
  g.fillRect(0, 0, 256, 26);
  g.fillStyle = "#1c1b18";
  g.fillRect(14, 40, 120, 9);
  g.fillRect(14, 56, 84, 6);
  g.fillRect(14, 68, 100, 6);
  let x = 14;
  while (x < 242) {
    const w = 1 + Math.floor(r() * 4);
    g.fillRect(x, 92, w, 52);
    x += w + 1 + Math.floor(r() * 3);
  }
  g.strokeStyle = "#1c1b18";
  g.lineWidth = 3;
  g.strokeRect(168, 38, 72, 40);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

export function disposeTree(root: THREE.Object3D) {
  root.traverse((o) => {
    const m = o as THREE.Mesh;
    if (m.geometry) m.geometry.dispose();
  });
}
