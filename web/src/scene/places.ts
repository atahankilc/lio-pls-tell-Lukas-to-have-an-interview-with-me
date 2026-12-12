/* Where things stand on the mat, and the cartons that stand there.

   The office is an open tray in the middle, the data room a smaller tray beside it, the
   customer's plant to the right. Suppliers are built along the far edge in the order they
   are discovered, each at the end of its own strip of tape from the junction. */
import * as THREE from "three";
import { C, addEdges, carton, clamp, hash, kraft, labelTexture, matte, overshoot, rng, strip } from "./kit";

const V = (x: number, z: number, y = 0) => new THREE.Vector3(x, y, z);

export const HUB = V(0, 0);
export const JUNCTION = V(0, -8.2);
export const SKY_Y = 7.2;
export const HQ_BACK = V(0, -3.7);
const HQ_LEFT = V(-5.7, 0.2);
const HQ_RIGHT = V(5.7, 0.2);
const ARCHIVE = V(-10.9, 0.2);
const ARCHIVE_DOOR = V(-7.9, 0.2);
const JURY = V(-8.6, 9.0);
/** Where the mail desk's clerk stands: just outside the office's right door, where mail leaves. */
export const POST_DOOR = V(7.2, 2.3);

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
  /** The office: one desk per agent who works there; an empty desk for one who left. */
  setDesks?: (desks: { color: string; vacant: boolean }[], now: number, instant: boolean) => void;
  /** The data room: what the company has been given, read and learned. */
  setKnowledge?: (k: Knowledge, now: number, instant: boolean) => void;
  /** A supplier: how much of its paperwork we have read. */
  setStack?: (files: number, opened: number, unseen: number) => void;
  /** A customer's plant: something threatens its supply. */
  setAlarm?: (on: boolean) => void;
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

/** Office width for a head count: a plot for the founder, growing to the full tray. */
function hqWidth(desks: number): number {
  if (desks === 0) return 5.2;
  if (desks <= 2) return 7.4;
  if (desks <= 4) return 9.6;
  return 11.6;
}

/** Where desk i stands in an office of width w: along the back wall first, then along the sides. */
function deskSpot(i: number, w: number): { x: number; z: number; rot: number } {
  const back: number[] = [];
  for (let x = 1.7; x + 0.62 < w / 2 - 0.15; x += 1.8) back.push(-x, x);
  if (i < back.length) return { x: back[i], z: -3.2, rot: 0 };
  const k = i - back.length;
  const side = k % 2 ? 1 : -1;
  const zs = [-1.7, 2.3, 3.3];
  return { x: side * (w / 2 - 0.55), z: zs[Math.floor(k / 2) % zs.length], rot: (side * Math.PI) / 2 };
}

function buildDesk(color: string, vacant: boolean, seed: number): THREE.Group {
  const g = new THREE.Group();
  const r = rng(seed);
  const d = carton(1.25, 0.62, 0.7, kraft(C.kraftDark));
  d.position.y = 0.41;
  g.add(d);
  const chair = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.27, 0.4, 16), matte(vacant ? 0xb9ad94 : color));
  chair.castShadow = true;
  chair.position.set(0, 0.3, 0.68);
  if (vacant) {
    // pushed back and turned away: nobody sits here now
    chair.position.set(0.35, 0.3, 0.95);
    chair.rotation.z = 0.25;
    const card = new THREE.Mesh(new THREE.CylinderGeometry(0.01, 0.01, 0.5, 3, 1, true), matte(C.paper));
    const tent = new THREE.Group();
    for (const sgn of [-1, 1]) {
      const leaf = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.02, 0.24), matte(C.paper));
      leaf.position.set(0, 0.84, sgn * 0.08);
      leaf.rotation.x = sgn * 1.0;
      leaf.castShadow = true;
      tent.add(leaf);
    }
    card.visible = false;
    g.add(tent, card);
  } else {
    const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.02, 0.36), matte(C.paper));
    sheet.position.set((r() - 0.5) * 0.4, 0.735, 0);
    sheet.rotation.y = (r() - 0.5) * 0.7;
    const mug = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.07, 0.16, 12), matte(color));
    mug.position.set(0.45, 0.8, -0.15);
    g.add(sheet, mug);
  }
  g.add(chair);
  return g;
}

function buildHQ(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  let shell = new THREE.Group();
  g.add(shell);
  let width = -1;
  let desks: { g: THREE.Group; born: number; key: string }[] = [];
  let shellBorn = -100;

  // a flag on a stick: the company exists from its first moment
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 4.2, 8), matte(0xd9c7a0));
  pole.castShadow = true;
  const shape = new THREE.Shape();
  shape.moveTo(0, 0);
  shape.lineTo(1.5, -0.42);
  shape.lineTo(0, -0.84);
  shape.closePath();
  const pennant = new THREE.Mesh(new THREE.ShapeGeometry(shape), new THREE.MeshStandardMaterial({ color: C.signal, roughness: 0.8, side: THREE.DoubleSide }));
  pennant.castShadow = true;
  g.add(pole, pennant);

  const buildShell = (w: number) => {
    g.remove(shell);
    shell.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    shell = tray(w, 7.6, [{ side: "back", at: 0 }, { side: "left", at: 0.2 }, { side: "right", at: 0.2 }]);
    // the lid, folded back
    for (const sg of [-1, 1]) {
      const f = flap(w * 0.39, 2.2);
      f.position.set(sg * w * 0.3, 0.9, -3.8);
      f.rotation.x = 0.95;
      shell.add(f);
    }
    for (const sg of [-1, 1]) {
      const f = carton(0.07, 1.5, 2.6, kraft(), false);
      f.geometry.translate(0, 0.75, 0);
      addEdges(f);
      f.position.set(sg * (w / 2 - 0.0), 0.9, -1.9);
      f.rotation.z = -sg * 1.15;
      shell.add(f);
    }
    if (w > 8) {
      const label = sticker(1.9, 1.2, 3, "#1c1b18");
      label.rotation.x = -Math.PI / 2;
      label.position.set(w / 2 - 1.9, 0.115, 2.6);
      label.rotation.z = 0.08;
      shell.add(label);
    }
    g.add(shell);
    pole.position.set(-(w / 2 - 0.6), 2.1, -3.3);
    pennant.position.set(-(w / 2 - 0.6), 4.15, -3.3);
  };

  const site: Partial<Site> & { group: THREE.Group } = {
    group: g,
    route: [],
    slot: (i) => {
      const cols = width >= 9 ? [-1.35, 1.35, -3.6, 3.6] : [-1.15, 1.15];
      return grid(HUB, cols, [1.5, -0.9])(i);
    },
    labelAt: V(0, -3.9, 2.7),
    mailAt: V(0, -3.6, 1.2),
    radius: 7.5,
    setDesks: (list, now, instant) => {
      const w = hqWidth(list.length);
      if (w !== width) {
        width = w;
        buildShell(w);
        shellBorn = instant ? -100 : now;
        for (const d of desks) shell.add(d.g); // re-parent: keep the desks on the new floor
      }
      list.forEach((d, i) => {
        const key = `${d.color}:${d.vacant}`;
        const spot = deskSpot(i, w);
        let cur = desks[i];
        if (!cur || cur.key !== key) {
          if (cur) shell.remove(cur.g);
          cur = { g: buildDesk(d.color, d.vacant, 11 + i), born: instant ? -100 : now, key };
          desks[i] = cur;
          shell.add(cur.g);
        }
        cur.g.position.set(spot.x, 0, spot.z);
        cur.g.rotation.y = spot.rot;
        if (!cur.g.parent) shell.add(cur.g);
      });
      for (const d of desks.slice(list.length)) shell.remove(d.g);
      desks = desks.slice(0, list.length);
    },
    tick: (t) => {
      pennant.rotation.y = Math.sin(t * 1.7) * 0.22 + 0.15;
      for (const d of desks) {
        const k = clamp((t - d.born) / 0.55, 0, 1);
        d.g.scale.setScalar(Math.max(0.001, overshoot(k)));
      }
      const k = clamp((t - shellBorn) / 0.5, 0, 1);
      shell.scale.set(1, 1, 1);
      if (k < 1) shell.scale.set(0.96 + 0.04 * overshoot(k), 1, 1);
    },
  };
  return site;
}

export interface Knowledge {
  files: number; // files the customer has given us
  read: number; // distinct files an agent has opened (read or loaded as a table)
  unseen?: number; // new or changed files nobody has opened yet
  drops: number; // deliveries of new data
  notes: number; // what the company has learned: memories and knowledge-base entries
}

/** The data room shows what the company knows: raw boxes and loose paper for what nobody has read yet,
    labelled folders on the shelves for what has been read, and a bookcase for what was learned. */
function buildArchive(): Partial<Site> & { group: THREE.Group } {
  const g = tray(6.2, 5.6, [{ side: "right", at: 0 }]);
  const tabs = [0xf5f0e2, 0xf0532d, 0x8fb7d9, 0xe9b213, 0xf5f0e2, 0x7fc8a9];
  const shelfXs = [-1.95, 0, 1.95];
  for (let i = 0; i < 3; i++) {
    const x = shelfXs[i];
    const box = carton(1.7, 1.7, 1.15, kraft(i === 1 ? C.kraft : C.kraftDark));
    box.position.set(x, 0.95, -2.0);
    g.add(box);
    const lab = sticker(0.8, 0.5, 20 + i, "#1c1b18");
    lab.position.set(x, 0.9, -1.415);
    g.add(lab);
  }
  // the bookcase along the left wall
  const caseW = 0.5, caseH = 2.2, caseD = 3.2;
  const bookcase = carton(caseW, caseH, caseD, kraft(C.kraftDark));
  bookcase.position.set(-2.75, caseH / 2 + 0.1, 0.3);
  g.add(bookcase);
  for (const y of [0.75, 1.45]) {
    const board = new THREE.Mesh(new THREE.BoxGeometry(caseW + 0.06, 0.05, caseD), kraft(C.kraftLight));
    board.position.set(-2.45, y, 0.3);
    g.add(board);
  }

  const filed = new THREE.Group(); // folders on the shelves
  const raw = new THREE.Group(); // loose paper and unopened parcels
  const books = new THREE.Group();
  g.add(filed, raw, books);
  const paperGeo = new THREE.BoxGeometry(0.7, 0.03, 0.95);
  const paperMat = matte(C.paper);
  const folderGeos = [0.55, 0.65, 0.75, 0.85].map((h) => new THREE.BoxGeometry(0.08, h, 0.92));
  const tabMats = tabs.map((c) => matte(c));
  const bookMats = [0x2f6fde, 0xf0532d, 0xe9b213, 0x1f9d6b, 0x7a4b2a, 0xf5f0e2].map((c) => matte(c));
  let parcels: { m: THREE.Object3D; born: number }[] = [];
  let last = "";
  let lastDrops = -1;

  const setKnowledge = (k: Knowledge, now: number, instant: boolean) => {
    const key = `${k.files}:${k.read}:${k.drops}:${k.notes}:${k.unseen ?? 0}`;
    if (key === last) return;
    last = key;
    const r = rng(5);
    // filed: one folder per two files read, up to what three shelves hold
    filed.clear();
    const folders = Math.min(54, Math.ceil(k.read / 2));
    for (let i = 0; i < folders; i++) {
      const shelf = i % 3, n = Math.floor(i / 3);
      const f = new THREE.Mesh(folderGeos[Math.floor(r() * 4)], tabMats[Math.floor(r() * tabMats.length)]);
      f.position.set(shelfXs[shelf] - 0.75 + n * 0.085, 1.85, -2.0);
      f.rotation.z = (r() - 0.5) * 0.12;
      f.castShadow = true;
      filed.add(f);
    }
    // raw: what nobody has read yet
    raw.clear();
    const unread = Math.max(0, k.files - k.read);
    const share = k.files ? unread / k.files : 0;
    const sheets = unread ? Math.round(3 + share * 30) : 0;
    for (let i = 0; i < sheets; i++) {
      const p = new THREE.Mesh(paperGeo, paperMat);
      const col = Math.floor(i / 12);
      p.position.set(-1.4 + col * 0.95, 0.12 + (i % 12) * 0.035, 1.75 - col * 0.12);
      p.rotation.y = 0.3 + (r() - 0.5) * 0.9;
      p.castShadow = true;
      raw.add(p);
    }
    const fresh = k.unseen != null ? Math.min(3, Math.ceil(k.unseen / 5)) : Math.min(3, k.drops);
    const boxes = unread ? Math.min(7, Math.max(1, Math.round(share * 4)) + fresh) : 0;
    const newBox = !instant && lastDrops >= 0 && k.drops > lastDrops;
    parcels = [];
    for (let i = 0; i < boxes; i++) {
      const b = carton(0.75, 0.55, 0.6, kraft(i % 2 ? C.kraft : C.kraftDark));
      const layer = i >= 4 ? 1 : 0;
      const j = layer ? i - 4 : i;
      b.position.set(1.0 + (j % 2) * 0.85 - layer * 0.2, 0.38 + layer * 0.55, 0.9 + Math.floor(j / 2) * 0.75);
      b.rotation.y = (r() - 0.5) * 0.5;
      raw.add(b);
      parcels.push({ m: b, born: newBox && i === boxes - 1 ? now : -100 });
    }
    lastDrops = k.drops;
    // the bookcase fills with what was learned
    books.clear();
    const n = Math.min(60, k.notes);
    for (let i = 0; i < n; i++) {
      const row = Math.floor(i / 20), at = i % 20;
      const h = 0.42 + r() * 0.2;
      const b = new THREE.Mesh(new THREE.BoxGeometry(0.34, h, 0.12), bookMats[Math.floor(r() * bookMats.length)]);
      b.position.set(-2.45, [0.1, 0.78, 1.48][row] + h / 2 + 0.03, -1.15 + at * 0.145);
      b.rotation.x = (r() - 0.5) * 0.08;
      b.castShadow = true;
      books.add(b);
    }
  };
  return {
    setKnowledge,
    tick: (t: number) => {
      for (const p of parcels) p.m.scale.setScalar(Math.max(0.001, overshoot(clamp((t - p.born) / 0.5, 0, 1))));
    },
    group: g,
    route: [HQ_LEFT, ARCHIVE_DOOR],
    slot: grid(ARCHIVE, [0.3, -1.1, 1.7], [0.9, -0.5]),
    labelAt: V(ARCHIVE.x, ARCHIVE.z - 2.0, 2.9),
    mailAt: V(ARCHIVE.x, ARCHIVE.z - 2, 2),
    radius: 4.6,
  };
}

/** The jury room: a closed tray with a bench. No door and no road: nobody who is judged walks in (D-033). */
function buildJury(): Partial<Site> & { group: THREE.Group } {
  const W = 7.4, D = 4.6;
  const g = tray(W, D, []);
  const bench = carton(W - 1.0, 0.7, 0.9, kraft(C.kraftDark));
  bench.position.set(0, 0.45, -1.45);
  g.add(bench);
  // the front of the bench: a strip of paper like a court's nameboard
  const board = new THREE.Mesh(new THREE.BoxGeometry(W - 1.4, 0.3, 0.02), matte(C.paper));
  board.position.set(0, 0.55, -0.99);
  g.add(board);
  // a ruler on the floor: the code checks measure, they do not judge
  const ruler = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.03, 0.32), matte(0xe9b213, 0.7));
  ruler.position.set(-1.6, 0.12, 1.55);
  ruler.rotation.y = 0.12;
  ruler.castShadow = true;
  g.add(ruler);
  for (let i = 0; i < 12; i++) {
    const tick = new THREE.Mesh(new THREE.BoxGeometry(0.02, 0.035, i % 4 === 0 ? 0.18 : 0.1), matte(C.ink));
    tick.position.set(-2.7 + i * 0.2, 0.135, 1.44);
    tick.rotation.y = 0.12;
    g.add(tick);
  }
  // a gavel block
  const block = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.24, 0.1, 18), matte(0x7a4b2a));
  block.position.set(W / 2 - 1.1, 0.85, -1.45);
  g.add(block);
  return {
    group: g,
    route: [], // no road: see above
    slot: grid(JURY, [0, -1.3, 1.3, -2.6, 2.6], [-0.55, 0.9]),
    labelAt: V(JURY.x, JURY.z - 2.0, 1.1),
    mailAt: V(JURY.x, JURY.z, 1.4),
    radius: 4.8,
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
  const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.26, 16, 12), new THREE.MeshStandardMaterial({ color: C.signal, emissive: C.signal, emissiveIntensity: 0 }));
  beacon.position.set(2.35, 4.75, -2.5);
  beacon.visible = false;
  g.add(beacon);
  let alarm = false;
  const calm = new THREE.Color(0xfbf8ef), hot = new THREE.Color(0xf0532d);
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
    setAlarm: (on) => {
      alarm = on;
      beacon.visible = on;
      puffMat.color.copy(on ? hot : calm);
    },
    tick: (t) => {
      if (alarm) {
        const k = 0.5 + 0.5 * Math.sin(t * 6);
        (beacon.material as THREE.MeshStandardMaterial).emissiveIntensity = 0.4 + k * 1.4;
        beacon.scale.setScalar(0.9 + k * 0.35);
      }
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
  // its paperwork, on the pad: loose sheets nobody has read, a box of folders we have
  const stackG = new THREE.Group();
  g.add(stackG);
  const sheetGeo = new THREE.BoxGeometry(0.55, 0.03, 0.75);
  const sheetMat = matte(C.paper);
  const folderGeo = new THREE.BoxGeometry(0.07, 0.5, 0.62);
  let stackKey = "";
  const setStack = (files: number, opened: number, unseen: number) => {
    const key = `${files}:${opened}:${unseen}`;
    if (key === stackKey) return;
    stackKey = key;
    stackG.clear();
    const sr = rng(h + 7);
    const loose = Math.min(16, Math.ceil(Math.max(0, files - opened) / 5));
    for (let i = 0; i < loose; i++) {
      const p = new THREE.Mesh(sheetGeo, sheetMat);
      p.position.set(-1.55, 0.13 + i * 0.032, 2.55);
      p.rotation.y = (sr() - 0.5) * 0.9;
      p.castShadow = true;
      stackG.add(p);
    }
    if (opened > 0) {
      const tray = carton(1.15, 0.4, 0.85, kraft(C.kraftDark));
      tray.position.set(1.4, 0.3, 2.6);
      stackG.add(tray);
      const n = Math.min(13, Math.ceil(opened / 2));
      for (let i = 0; i < n; i++) {
        const f = new THREE.Mesh(folderGeo, matte(i % 3 === 0 ? accent : 0xf5f0e2));
        f.position.set(0.92 + i * 0.075, 0.55, 2.6);
        f.rotation.z = (sr() - 0.5) * 0.1;
        f.castShadow = true;
        stackG.add(f);
      }
    }
    if (unseen > 0) {
      const box = carton(0.6, 0.45, 0.5, kraft(C.kraft));
      box.position.set(-0.4, 0.33, 2.9);
      const tape = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.08, 0.52), matte(C.signal));
      tape.position.set(-0.4, 0.5, 2.9);
      stackG.add(box, tape);
    }
  };
  return {
    setStack,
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
  } else if (kind === "jury") {
    centre = JURY.clone();
    part = buildJury();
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
