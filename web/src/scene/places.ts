/* Where things stand on the mat, and the cartons that stand there.

   The office is an open tray in the middle, the data room a smaller tray beside it, the
   customer's plant to the right. Suppliers are built along the far edge in the order they
   are discovered, each at the end of its own strip of tape from the junction. */
import * as THREE from "three";
import { C, addEdges, carton, hash, kraft, labelTexture, matte, rng, strip } from "./kit";

const V = (x: number, z: number, y = 0) => new THREE.Vector3(x, y, z);

export const HUB = V(0, 0);
export const JUNCTION = V(0, -8.2);
export const SKY_Y = 7.2;
export const HQ_BACK = V(0, -3.7);
const HQ_LEFT = V(-5.7, 0.2);
const HQ_RIGHT = V(5.7, 0.2);
const ARCHIVE = V(-10.9, 0.2);
const ARCHIVE_DOOR = V(-7.9, 0.2);

// the middle of the far edge stays free: that is where the sky hangs
const SUPPLIER_ANGLES = [-24, 24, -50, 50, -73, 73, -92, 92];
const SUPPLIER_ANGLES_OUTER = [-12, 12, -37, 37, -61, 61, -83, 83];
const ACCENTS = ["#e4572e", "#2f6fde", "#e9b213", "#1f9d6b", "#b04fd1", "#16a3b8", "#e0457b"];

export function supplierSpot(n: number): THREE.Vector3 {
  const ring = Math.floor(n / 8);
  const list = ring % 2 ? SUPPLIER_ANGLES_OUTER : SUPPLIER_ANGLES;
  const a = (list[n % 8] * Math.PI) / 180;
  const grow = 1 + ring * 0.46;
  return V(Math.sin(a) * 16.8 * grow, -5.6 - Math.cos(a) * 9.4 * grow);
}

export function customerSpot(n: number): THREE.Vector3 {
  if (n === 0) return V(12, -0.2);
  const side = n % 2 ? 1 : -1;
  return V(13.5, -0.2 + side * Math.ceil(n / 2) * 9.5);
}

export interface Site {
  id: string;
  kind: string;
  group: THREE.Group;
  road: THREE.Group | null;
  centre: THREE.Vector3;
  /** Points from the office hub out to this place's gate. */
  route: THREE.Vector3[];
  slot(i: number): THREE.Vector3;
  labelAt: THREE.Vector3;
  mailAt: THREE.Vector3;
  radius: number; // how far it reaches, for framing the camera
  born: number; // scene time it was built; negative = already standing
  leaving: number; // scene time it started packing up, or -1
  tick?: (t: number) => void;
}

/** A row-by-row grid of standing spots, filled from the middle outwards. */
function grid(origin: THREE.Vector3, cols: number[], rows: number[]): (i: number) => THREE.Vector3 {
  return (i) => {
    const r = Math.floor(i / cols.length);
    const z = r < rows.length ? rows[r] : rows[rows.length - 1] + (r - rows.length + 1) * 1.9;
    return V(origin.x + cols[i % cols.length], origin.z + z);
  };
}

function tray(w: number, d: number, doors: { side: "back" | "left" | "right"; at: number }[]): THREE.Group {
  const g = new THREE.Group();
  const H = 0.8, T = 0.12, GAP = 2.3;
  const floor = carton(w, 0.1, d, kraft(C.kraftLight));
  floor.position.y = 0.05;
  floor.castShadow = false;
  g.add(floor);
  const wall = (len: number, x: number, z: number, alongX: boolean, h = H) => {
    if (len <= 0.05) return;
    const m = alongX ? carton(len, h, T) : carton(T, h, len);
    m.position.set(x, h / 2 + 0.1, z);
    g.add(m);
  };
  const run = (side: "back" | "left" | "right", len: number, fixed: number, alongX: boolean) => {
    const door = doors.find((x) => x.side === side);
    if (!door) return wall(len, alongX ? 0 : fixed, alongX ? fixed : 0, alongX);
    const a = door.at - GAP / 2 + len / 2, b = len / 2 - door.at - GAP / 2;
    const ca = -len / 2 + a / 2, cb = len / 2 - b / 2;
    wall(a, alongX ? ca : fixed, alongX ? fixed : ca, alongX);
    wall(b, alongX ? cb : fixed, alongX ? fixed : cb, alongX);
  };
  run("back", w, -d / 2, true);
  run("left", d, -w / 2, false);
  run("right", d, w / 2, false);
  wall(w, 0, d / 2, true, 0.22); // a low lip at the front, so everyone inside stays in view
  return g;
}

function flap(len: number, depth: number): THREE.Mesh {
  const m = carton(len, 0.07, depth, kraft(), false);
  m.geometry.translate(0, 0, -depth / 2);
  addEdges(m);
  return m;
}

function sticker(w: number, h: number, seed: number, accent: string): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshStandardMaterial({ map: labelTexture(seed, accent), roughness: 0.8 }));
  return m;
}

function buildHQ(): Partial<Site> & { group: THREE.Group } {
  const g = tray(11.6, 7.6, [{ side: "back", at: 0 }, { side: "left", at: 0.2 }, { side: "right", at: 0.2 }]);
  // the lid, folded back
  for (const s of [-1, 1]) {
    const f = flap(4.5, 2.2);
    f.position.set(s * 3.5, 0.9, -3.8);
    f.rotation.x = 0.95;
    g.add(f);
  }
  for (const s of [-1, 1]) {
    const f = carton(0.07, 1.5, 2.6, kraft(), false);
    f.geometry.translate(0, 0.75, 0);
    addEdges(f);
    f.position.set(s * 5.8, 0.9, -1.9);
    f.rotation.z = -s * 1.15;
    g.add(f);
  }
  // desks along the back wall
  const r = rng(11);
  for (const x of [-4.4, -2.6, 2.6, 4.4]) {
    const d = carton(1.25, 0.62, 0.7, kraft(C.kraftDark));
    d.position.set(x, 0.41, -3.2);
    const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.02, 0.36), matte(C.paper));
    sheet.position.set(x + (r() - 0.5) * 0.4, 0.74, -3.2);
    sheet.rotation.y = (r() - 0.5) * 0.7;
    g.add(d, sheet);
  }
  // a flag on a stick
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 4.2, 8), matte(0xd9c7a0));
  pole.position.set(-5.2, 2.1, -3.3);
  pole.castShadow = true;
  const shape = new THREE.Shape();
  shape.moveTo(0, 0);
  shape.lineTo(1.5, -0.42);
  shape.lineTo(0, -0.84);
  shape.closePath();
  const pennant = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshStandardMaterial({ color: C.signal, roughness: 0.8, side: THREE.DoubleSide }));
  pennant.position.set(-5.2, 4.15, -3.3);
  pennant.castShadow = true;
  g.add(pole, pennant);
  const label = sticker(1.9, 1.2, 3, "#1c1b18");
  label.rotation.x = -Math.PI / 2;
  label.position.set(3.9, 0.115, 2.6);
  label.rotation.z = 0.08;
  g.add(label);
  return {
    group: g,
    route: [],
    slot: grid(HUB, [-1.35, 1.35, -4.0, 4.0], [1.5, -0.9]),
    labelAt: V(0, -3.9, 2.7),
    mailAt: V(0, -3.6, 1.2),
    radius: 7.5,
    tick: (t) => {
      pennant.rotation.y = Math.sin(t * 1.7) * 0.22 + 0.15;
    },
  };
}

function buildArchive(): Partial<Site> & { group: THREE.Group } {
  const g = tray(6.2, 5.6, [{ side: "right", at: 0 }]);
  const tabs = [0xf5f0e2, 0xf0532d, 0x8fb7d9, 0xe9b213, 0xf5f0e2, 0x7fc8a9];
  const r = rng(5);
  for (let i = 0; i < 3; i++) {
    const x = -1.95 + i * 1.95;
    const box = carton(1.7, 1.7, 1.15, kraft(i === 1 ? C.kraft : C.kraftDark));
    box.position.set(x, 0.95, -2.0);
    g.add(box);
    for (let k = 0; k < 6; k++) {
      const f = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.55 + r() * 0.3, 0.92), matte(tabs[Math.floor(r() * tabs.length)]));
      f.position.set(x - 0.6 + k * 0.24, 1.8 + r() * 0.12, -2.0);
      f.rotation.z = (r() - 0.5) * 0.22;
      f.castShadow = true;
      g.add(f);
    }
    const lab = sticker(0.8, 0.5, 20 + i, "#1c1b18");
    lab.position.set(x, 0.9, -1.415);
    g.add(lab);
  }
  // a loose stack of paper on the floor
  for (let k = 0; k < 4; k++) {
    const p = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.03, 0.95), matte(C.paper));
    p.position.set(-2.2, 0.12 + k * 0.035, 1.7);
    p.rotation.y = 0.3 + (r() - 0.5) * 0.5;
    p.castShadow = true;
    g.add(p);
  }
  return {
    group: g,
    route: [HQ_LEFT, ARCHIVE_DOOR],
    slot: grid(ARCHIVE, [0.3, -1.5, 1.9], [0.9, -0.5]),
    labelAt: V(ARCHIVE.x, ARCHIVE.z - 2.0, 2.9),
    mailAt: V(ARCHIVE.x, ARCHIVE.z - 2, 2),
    radius: 4.6,
  };
}

function buildCustomer(centre: THREE.Vector3, seed: number): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const pad = carton(7.4, 0.1, 4.2, kraft(C.kraftLight));
  pad.position.set(0, 0.05, 2.3);
  pad.castShadow = false;
  const hall = carton(6.0, 2.5, 3.2);
  hall.position.set(0, 1.25, -1.6);
  g.add(pad, hall);
  // saw-tooth roof
  const tooth = new THREE.Shape();
  tooth.moveTo(0, 0);
  tooth.lineTo(2, 0);
  tooth.lineTo(0, 0.95);
  tooth.closePath();
  const toothGeo = new THREE.ExtrudeGeometry(tooth, { depth: 3.2, bevelEnabled: false });
  for (let i = 0; i < 3; i++) {
    const m = new THREE.Mesh(toothGeo, kraft(C.kraftDark));
    m.position.set(-3 + i * 2, 2.5, -3.2);
    m.castShadow = true;
    g.add(m);
  }
  const stack = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.4, 2.6, 20), kraft(C.kraftDark));
  stack.position.set(2.35, 3.3, -2.5);
  stack.castShadow = true;
  const band = new THREE.Mesh(new THREE.CylinderGeometry(0.385, 0.385, 0.22, 20), matte(C.signal));
  band.position.set(2.35, 4.25, -2.5);
  g.add(stack, band);
  const door = new THREE.Mesh(new THREE.PlaneGeometry(1.5, 1.5), matte(0x3a2c1c));
  door.position.set(-1.6, 0.85, 0.005);
  const lab = sticker(1.5, 0.95, seed, "#f0532d");
  lab.position.set(1.4, 1.35, 0.006);
  g.add(door, lab);
  // smoke: a few paper puffs rising from the stack
  const puffs: THREE.Mesh[] = [];
  const puffMat = matte(0xfbf8ef, 1);
  for (let i = 0; i < 4; i++) {
    const p = new THREE.Mesh(new THREE.SphereGeometry(0.3, 14, 10), puffMat);
    g.add(p);
    puffs.push(p);
  }
  const gate = V(centre.x - 3.9, centre.z + 2.2);
  return {
    group: g,
    route: [HQ_RIGHT, gate],
    slot: grid(V(centre.x, centre.z), [0, -2.1, 2.1], [1.9, 3.4]),
    labelAt: V(centre.x, centre.z - 1.6, 4.4),
    mailAt: V(centre.x, centre.z + 0.2, 1.6),
    radius: 4.4,
    tick: (t) => {
      puffs.forEach((p, i) => {
        const k = (t * 0.22 + i / puffs.length) % 1;
        p.position.set(2.35 + Math.sin(k * 5 + i) * 0.25 + k * 0.6, 4.7 + k * 2.4, -2.5);
        p.scale.setScalar(Math.sin(k * Math.PI) * (0.6 + k * 0.9) + 0.001);
      });
    },
  };
}

function buildSupplier(id: string, centre: THREE.Vector3): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const h = hash(id);
  const r = rng(h);
  const accent = ACCENTS[h % ACCENTS.length];
  const variant = (h >>> 5) % 3;
  const w = 2.8 + r() * 0.8, ht = 1.7 + r() * 0.8, d = 2.1 + r() * 0.4;
  const pad = carton(5.0, 0.1, 3.0, kraft(C.kraftLight));
  pad.position.set(0, 0.05, 2.5);
  pad.castShadow = false;
  const box = carton(w, ht, d, kraft(r() < 0.5 ? C.kraft : C.kraftDark));
  box.position.set(0, ht / 2, -0.4);
  box.rotation.y = (r() - 0.5) * 0.12;
  g.add(pad, box);
  const tapeMat = matte(accent, 0.75);
  const band = new THREE.Mesh(new THREE.BoxGeometry(w + 0.03, 0.26, d + 0.03), tapeMat);
  band.position.set(0, ht * 0.78, -0.4);
  band.rotation.y = box.rotation.y;
  g.add(band);
  const lab = sticker(1.15, 0.72, h, accent);
  lab.position.set(w * 0.2, ht * 0.38, -0.4 + d / 2 + 0.012);
  lab.rotation.y = box.rotation.y;
  const door = new THREE.Mesh(new THREE.PlaneGeometry(0.95, Math.min(1.1, ht * 0.6)), matte(0x3a2c1c));
  door.position.set(-w * 0.26, Math.min(1.1, ht * 0.6) / 2 + 0.1, -0.4 + d / 2 + 0.012);
  g.add(lab, door);
  let top = ht;
  if (variant === 0) {
    const up = carton(w * 0.55, 1.0, d * 0.6, kraft(C.kraftLight));
    up.position.set(-w * 0.12, ht + 0.5, -0.5);
    up.rotation.y = 0.3;
    g.add(up);
    top = ht + 1;
  } else if (variant === 1) {
    const silo = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.62, ht + 1.1, 24), kraft(C.kraftDark));
    silo.position.set(w / 2 + 0.75, (ht + 1.1) / 2, -0.6);
    silo.castShadow = true;
    const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.66, 0.66, 0.14, 24), tapeMat);
    cap.position.set(w / 2 + 0.75, ht + 1.15, -0.6);
    g.add(silo, cap);
    top = ht + 1.2;
  } else {
    for (const s of [-1, 1]) {
      const f = flap(w / 2 - 0.05, 0.9);
      f.position.set(s * (w / 4), ht, -0.4 + (s > 0 ? d / 2 : -d / 2));
      f.rotation.x = s > 0 ? Math.PI - 0.7 : 0.7;
      g.add(f);
    }
    top = ht + 0.6;
  }
  const gate = V(centre.x, centre.z + 2.6);
  return {
    group: g,
    route: [HQ_BACK, JUNCTION, gate],
    slot: grid(V(centre.x, centre.z), [-1.15, 1.15, 0], [2.4, 3.8]),
    labelAt: V(centre.x, centre.z - 0.4, top + 0.35),
    mailAt: V(centre.x, centre.z - 0.4, top * 0.6),
    radius: 3.6,
  };
}

/** Tape from a to b that can unroll: scale.x of the returned group runs 0..1. */
export function tapeRoad(a: THREE.Vector3, b: THREE.Vector3, width = 1.15): THREE.Group {
  const g = new THREE.Group();
  const len = Math.hypot(b.x - a.x, b.z - a.z);
  const mat = new THREE.MeshStandardMaterial({ color: C.tape, roughness: 0.95, transparent: true, opacity: 0.92 });
  const m = strip(V(0, 0), V(len, 0), width, mat, 0.012);
  g.add(m);
  g.position.set(a.x, 0, a.z);
  g.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x);
  return g;
}

export function buildSite(id: string, kind: string, indexOfKind: number, now: number, instant: boolean): Site {
  let centre: THREE.Vector3;
  let part: Partial<Site> & { group: THREE.Group };
  let road: THREE.Group | null = null;
  if (kind === "hq") {
    centre = HUB.clone();
    part = buildHQ();
  } else if (kind === "archive") {
    centre = ARCHIVE.clone();
    part = buildArchive();
    road = tapeRoad(HQ_LEFT, ARCHIVE_DOOR);
  } else if (kind === "customer") {
    centre = customerSpot(indexOfKind);
    part = buildCustomer(centre, hash(id));
    road = tapeRoad(HQ_RIGHT, part.route![1]);
  } else {
    centre = supplierSpot(indexOfKind);
    part = buildSupplier(id, centre);
    road = tapeRoad(JUNCTION, part.route![2]);
  }
  part.group.position.copy(centre);
  return {
    id,
    kind,
    centre,
    road,
    born: instant ? -100 : now,
    leaving: -1,
    route: [],
    slot: () => centre.clone(),
    labelAt: centre.clone().setY(3),
    mailAt: centre.clone().setY(1.5),
    radius: 4,
    ...part,
  };
}

/** The fixed furniture: the trunk road to the junction and its signpost. */
export function buildJunction(): THREE.Group {
  const g = new THREE.Group();
  g.add(tapeRoad(HQ_BACK, JUNCTION));
  const post = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 2.3, 8), matte(0xd9c7a0));
  post.position.set(JUNCTION.x + 1.3, 1.15, JUNCTION.z - 0.9);
  post.castShadow = true;
  g.add(post);
  const arrow = new THREE.Shape();
  arrow.moveTo(0, 0);
  arrow.lineTo(1.0, 0);
  arrow.lineTo(1.25, 0.16);
  arrow.lineTo(1.0, 0.32);
  arrow.lineTo(0, 0.32);
  arrow.closePath();
  const geo = new THREE.ExtrudeGeometry(arrow, { depth: 0.04, bevelEnabled: false });
  [[2.0, 0.5], [1.55, 2.6], [1.1, -2.2]].forEach(([y, rot], i) => {
    const m = new THREE.Mesh(geo, matte(i === 1 ? C.signal : C.paper));
    m.position.set(JUNCTION.x + 1.3, y, JUNCTION.z - 0.9);
    m.rotation.y = rot;
    m.castShadow = true;
    g.add(m);
  });
  return g;
}

export function roadSlot(i: number): THREE.Vector3 {
  const a = -0.6 + i * 1.15;
  return V(JUNCTION.x - 0.4 + Math.sin(a) * 1.9, JUNCTION.z + 0.6 + Math.cos(a) * 1.5);
}

export function skySlot(i: number): THREE.Vector3 {
  if (i === 0) return V(0, -3.4, SKY_Y);
  const side = i % 2 ? -1 : 1;
  return V(side * Math.ceil(i / 2) * 5.2, -4.6, SKY_Y - 0.9);
}

/** The way from one place to another: out to the shared trunk, then in. */
export function routeBetween(a: THREE.Vector3[], b: THREE.Vector3[]): THREE.Vector3[] {
  let k = 0;
  while (k < a.length && k < b.length && a[k].equals(b[k])) k++;
  const up = a.slice(k).reverse();
  const pivot = k > 0 ? [a[k - 1]] : a.length && b.length ? [HUB] : [];
  return [...up, ...pivot, ...b.slice(k)];
}
