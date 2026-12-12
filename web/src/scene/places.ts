/* Where things stand in the world, and what stands there.

   A white world read left to right as a triangle: our headquarters at the front left, the
   customer in the middle at the back, its suppliers to the right. Every company is built the
   same way: a round floor in its colour with a curved wall behind it, and desks where its
   people sit. Beside us: the data room (a round library) and the bench (the judges, seated
   like a chamber). The overseer watches from behind the horizon.

   Suppliers and further customers are placed in the order they are discovered. Nothing here
   knows about a particular company. */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { C, clamp, matte, overshoot, rng } from "./kit";

/** Height of every floor; people walk on it. */
export const FLOOR = 0.4;
const V = (x: number, z: number, y = FLOOR) => new THREE.Vector3(x, y, z);

export const tint = (hex: THREE.ColorRepresentation, k: number) => new THREE.Color(hex).lerp(new THREE.Color(0xffffff), k);
export const shade = (hex: THREE.ColorRepresentation, k: number) => new THREE.Color(hex).lerp(new THREE.Color(0x111111), k);

/* ---------- the layout ---------- */

const HQ = V(-21, 17);
const ARCHIVE = V(-31, -5);
/** The bench floats above the horizon at the right, like the overseer but smaller. */
const BENCH = V(42, -48);
export const BENCH_SKY = { scale: 1.6, y: 10 };
/** The lane behind the front row of desks: everyone leaving or reaching a desk passes through it. */
const HQ_LANE_Z = 0.1;
export const HUB = V(HQ.x, HQ.z + HQ_LANE_Z);
const HQ_EAST = V(HQ.x + 9.4, HQ.z + HQ_LANE_Z + 0.4);
const HQ_WEST = V(HQ.x - 9.4, HQ.z + HQ_LANE_Z + 0.4);
/** The mail desk's clerk stands at the front of the office, toward the customer. */
export const POST_DOOR = V(HQ.x + 4.4, HQ.z + 4.6);

/** The overseer: one of our bots, enormous, behind the horizon. */
export const VERA = { at: new THREE.Vector3(1, -19 * 0.8, -52), size: 19, tilt: -0.32 };
/** The world ends in mist a little behind the customer. */
export const WORLD_END_Z = -24;

const SUPPLIER_SPOTS = [[15, 1], [26, 3], [13, 12], [24, 14], [18, 24], [30, 24], [7, 22], [36, 13]];
const SUPPLIER_COLORS = ["#e4572e", "#3a86ff", "#f2b705", "#1f9d6b", "#ff6fa8", "#16a3b8", "#9b5de5", "#f77f00"];
const CUSTOMER_COLORS = ["#ef6f5c", "#00a6a6", "#c05299"];
const CUSTOMER_R = 12, SUPPLIER_R = 4.6;

export function supplierSpot(n: number): THREE.Vector3 {
  if (n < SUPPLIER_SPOTS.length) return V(SUPPLIER_SPOTS[n][0], SUPPLIER_SPOTS[n][1]);
  const k = n - SUPPLIER_SPOTS.length;
  return V(12 + (k % 3) * 11.5, 35 + Math.floor(k / 3) * 11.5);
}

export function customerSpot(n: number): THREE.Vector3 {
  return V(1 + n * 28, -11);
}

/** Where agents step onto and off the customer's floor, left and right. */
const customerGates = (n: number) => {
  const c = customerSpot(n);
  return { in: V(c.x - CUSTOMER_R - 0.2, c.z + 8.4), out: V(c.x + CUSTOMER_R + 0.2, c.z + 8.4) };
};
/** Between the office and the customer: where agents wait who are on their way somewhere. */
export const JUNCTION = HQ_EAST.clone().lerp(customerGates(0).in, 0.5);
export const ROAD_ROUTE = [HQ_EAST, JUNCTION];

export interface Site {
  id: string;
  kind: string;
  color: string;
  group: THREE.Group;
  road: THREE.Group | null;
  centre: THREE.Vector3;
  /** Points from the office out to this place's gate. */
  route: THREE.Vector3[];
  slot(i: number): THREE.Vector3;
  /** Radius of its floor: the open cases stand in a ring just outside it. */
  floor: number;
  /** A point to pass on the way to or from a spot, so nobody walks through the furniture. */
  lane?: (p: THREE.Vector3) => THREE.Vector3;
  labelAt: THREE.Vector3;
  mailAt: THREE.Vector3;
  radius: number; // how far it reaches, for framing the camera
  born: number; // scene time it was built; negative = already standing
  leaving: number; // scene time it started packing up, or -1
  tick?: (t: number) => void;
  /** The office: one desk per agent who works there; an empty desk for one who left. */
  setDesks?: (desks: { color: string; vacant: boolean }[], now: number, instant: boolean) => void;
  /** A company's own people: desks for them, returned as the seats they sit on (world positions). */
  setPeople?: (n: number) => THREE.Vector3[];
  /** The data room: what the company has been given, read and learned. */
  setKnowledge?: (k: Knowledge, now: number, instant: boolean) => void;
  /** A supplier: how much of its paperwork we have read. */
  setStack?: (files: number, opened: number, unseen: number) => void;
  /** A customer: something threatens its supply. */
  setAlarm?: (on: boolean) => void;
}

/* ---------- building blocks ---------- */

function add<T extends THREE.Object3D>(g: THREE.Object3D, m: T, x: number, y: number, z: number): T {
  m.position.set(x, y, z);
  m.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh) mesh.castShadow = mesh.receiveShadow = true;
  });
  g.add(m);
  return m;
}

/** Every company is built like our headquarters: a round floor, a curved wall behind. Returns the wall's top. */
function campus(g: THREE.Group, r: number, color: string, wallH: number): { top: number; rim: THREE.Mesh } {
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(r, r * 1.03, FLOOR, 96), matte(tint(color, 0.9))), 0, FLOOR / 2, 0);
  const wall = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.94, r * 0.94, wallH, 96, 1, true, Math.PI / 2, Math.PI), new THREE.MeshStandardMaterial({ color: 0xfbfaf7, roughness: 0.85, side: THREE.DoubleSide }));
  add(g, wall, 0, FLOOR + wallH / 2, 0);
  const rim = add(g, new THREE.Mesh(new THREE.TorusGeometry(r * 0.94, 0.12, 8, 96, Math.PI), new THREE.MeshStandardMaterial({ color, roughness: 0.85 })), 0, FLOOR + wallH, 0);
  rim.rotation.x = -Math.PI / 2; // the half ring on top of the wall, at the back like the wall
  return { top: FLOOR + wallH, rim };
}

/** A desk with a screen and a sheet of paper, a chair behind it. Returns where a sitter sits (local). */
function workstation(g: THREE.Group, x: number, z: number, chair: THREE.ColorRepresentation, vacant = false): THREE.Vector3 {
  const white = matte(0xffffff, 0.7), chairM = matte(chair, 0.7), dark = matte(0x2a2a2e, 0.5);
  const seat = new THREE.Group();
  add(seat, new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.2, 0.35, 16), dark), 0, 0.17, 0);
  add(seat, new THREE.Mesh(new RoundedBoxGeometry(1.35, 0.18, 1.2, 2, 0.08), chairM), 0, 0.42, 0);
  add(seat, new THREE.Mesh(new RoundedBoxGeometry(1.35, 1.1, 0.18, 2, 0.08), chairM), 0, 0.95, -0.62);
  add(g, seat, x, FLOOR, z);
  if (vacant) {
    // pushed back and turned away: nobody sits here now
    seat.position.z -= 0.6;
    seat.rotation.y = 0.5;
  }
  const dz = z + 1.25;
  add(g, new THREE.Mesh(new RoundedBoxGeometry(2, 0.12, 0.95, 2, 0.04), white), x, FLOOR + 0.95, dz);
  for (const sx of [-0.88, 0.88]) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.9, 0.8), white), x + sx, FLOOR + 0.45, dz);
  // a screen turned to the sitter, out of the way of its face, and a sheet of paper
  const screen = add(g, new THREE.Mesh(new RoundedBoxGeometry(0.6, 0.4, 0.05, 2, 0.03), matte(vacant ? 0x9a9a9a : shade(chair, 0.45), 0.4)), x + 0.62, FLOOR + 1.25, dz + 0.1);
  screen.rotation.set(-0.15, -0.5, 0);
  if (!vacant) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.02, 0.56), matte(0xfbfaf6, 0.9)), x - 0.45, FLOOR + 1.02, dz - 0.05).rotation.y = 0.25;
  return new THREE.Vector3(x, FLOOR + 0.5, z);
}

/** Seats for n people: rows facing the viewer, the back rows shifted so every face shows. */
function seatsFor(n: number, perRow: number, dx: number, rowZ: number[]): THREE.Vector3[] {
  const out: THREE.Vector3[] = [];
  for (let i = 0; i < n; i++) {
    const row = Math.floor(i / perRow), k = i % perRow;
    const inRow = Math.min(perRow, n - row * perRow);
    const shift = row % 2 && inRow === perRow ? dx / 4 : 0;
    const z = rowZ[row] ?? rowZ[rowZ.length - 1] + 3.5 * (row - rowZ.length + 1);
    out.push(new THREE.Vector3((k - (inRow - 1) / 2) * dx + shift, 0, z));
  }
  return out;
}

/** Desks for a company's people, rebuilt when the head count changes. */
function staff(g: THREE.Group, centre: THREE.Vector3, color: string, at: { x: number; perRow: number; dx: number; rowZ: number[] }) {
  const desks = new THREE.Group();
  g.add(desks);
  let count = -1;
  let seats: THREE.Vector3[] = [];
  return (n: number) => {
    if (n !== count) {
      count = n;
      desks.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
      desks.clear();
      seats = seatsFor(n, at.perRow, at.dx, at.rowZ).map((p) => workstation(desks, p.x + at.x, p.z, shade(color, 0.1)).add(centre));
    }
    return seats.map((s) => s.clone());
  };
}

/** A bookcase of documents in tones of one colour. `fill` 0..1 is how full its shelves are. */
function bookcase(len: number, shelves: number, color: string, seed: number) {
  const g = new THREE.Group();
  const frame = matte(0xffffff, 0.9);
  const H = 0.95, D = 0.9;
  const box = (w: number, h: number, d: number, m: THREE.Material, px: number, py: number, pz: number) => add(g, new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m), px, py, pz);
  for (const sx of [-len / 2, len / 2]) box(0.14, shelves * H + 0.14, D, frame, sx, (shelves * H) / 2 + 0.07, 0);
  for (let k = 0; k <= shelves; k++) box(len, 0.1, D, frame, 0, k * H + 0.05, 0);
  box(len, shelves * H, 0.06, frame, 0, (shelves * H) / 2, -D / 2 + 0.03);
  const r = rng(seed);
  const tones = [new THREE.Color(color), tint(color, 0.35), tint(color, 0.6), shade(color, 0.25), new THREE.Color(0xf5f3ec)].map((c) => matte(c, 0.8));
  const books: THREE.Mesh[] = [];
  for (let k = 0; k < shelves; k++) {
    let at = -len / 2 + 0.12;
    while (at < len / 2 - 0.3) {
      const w = 0.12 + r() * 0.2;
      const h = H * (0.55 + r() * 0.32);
      const b = add(g, new THREE.Mesh(new THREE.BoxGeometry(w, h, D * 0.72), tones[Math.floor(r() * tones.length)]), at + w / 2, k * H + 0.1 + h / 2, 0.02);
      if (r() < 0.08) b.rotation.z = -0.2;
      books.push(b);
      at += w + 0.015;
    }
  }
  return {
    g,
    top: shelves * H + 0.2,
    fill: (k: number) => books.forEach((b, i) => (b.visible = i < Math.round(clamp(k, 0, 1) * books.length))),
  };
}

const SHEET_GEO = new THREE.BoxGeometry(0.85, 0.03, 1.15);

/** A pile of loose paper: what nobody has read yet. */
function pile(g: THREE.Group, n: number, seed: number, accent: string) {
  g.clear();
  const r = rng(seed);
  for (let i = 0; i < n; i++) {
    const p = add(g, new THREE.Mesh(SHEET_GEO, matte(i % 4 === 3 ? tint(accent, 0.7) : 0xfbfaf6, 0.9)), (r() - 0.5) * 0.3, 0.02 + i * 0.032, (r() - 0.5) * 0.3);
    p.rotation.y = (r() - 0.5) * 1.0;
  }
}

/** A closed box with signal tape: new files nobody has opened. */
function parcel(color: number = C.signal): THREE.Group {
  const g = new THREE.Group();
  add(g, new THREE.Mesh(new RoundedBoxGeometry(0.8, 0.6, 0.65, 2, 0.05), matte(0xf3efe6)), 0, 0.3, 0);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(0.82, 0.08, 0.2), matte(color, 0.6)), 0, 0.6, 0);
  return g;
}

/* ---------- headquarters ---------- */

/** Office radius for a head count. */
const hqRadius = (desks: number) => (desks <= 5 ? 7 : desks <= 10 ? 8.6 : 10);
const hqRows = (desks: number) => (desks <= 5 ? [1.4] : [1.4, -2.2, -5.4]);

function buildHQ(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const color = "#7b61ff";
  let shell = new THREE.Group();
  g.add(shell);
  let radius = -1;
  let seats: THREE.Vector3[] = [];
  let desks: { g: THREE.Group; born: number; key: string }[] = [];
  let shellBorn = -100;

  const setDesks = (list: { color: string; vacant: boolean }[], now: number, instant: boolean) => {
    const r = hqRadius(list.length);
    if (r !== radius) {
      radius = r;
      g.remove(shell);
      shell.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
      shell = new THREE.Group();
      campus(shell, r, color, 2.6);
      g.add(shell);
      shellBorn = instant ? -100 : now;
      for (const d of desks) g.remove(d.g);
      desks = [];
    }
    seats = seatsFor(list.length, 5, 2.5, hqRows(list.length));
    list.forEach((d, i) => {
      const key = `${d.color}:${d.vacant}:${seats[i].x}:${seats[i].z}`;
      const cur = desks[i];
      if (cur && cur.key === key) return;
      if (cur) g.remove(cur.g);
      const dg = new THREE.Group();
      workstation(dg, 0, 0, d.vacant ? 0xc9c7c0 : d.color, d.vacant);
      dg.position.set(seats[i].x, 0, seats[i].z);
      g.add(dg);
      desks[i] = { g: dg, born: instant ? -100 : now, key };
    });
    for (const d of desks.slice(list.length)) g.remove(d.g);
    desks = desks.slice(0, list.length);
  };
  setDesks([], 0, true);

  return {
    group: g,
    color,
    route: [],
    // 0..99: the desks, in hiring order; from 100: standing room in front of them
    slot: (i) => {
      if (i < 100 && seats[i]) return V(HQ.x + seats[i].x, HQ.z + seats[i].z, FLOOR + 0.5);
      const k = i < 100 ? i : i - 100;
      const row = Math.floor(k / 4);
      return V(HQ.x - 3.6 + (k % 4) * 2.2 + (row % 2) * 1.1, HQ.z + 4.4 + row * 1.6);
    },
    lane: (p) => V(p.x, HQ.z + HQ_LANE_Z),
    labelAt: V(HQ.x, HQ.z, FLOOR + 2.6 + 0.8),
    floor: 7,
    mailAt: V(HQ.x, HQ.z - 2, 2.2),
    radius: 8,
    setDesks,
    tick: (t) => {
      for (const d of desks) d.g.scale.setScalar(Math.max(0.001, overshoot(clamp((t - d.born) / 0.55, 0, 1))));
      const k = clamp((t - shellBorn) / 0.5, 0, 1);
      shell.scale.set(k < 1 ? 0.96 + 0.04 * overshoot(k) : 1, 1, k < 1 ? 0.96 + 0.04 * overshoot(k) : 1);
    },
  };
}

/* ---------- the data room: a round library ---------- */

export interface Knowledge {
  files: number; // files the customer has given us
  read: number; // distinct files an agent has opened (read or loaded as a table)
  unseen?: number; // new or changed files nobody has opened yet
  drops: number; // deliveries of new data
  notes: number; // what the company has learned: memories and knowledge-base entries
}

/** The shelves fill with what has been read; unread paper waits on the reading table; new deliveries
    stand as taped boxes by the door. */
function buildArchive(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const c = "#2f6fde";
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(ARCHIVE_R, ARCHIVE_R * 1.02, FLOOR, 96), matte(tint(c, 0.9), 0.95)), 0, FLOOR / 2, 0);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(2.4, 2.4, 0.04, 64), matte(tint("#f2b705", 0.35))), 0, FLOOR + 0.03, 1.2); // a rug
  const R0 = 5.6, LEVELS = 4, LH = 1.05;
  const white = matte(0xffffff, 0.8);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(R0, R0, LEVELS * LH + 0.2, 96, 1, true, Math.PI / 2, Math.PI), new THREE.MeshStandardMaterial({ color: 0xfbfaf7, roughness: 0.85, side: THREE.DoubleSide })), 0, FLOOR + (LEVELS * LH + 0.2) / 2, 0);
  for (let l = 0; l <= LEVELS; l++) {
    const sh = new THREE.Shape();
    sh.absarc(0, 0, R0, Math.PI, Math.PI * 2, false);
    sh.absarc(0, 0, R0 - 0.75, Math.PI * 2, Math.PI, true);
    const geo = new THREE.ExtrudeGeometry(sh, { depth: 0.1, bevelEnabled: false, curveSegments: 64 });
    geo.rotateX(Math.PI / 2);
    add(g, new THREE.Mesh(geo, white), 0, FLOOR + l * LH + 0.1, 0);
  }
  for (let k = 0; k <= 6; k++) {
    const a = Math.PI * (1 + k / 6);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.12, LEVELS * LH, 0.75), white), Math.cos(a) * (R0 - 0.38), FLOOR + (LEVELS * LH) / 2, Math.sin(a) * (R0 - 0.38)).rotation.y = -a - Math.PI / 2;
  }
  // every place a book can stand, in reading order: bottom shelf first, left to right
  const SPINES = ["#1e3a8a", "#2f6fde", "#93c5fd", "#f2b705", "#b45309", "#7f1d1d", "#0f766e", "#f5f0e6", "#e4572e", "#334155"].map((s) => matte(s, 0.75));
  const r = rng(7);
  const books: THREE.Mesh[] = [];
  for (let l = 0; l < LEVELS; l++) {
    let th = Math.PI * 1.04;
    while (th < Math.PI * 1.96) {
      const w = 0.16 + r() * 0.18, h = LH * (0.6 + r() * 0.3);
      const rad = R0 - 0.38, step = w / rad, a = th + step / 2;
      const b = add(g, new THREE.Mesh(new THREE.BoxGeometry(w * 0.92, h, 0.55), SPINES[Math.floor(r() * SPINES.length)]), Math.cos(a) * rad, FLOOR + 0.1 + l * LH + h / 2, Math.sin(a) * rad);
      b.rotation.y = -a - Math.PI / 2;
      if (r() < 0.06) b.rotation.z = 0.25;
      b.visible = false;
      books.push(b);
      th += step + 0.004;
    }
  }
  { // a ladder leaning on the books
    const a = Math.PI * 1.3;
    const ladder = new THREE.Group();
    const wood = matte("#b45309", 0.7);
    for (const sx of [-0.35, 0.35]) add(ladder, new THREE.Mesh(new THREE.BoxGeometry(0.08, 4.2, 0.08), wood), sx, 2.1, 0);
    for (let k = 0; k < 9; k++) add(ladder, new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.06, 0.06), wood), 0, 0.35 + k * 0.45, 0);
    add(g, ladder, Math.cos(a) * (R0 - 1.2), FLOOR, Math.sin(a) * (R0 - 1.2)).rotation.set(-0.22, -a - Math.PI / 2, 0, "YXZ");
  }
  // the reading table: a pedestal, the paper waiting to be read, a lamp
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.35, 0.9, 24), white), 0, FLOOR + 0.45, 1.2);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.15, 0.1, 48), white), 0, FLOOR + 0.95, 1.2);
  const unread = new THREE.Group();
  add(g, unread, -0.2, FLOOR + 1.0, 1.35);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.7, 8), matte(0x2a2a2e)), 0.7, FLOOR + 1.35, 0.9);
  add(g, new THREE.Mesh(new THREE.ConeGeometry(0.32, 0.32, 24, 1, true), new THREE.MeshStandardMaterial({ color: 0xf2b705, emissive: 0xf2b705, emissiveIntensity: 0.35, roughness: 0.6, side: THREE.DoubleSide })), 0.7, FLOOR + 1.75, 0.9);
  const ARMCHAIRS = [V(-2.3, 1.6, FLOOR + 0.55), V(2.3, 1.6, FLOOR + 0.55)];
  for (const [i, p] of ARMCHAIRS.entries()) { // two armchairs turned to the table
    const sx = i ? 1 : -1;
    const ch = new THREE.Group();
    const m = matte(tint("#f2b705", 0.1), 0.7);
    add(ch, new THREE.Mesh(new RoundedBoxGeometry(1.2, 0.45, 1.1, 3, 0.18), m), 0, 0.25, 0);
    add(ch, new THREE.Mesh(new RoundedBoxGeometry(1.2, 1, 0.3, 3, 0.14), m), 0, 0.7, -0.45);
    for (const ax of [-0.55, 0.55]) add(ch, new THREE.Mesh(new RoundedBoxGeometry(0.22, 0.55, 1.1, 2, 0.1), m), ax, 0.55, 0);
    add(g, ch, p.x, FLOOR, p.z).rotation.y = -sx * 1.2;
  }
  const boxes = new THREE.Group();
  g.add(boxes);
  let parcels: { m: THREE.Object3D; born: number }[] = [];
  let last = "";
  let lastDrops = -1;

  const setKnowledge = (k: Knowledge, now: number, instant: boolean) => {
    const key = `${k.files}:${k.read}:${k.drops}:${k.notes}:${k.unseen ?? 0}`;
    if (key === last) return;
    last = key;
    // the shelves: the share of the files that has been read (all of them when there is no count yet)
    const share = k.files ? clamp(k.read / k.files, 0, 1) : k.read ? 1 : 0;
    const shown = Math.round(share * books.length);
    books.forEach((b, i) => (b.visible = i < shown));
    // the table: paper nobody has read yet
    const unreadShare = k.files ? clamp((k.files - k.read) / k.files, 0, 1) : 0;
    pile(unread, k.files > k.read ? Math.round(2 + unreadShare * 12) : 0, 11, c);
    // by the door: one taped box per few new or changed files
    const fresh = k.unseen != null ? Math.min(4, Math.ceil(k.unseen / 5)) : Math.min(4, k.drops);
    const newBox = !instant && lastDrops >= 0 && k.drops > lastDrops;
    boxes.clear();
    parcels = [];
    for (let i = 0; i < fresh; i++) {
      const b = add(boxes, parcel(), 3.2 + (i % 2) * 0.9, FLOOR + Math.floor(i / 2) * 0.62, -1.6 + (i % 2) * 0.5);
      b.rotation.y = 0.3 - i * 0.15;
      parcels.push({ m: b, born: newBox && i === fresh - 1 ? now : -100 });
    }
    lastDrops = k.drops;
  };
  const door = V(ARCHIVE.x + 4.4, ARCHIVE.z + 6.4);
  return {
    group: g,
    color: c,
    setKnowledge,
    tick: (t: number) => {
      for (const p of parcels) p.m.scale.setScalar(Math.max(0.001, overshoot(clamp((t - p.born) / 0.5, 0, 1))));
    },
    route: [HQ_WEST, door],
    // the two armchairs first, then standing room in front of the table
    slot: (i) => {
      if (i < 2) return V(ARCHIVE.x + ARMCHAIRS[i].x, ARCHIVE.z + ARMCHAIRS[i].z, ARMCHAIRS[i].y);
      const [x, z] = ARCHIVE_STANDING[(i - 2) % ARCHIVE_STANDING.length];
      const ring = Math.floor((i - 2) / ARCHIVE_STANDING.length);
      return V(ARCHIVE.x + x, ARCHIVE.z + z + ring * 1.2);
    },
    labelAt: V(ARCHIVE.x, ARCHIVE.z, FLOOR + LEVELS * LH + 0.9),
    mailAt: V(ARCHIVE.x, ARCHIVE.z, 2.4),
    radius: ARCHIVE_R,
    floor: ARCHIVE_R,
  };
}

/* ---------- the bench: judges seated high like a chamber, the code checks on the side benches ---------- */

/** Standing room in the data room, round the reading table, spaced so nobody overlaps. */
const ARCHIVE_R = 7.6;
const ARCHIVE_STANDING = [[-1.7, 4.9], [1.9, 4.4], [-4.8, 2.9], [4.8, 3.2], [0, 6.5], [-3.6, 6.0], [3.7, 6.1], [-6.3, 1.4], [6.3, 1.6]];

const BENCH_R = 5.8, BENCH_Z = 1;
/** No door and no road: nobody who is judged walks in (D-033). */
function buildBench(): Partial<Site> & { group: THREE.Group } {
  const outer = new THREE.Group();
  const g = new THREE.Group();
  g.scale.setScalar(BENCH_SKY.scale);
  g.position.y = BENCH_SKY.y;
  outer.add(g);
  const c = "#8a2846";
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(7.5, 7.5 * 1.02, FLOOR, 96), matte(tint(c, 0.9), 0.95)), 0, FLOOR / 2, 0);
  const arc = (rIn: number, rOut: number, h: number, y: number, mat: THREE.Material) => {
    const a0 = Math.PI * 1.22, a1 = Math.PI * 1.78;
    const sh = new THREE.Shape();
    sh.absarc(0, 0, rOut, a0, a1, false);
    sh.absarc(0, 0, rIn, a1, a0, true);
    const geo = new THREE.ExtrudeGeometry(sh, { depth: h, bevelEnabled: false, curveSegments: 48 });
    geo.rotateX(Math.PI / 2);
    add(g, new THREE.Mesh(geo, mat), 0, y + h, BENCH_Z);
  };
  arc(BENCH_R - 0.7, BENCH_R + 1.2, 1.1, FLOOR, matte(0xffffff));
  arc(BENCH_R - 0.7, BENCH_R + 0.5, 0.5, FLOOR + 1.1, matte(tint(c, 0.3)));
  arc(BENCH_R - 0.95, BENCH_R - 0.7, 0.5, FLOOR + 1.6, matte(c)); // a low front rail, so the judges show above it
  for (const side of [-1, 1]) for (let r = 0; r < 2; r++)
    add(g, new THREE.Mesh(new THREE.BoxGeometry(1, 0.45 + r * 0.35, 5), matte(r ? shade(c, 0.1) : c, 0.9)), side * (3.9 + r * 1.1), FLOOR + 0.22 + r * 0.17, 2.2);
  // the clerks' table in front, and a gavel
  add(g, new THREE.Mesh(new THREE.BoxGeometry(4.6, 0.8, 1.2), matte(0xffffff)), 0, FLOOR + 0.4, 1.4);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.24, 0.1, 18), matte(0x7a4b2a)), 1.6, FLOOR + 0.85, 1.4);
  // drawn after the mist, like the overseer, so the haze at the horizon never veils it
  g.traverse((o) => {
    const m = o as THREE.Mesh;
    if (!m.isMesh) return;
    (m.material as THREE.Material).transparent = true;
    m.renderOrder = 10;
  });
  const S = BENCH_SKY.scale;
  const at = (x: number, z: number, y: number) => new THREE.Vector3(BENCH.x + x * S, BENCH_SKY.y + y * S, BENCH.z + z * S);
  return {
    group: outer,
    color: c,
    route: [],
    // 0..99: the judges on the arc, from the middle outwards; from 100: the code checks on the side benches
    slot: (i) => {
      if (i < 100) {
        const k = Math.min(i, 6);
        const a = Math.PI / 2 + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * 0.13 * Math.PI;
        return at(BENCH_R * Math.cos(a), BENCH_Z - BENCH_R * Math.sin(a), FLOOR + 1.65);
      }
      const k = i - 100;
      const side = k % 2 ? 1 : -1, row = Math.floor(k / 2) % 2, along = Math.floor(k / 4);
      return at(side * (3.9 + row * 1.1), 1.0 + (along % 3) * 1.5, FLOOR + 0.45 + row * 0.35);
    },
    labelAt: at(0, 0, FLOOR + 3.9),
    mailAt: at(0, 0, 2.4),
    radius: 7.5 * S,
    floor: 0,
  };
}

/* ---------- a customer ---------- */

function buildCustomer(n: number): Partial<Site> & { group: THREE.Group } {
  const centre = customerSpot(n);
  const color = CUSTOMER_COLORS[n % CUSTOMER_COLORS.length];
  const g = new THREE.Group();
  const { top, rim } = campus(g, CUSTOMER_R, color, 3.4);
  const shelf = bookcase(2.4, 2, color, 21 + n); // what we hold on this customer
  add(g, shelf.g, -CUSTOMER_R + 1.6, FLOOR, 1.4).rotation.y = Math.PI / 2;
  const setPeople = staff(g, centre, color, { x: 0, perRow: 7, dx: 3.0, rowZ: [-5.6, -0.8, 4.0] });
  // the alarm: a light on the wall that pulses when its supply is at risk
  const beaconMat = new THREE.MeshStandardMaterial({ color: C.signal, emissive: C.signal, emissiveIntensity: 0, roughness: 0.4 });
  const beacon = add(g, new THREE.Mesh(new THREE.SphereGeometry(0.45, 20, 14), beaconMat), 0, top + 0.5, -CUSTOMER_R * 0.94);
  beacon.visible = false;
  const rimMat = rim.material as THREE.MeshStandardMaterial;
  let alarm = false;
  const gates = customerGates(n);
  const front = (i: number) => V(centre.x - 1 + (i % 2 ? 1 : -1) * Math.ceil(i / 2) * 2.4, centre.z + 9.6 + Math.floor(i / 7) * 1.3);
  return {
    group: g,
    color,
    route: [HQ_EAST, gates.in],
    slot: front,
    labelAt: V(centre.x, centre.z, top + 0.8),
    mailAt: V(centre.x, centre.z + 2, 2.2),
    radius: CUSTOMER_R,
    floor: CUSTOMER_R,
    setPeople,
    setAlarm: (on) => {
      alarm = on;
      beacon.visible = on;
      if (!on) rimMat.emissiveIntensity = 0;
    },
    tick: (t) => {
      if (!alarm) return;
      const k = 0.5 + 0.5 * Math.sin(t * 6);
      beaconMat.emissiveIntensity = 0.4 + k * 1.4;
      beacon.scale.setScalar(0.9 + k * 0.35);
      rimMat.emissive.set(C.signal);
      rimMat.emissiveIntensity = k * 0.6;
    },
  };
}

/* ---------- a supplier ---------- */

function buildSupplier(n: number): Partial<Site> & { group: THREE.Group } {
  const centre = supplierSpot(n);
  const color = SUPPLIER_COLORS[n % SUPPLIER_COLORS.length];
  const g = new THREE.Group();
  const { top } = campus(g, SUPPLIER_R, color, 2.2);
  // its paperwork: the shelf fills with what we have read, loose sheets on top for the rest, a taped box for new files
  const shelf = bookcase(1.5, 2, color, 30 + n);
  add(g, shelf.g, -3.2, FLOOR, 0.6).rotation.y = Math.PI / 2;
  shelf.fill(0);
  const loose = new THREE.Group();
  add(g, loose, -3.2, FLOOR + shelf.top, 0.6);
  const fresh = parcel();
  add(g, fresh, -2.4, FLOOR, 2.4);
  fresh.visible = false;
  let stackKey = "";
  const setStack = (files: number, opened: number, unseen: number) => {
    const key = `${files}:${opened}:${unseen}`;
    if (key === stackKey) return;
    stackKey = key;
    shelf.fill(files ? opened / files : 0);
    pile(loose, Math.min(10, Math.ceil(Math.max(0, files - opened) / 5)), n + 3, color);
    fresh.visible = unseen > 0;
  };
  const setPeople = staff(g, centre, color, { x: 0.6, perRow: 2, dx: 2.4, rowZ: [-0.6, 2.2] });
  const custOut = customerGates(0).out;
  const gate = V(centre.x - SUPPLIER_R + 0.6, centre.z + 3.6);
  return {
    group: g,
    color,
    setStack,
    setPeople,
    route: [HQ_EAST, customerGates(0).in, custOut, gate],
    slot: (i) => V(centre.x - 1.4 + (i % 3) * 1.7, centre.z + 3.3 + Math.floor(i / 3) * 1.2 - (i % 3 === 1 ? 0.3 : 0)),
    labelAt: V(centre.x, centre.z, top + 0.8),
    mailAt: V(centre.x, centre.z, 2),
    radius: SUPPLIER_R + 1,
    floor: SUPPLIER_R,
  };
}

/* ---------- roads ---------- */

const roadMat = new THREE.MeshStandardMaterial({ color: 0xcdc8bb, roughness: 1 });

/** A path from a to b that can unroll: scale.x of the returned group runs 0..1. */
export function tapeRoad(a: THREE.Vector3, b: THREE.Vector3, width = 1.1): THREE.Group {
  const g = new THREE.Group();
  const len = Math.hypot(b.x - a.x, b.z - a.z);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(len, width).translate(len / 2, 0, 0), roadMat);
  m.rotation.x = -Math.PI / 2;
  m.receiveShadow = true;
  g.add(m);
  g.position.set(a.x, 0.02, a.z);
  g.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x);
  return g;
}

export function buildSite(id: string, kind: string, indexOfKind: number, now: number, instant: boolean): Site {
  let centre: THREE.Vector3;
  let part: Partial<Site> & { group: THREE.Group };
  let road: THREE.Group | null = null;
  if (kind === "hq") {
    centre = HQ.clone();
    part = buildHQ();
  } else if (kind === "archive") {
    centre = ARCHIVE.clone();
    part = buildArchive();
    road = tapeRoad(HQ_WEST, part.route![1]);
  } else if (kind === "jury") {
    centre = BENCH.clone();
    part = buildBench();
  } else if (kind === "customer") {
    centre = customerSpot(indexOfKind);
    part = buildCustomer(indexOfKind);
    road = tapeRoad(HQ_EAST, part.route![1]);
  } else {
    centre = supplierSpot(indexOfKind);
    part = buildSupplier(indexOfKind);
    road = tapeRoad(part.route![2], part.route![3]);
  }
  part.group.position.set(centre.x, 0, centre.z);
  return {
    id,
    kind,
    color: "#9aa3ad",
    centre: centre.setY(0),
    road,
    born: instant ? -100 : now,
    leaving: -1,
    route: [],
    slot: () => centre.clone(),
    labelAt: centre.clone().setY(3),
    mailAt: centre.clone().setY(1.5),
    radius: 4,
    floor: 4,
    ...part,
  };
}

/** The fixed furniture: a dashed line from the office to the suppliers (we also write to them directly). */
export function buildJunction(): THREE.Group {
  const g = new THREE.Group();
  const a = V(HQ.x + 7.2, HQ.z + 1, 0.06), b = V(8.6, 12, 0.06);
  const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), new THREE.LineDashedMaterial({ color: 0xb9b6ad, dashSize: 0.9, gapSize: 0.8 }));
  line.computeLineDistances();
  g.add(line);
  return g;
}

export function roadSlot(i: number): THREE.Vector3 {
  const a = -0.6 + i * 1.15;
  return V(JUNCTION.x + Math.sin(a) * 1.9, JUNCTION.z + Math.cos(a) * 1.5);
}

/** The overseer stands behind the horizon; anyone else up there floats beside her. */
export function skySlot(i: number): THREE.Vector3 {
  if (i === 0) return VERA.at.clone();
  const side = i % 2 ? -1 : 1;
  return new THREE.Vector3(VERA.at.x + side * Math.ceil(i / 2) * 16, 7, -30);
}

/** The way from one place to another: out to the shared trunk, then in. */
export function routeBetween(a: THREE.Vector3[], b: THREE.Vector3[]): THREE.Vector3[] {
  let k = 0;
  while (k < a.length && k < b.length && a[k].equals(b[k])) k++;
  const up = a.slice(k).reverse();
  const pivot = k > 0 ? [a[k - 1]] : a.length && b.length ? [HUB] : [];
  return [...up, ...pivot, ...b.slice(k)];
}
