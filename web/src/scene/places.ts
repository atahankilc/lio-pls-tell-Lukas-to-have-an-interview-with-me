/* Where things stand in the world, and what stands there.

   A white world laid out like a floor plan, read left to right: our building (a row of rooms along
   its back wall, the overseer's office, the data room and the mail room, opening onto a work floor
   with two staggered rows of desks), the customer in the middle, its suppliers in a grid to the
   right. Every other company is
   built the same way: a rectangular floor in its colour with a straight wall at the back, a
   bookcase along that wall, and desks where its people sit. Straight lanes run between them.
   The overseer watches from behind the horizon; the jury sits on one raised bench beside her.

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

/** A floor's extent in world coordinates. */
export interface Rect {
  x0: number;
  x1: number;
  z0: number; // back
  z1: number; // front
}

/* ---------- the layout ---------- */

/** Gaps between floors: wide enough for a lane and a row of case blocks. */
const GAP = 4.5;

const CUSTOMER_W = 24, CUSTOMER_D = 17;
const SUPPLIER_W = 10.5, SUPPLIER_D = 7.5;
const SUPPLIER_COLS = 2;
const SUPPLIER_COLORS = ["#e4572e", "#3a86ff", "#f2b705", "#1f9d6b", "#ff6fa8", "#16a3b8", "#9b5de5", "#f77f00"];
const CUSTOMER_COLORS = ["#ef6f5c", "#00a6a6", "#c05299"];

const rectCentre = (r: Rect) => V((r.x0 + r.x1) / 2, (r.z0 + r.z1) / 2);

/* Our building, seen from the front: a row of rooms along the back wall (the overseer's office, the data room,
   the mail room) opening onto one work floor. A lane runs across the work floor, in line with the corridor across
   the customer's floor; the desks stand in two staggered rows, one behind the lane and one in front of it, so no
   desk stands right behind another and every agent's label has room of its own. */
const OUR_X1 = -16.5; // its east edge: a lane's width from the customer
const SUITE_W = 15, ARCHIVE_W = 12.5, MAILROOM_W = 8.5;
const OUR_X0 = OUR_X1 - SUITE_W - ARCHIVE_W - MAILROOM_W;
const OUR_Z0 = -11; // the back wall
const ROOMS_Z1 = 0; // where the rooms open onto the work floor
const OUR_Z1 = 17; // the front edge
/** The lane across our work floor: everyone leaving or reaching a desk passes through it. */
const LANE_Z = 8.1;
/** The work floor; the office's site stands at its centre. */
const HQ_RECT: Rect = { x0: OUR_X0, x1: OUR_X1, z0: ROOMS_Z1, z1: OUR_Z1 };
const HQ = rectCentre(HQ_RECT);
export const HUB = V(HQ.x, LANE_Z);
const HQ_EAST = V(OUR_X1 + 0.6, LANE_Z);

/** The overseer's own office: the first room along the back wall. */
export const SUITE_RECT: Rect = { x0: OUR_X0, x1: OUR_X0 + SUITE_W, z0: OUR_Z0, z1: ROOMS_Z1 };
const SUITE_D = SUITE_RECT.z1 - SUITE_RECT.z0;
const SUITE = rectCentre(SUITE_RECT);
const SUITE_FLOOR = FLOOR + 0.04;
/** The overseer: one of our bots, a size above the rest, at her desk in her own office. */
export const VERA = { at: new THREE.Vector3(SUITE.x, SUITE_FLOOR + 0.55, SUITE.z - 2.0), size: 1.8 };
/** The data room: the middle room, a library along the back wall. */
const ARCHIVE_RECT: Rect = { x0: SUITE_RECT.x1, x1: SUITE_RECT.x1 + ARCHIVE_W, z0: OUR_Z0, z1: ROOMS_Z1 };
const ARCHIVE = rectCentre(ARCHIVE_RECT);
/** The mail room: the last room, nearest the customer. */
const MAIL_RECT: Rect = { x0: ARCHIVE_RECT.x1, x1: OUR_X1, z0: OUR_Z0, z1: ROOMS_Z1 };
/** The mail desk's clerk stands behind the post office's counter in the mail room. */
export const POST_DOOR = V(MAIL_RECT.x0 + 2.0, ROOMS_Z1 - 3.4);
/** A room's way out: from the lane straight back to its doorway. */
const doorway = (x: number) => [V(x, LANE_Z), V(x, ROOMS_Z1 + 0.8)];
export const POST_ROUTE = doorway(POST_DOOR.x);
/** The world ends in mist a little behind the back row. */
export const WORLD_END_Z = -16;

export function customerSpot(n: number): THREE.Vector3 {
  return V(0, 2 - n * (CUSTOMER_D + GAP)); // a second customer stands behind the first
}
const customerRect = (n: number): Rect => {
  const c = customerSpot(n);
  return { x0: c.x - CUSTOMER_W / 2, x1: c.x + CUSTOMER_W / 2, z0: c.z - CUSTOMER_D / 2, z1: c.z + CUSTOMER_D / 2 };
};
/** The corridor across the customer's floor, in line with our lane. */
const C_IN = V(customerRect(0).x0 - 1, LANE_Z);
const C_OUT = V(customerRect(0).x1 + 1, LANE_Z);

/** Suppliers in a grid to the right of the customer, filled left to right, row by row. */
const SUP_X0 = customerRect(0).x1 + GAP;
const SUP_Z0 = customerRect(0).z0 - 1.5;
export function supplierSpot(n: number): THREE.Vector3 {
  const col = n % SUPPLIER_COLS, row = Math.floor(n / SUPPLIER_COLS);
  return V(SUP_X0 + SUPPLIER_W / 2 + col * (SUPPLIER_W + GAP), SUP_Z0 + SUPPLIER_D / 2 + row * (SUPPLIER_D + GAP));
}
const supplierRect = (n: number): Rect => {
  const c = supplierSpot(n);
  return { x0: c.x - SUPPLIER_W / 2, x1: c.x + SUPPLIER_W / 2, z0: c.z - SUPPLIER_D / 2, z1: c.z + SUPPLIER_D / 2 };
};

/** The bench: one column, raised above the horizon behind the data room, beside the overseer. */
const BENCH = V((SUITE.x + ARCHIVE.x) / 2, OUR_Z0 - 6.2);
export const BENCH_SKY = { scale: 1.25, y: 12 };

/** Between the office and the customer: where agents wait who are on their way somewhere. */
export const JUNCTION = V((HQ_EAST.x + C_IN.x) / 2, LANE_Z + 4.1);
export const ROAD_ROUTE = [HQ_EAST, JUNCTION];

export interface Site {
  id: string;
  kind: string;
  color: string;
  group: THREE.Group;
  road: THREE.Group | null;
  centre: THREE.Vector3;
  /** Its floor: the open cases stand in a row along its front edge. */
  rect: Rect | null;
  /** Points from the office out to this place's gate. */
  route: THREE.Vector3[];
  slot(i: number): THREE.Vector3;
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
  setPeople?: (n: number, vacant?: number) => THREE.Vector3[];
  /** Its garden: where its people who are away spend the time, one spot each (world positions). */
  setAway?: (n: number) => LeisureSpot[];
  /** A small company: closed while everyone we know there is away; the text says until when. null opens it. */
  setClosed?: (until: string | null) => void;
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

const WALL_MAT = () => new THREE.MeshStandardMaterial({ color: 0xfbfaf7, roughness: 0.85 });

/** Every company is built like our office: a rectangular floor, a straight wall at the back with short returns at
 *  the corners, a strip of its colour along the top. Local coordinates: the group sits at the rect's centre. */
function campus(g: THREE.Group, w: number, d: number, color: string, wallH: number): { top: number; rim: THREE.Mesh } {
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w, FLOOR, d), matte(tint(color, 0.8))), 0, FLOOR / 2, 0);
  const wall = WALL_MAT();
  const back = -d / 2 + 0.35;
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 0.7, wallH, 0.24), wall), 0, FLOOR + wallH / 2, back);
  const ret = Math.min(3, d * 0.3);
  for (const sx of [-1, 1]) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.24, wallH, ret), wall), sx * (w / 2 - 0.47), FLOOR + wallH / 2, back + ret / 2 - 0.12);
  const rimM = new THREE.MeshStandardMaterial({ color, roughness: 0.85 });
  const rim = add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 0.6, 0.16, 0.34), rimM), 0, FLOOR + wallH + 0.08, back);
  for (const sx of [-1, 1]) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.16, ret + 0.1), rimM), sx * (w / 2 - 0.47), FLOOR + wallH + 0.08, back + ret / 2 - 0.12);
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
  let count = "";
  let seats: THREE.Vector3[] = [];
  // the last `vacant` desks belong to people who are away: their chairs stand pushed back
  return (n: number, vacant = 0) => {
    if (`${n}:${vacant}` !== count) {
      count = `${n}:${vacant}`;
      desks.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
      desks.clear();
      seats = seatsFor(n, at.perRow, at.dx, at.rowZ).map((p, i) => workstation(desks, p.x + at.x, p.z, shade(color, 0.1), i >= n - vacant).add(centre));
    }
    return seats.map((s) => s.clone());
  };
}

/** Where someone who is away spends the time: in the pool, on a deckchair, or playing ball on the lawn. */
export type LeisureKind = "pool" | "lounge" | "lawn";
export interface LeisureSpot {
  p: THREE.Vector3;
  kind: LeisureKind;
}

/** A garden behind a company's back wall, with a pool, two deckchairs under an umbrella, a lawn and a ball.
 *  People who are away (their own out-of-office reply) go there instead of sitting at their desks. */
function garden(g: THREE.Group, centre: THREE.Vector3, w: number, d: number, color: string) {
  // deep enough that what happens there shows above the back wall and its bookcase
  const DEPTH = 9;
  const z0 = -d / 2, zMid = z0 - DEPTH / 2 - 0.8;
  const white = matte(0xffffff, 0.75);
  // the lawn, level with the floor
  add(g, new THREE.Mesh(new RoundedBoxGeometry(w - 0.4, FLOOR, DEPTH, 2, 0.12), matte(0xa8d672, 0.95)), 0, FLOOR / 2, z0 - DEPTH / 2);
  // the pool: white coping, water on top; a swimmer's body below the water is inside the lawn and out of sight
  const PX = -3.6, PZ = zMid - 0.4, PW = 9, PD = 3.2;
  add(g, new THREE.Mesh(new RoundedBoxGeometry(PW + 0.6, 0.1, PD + 0.6, 2, 0.05), white), PX, FLOOR + 0.03, PZ);
  const waterMat = new THREE.MeshStandardMaterial({ color: 0x4fc3e8, emissive: 0x1f8fb8, emissiveIntensity: 0.25, roughness: 0.15, metalness: 0.05 });
  const water = add(g, new THREE.Mesh(new THREE.BoxGeometry(PW, 0.06, PD), waterMat), PX, FLOOR + 0.09, PZ);
  const ring = add(g, new THREE.Mesh(new THREE.TorusGeometry(0.42, 0.14, 10, 24), matte(0xf0532d, 0.6)), PX + 3.2, FLOOR + 0.16, PZ + 0.7);
  ring.rotation.x = -Math.PI / 2;
  // two deckchairs under an umbrella in the company's colour
  const chairM = matte(0xfbfaf6, 0.7), stripe = matte(tint(color, 0.15), 0.7);
  const LOUNGE = [V(3.6, zMid - 0.5), V(6.0, zMid - 0.5)];
  for (const p of LOUNGE) {
    const c = new THREE.Group();
    add(c, new THREE.Mesh(new RoundedBoxGeometry(1.1, 0.14, 1.8, 2, 0.05), chairM), 0, 0.3, 0.1);
    add(c, new THREE.Mesh(new RoundedBoxGeometry(1.1, 0.14, 1.0, 2, 0.05), stripe), 0, 0.62, -0.9).rotation.x = 0.85;
    for (const sx of [-0.45, 0.45]) for (const sz of [-0.6, 0.8]) add(c, new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.3, 0.07), white), sx, 0.15, sz);
    add(g, c, p.x, FLOOR, p.z);
  }
  const UMB = V(4.8, zMid - 1.6);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 2.6, 8), white), UMB.x, FLOOR + 1.3, UMB.z);
  add(g, new THREE.Mesh(new THREE.ConeGeometry(1.7, 0.6, 12), matte(color, 0.6)), UMB.x, FLOOR + 2.75, UMB.z);
  // two round trees at the ends
  const leaf = matte(0x5fae4e, 0.9), bark = matte(0x9a7242, 0.9);
  for (const [x, z, s] of [[-w / 2 + 1.4, zMid - 1.4, 1.25], [w / 2 - 1.3, zMid - 1.7, 1.05]]) {
    add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.2, 1.4, 8), bark), x, FLOOR + 0.7, z);
    add(g, new THREE.Mesh(new THREE.IcosahedronGeometry(s, 1), leaf), x, FLOOR + 1.4 + s * 0.8, z);
  }
  // the ball, thrown between the first two on the lawn
  const ball = new THREE.Group();
  add(ball, new THREE.Mesh(new THREE.SphereGeometry(0.26, 16, 8, 0, Math.PI), matte(0xffffff, 0.5)), 0, 0, 0);
  add(ball, new THREE.Mesh(new THREE.SphereGeometry(0.26, 16, 8, Math.PI, Math.PI), matte(0xf2b705, 0.5)), 0, 0, 0);
  add(g, ball, 0, 0, 0).visible = false;

  const SPOTS: { x: number; z: number; kind: LeisureKind }[] = [
    { x: LOUNGE[0].x, z: LOUNGE[0].z, kind: "lounge" },
    { x: PX - 1.6, z: PZ + 0.2, kind: "pool" },
    { x: 8.4, z: zMid + 0.2, kind: "lawn" },
    { x: 10.4, z: zMid - 0.6, kind: "lawn" },
    { x: PX + 1.4, z: PZ - 0.4, kind: "pool" },
    { x: LOUNGE[1].x, z: LOUNGE[1].z, kind: "lounge" },
    { x: PX - 3.6, z: PZ - 0.6, kind: "pool" },
    { x: PX + 3.4, z: PZ - 0.5, kind: "pool" },
  ];
  // a swimmer stands in the water up to the shoulders; a lounger lies on the chair
  const Y: Record<LeisureKind, number> = { pool: FLOOR - 0.72, lounge: FLOOR + 0.38, lawn: FLOOR };
  let lawn: THREE.Vector3[] = [];
  return {
    setAway: (n: number): LeisureSpot[] => {
      const out: LeisureSpot[] = [];
      for (let i = 0; i < n; i++) {
        const s = SPOTS[i] ?? { x: -w / 2 + 3 + ((i - SPOTS.length) % 6) * 1.5, z: zMid + 1.6 - Math.floor((i - SPOTS.length) / 6) * 1.3, kind: "lawn" as const };
        out.push({ p: V(s.x, s.z, Y[s.kind]).add(new THREE.Vector3(centre.x, 0, centre.z)), kind: s.kind });
      }
      lawn = out.filter((s) => s.kind === "lawn").slice(0, 2).map((s) => s.p.clone().sub(new THREE.Vector3(centre.x, 0, centre.z)));
      ball.visible = lawn.length > 0;
      return out;
    },
    tick: (t: number) => {
      ring.rotation.z = t * 0.3;
      waterMat.emissiveIntensity = 0.22 + 0.06 * Math.sin(t * 1.3);
      water.position.y = FLOOR + 0.09 + 0.01 * Math.sin(t * 2);
      if (!lawn.length) return;
      const PERIOD = 1.5;
      const k = (t / PERIOD) % 1, leg = Math.floor(t / PERIOD) % 2;
      const [a, b] = lawn.length > 1 ? (leg ? [lawn[1], lawn[0]] : [lawn[0], lawn[1]]) : [lawn[0], lawn[0]];
      ball.position.set(lerpN(a.x, b.x, k), FLOOR + 1.7 + Math.sin(Math.PI * k) * (lawn.length > 1 ? 1.6 : 1.1), lerpN(a.z, b.z, k) + 0.3);
      ball.rotation.set(t * 4, t * 2.5, 0);
    },
  };
}
const lerpN = (a: number, b: number, k: number) => a + (b - a) * k;

/** A roller shutter across a company's front with a sign on it: the shop is closed because everyone we know
 *  there is away. It rolls down when it closes and up when someone is back. */
function shutter(g: THREE.Group, w: number, d: number, color: string) {
  const H = 2.3, W = w - 0.3, z = d / 2 - 0.05;
  const all = new THREE.Group();
  add(g, all, 0, FLOOR + H, z);
  all.visible = false;
  // the roller box stays at the top; the slats hang from it and scale down from there
  add(all, new THREE.Mesh(new RoundedBoxGeometry(W + 0.3, 0.4, 0.5, 2, 0.08), matte(shade(color, 0.25), 0.6)), 0, 0.15, 0);
  const curtain = new THREE.Group();
  all.add(curtain);
  const slat = matte(0xc9ccd1, 0.55), groove = matte(0x9aa0a8, 0.7);
  const N = 9;
  for (let k = 0; k < N; k++) {
    add(curtain, new THREE.Mesh(new THREE.BoxGeometry(W, H / N - 0.03, 0.08), slat), 0, -(k + 0.5) * (H / N), 0);
    add(curtain, new THREE.Mesh(new THREE.BoxGeometry(W, 0.03, 0.1), groove), 0, -(k + 1) * (H / N) + 0.015, 0);
  }
  // the sign: "Closed", and until when (from the out-of-office replies)
  const cv = document.createElement("canvas");
  cv.width = 512;
  cv.height = 200;
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  // the board stands on a post in the middle of the empty floor, leaning back toward the viewer
  const board = new THREE.Group();
  add(g, board, 0, FLOOR, 0.4);
  board.visible = false;
  add(board, new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.08, 1.6, 8), matte(0x2a2a2e, 0.6)), 0, 0.8, -0.1);
  add(board, new THREE.Mesh(new THREE.CylinderGeometry(0.5, 0.55, 0.08, 20), matte(0x2a2a2e, 0.6)), 0, 0.04, -0.1);
  const sign = add(board, new THREE.Mesh(new THREE.PlaneGeometry(4.2, 1.64), new THREE.MeshBasicMaterial({ map: tex, toneMapped: false, side: THREE.DoubleSide })), 0, 2.2, 0);
  sign.rotation.x = -0.55;
  const paint = (until: string) => {
    const c = cv.getContext("2d")!;
    c.fillStyle = "#fbfaf6";
    c.beginPath();
    c.roundRect(4, 4, 504, 192, 22);
    c.fill();
    c.lineWidth = 8;
    c.strokeStyle = "#f0532d";
    c.stroke();
    c.textAlign = "center";
    c.fillStyle = "#f0532d";
    c.font = "800 84px system-ui, -apple-system, sans-serif";
    c.fillText("CLOSED", 256, 98);
    c.fillStyle = "#1c1b18";
    c.font = "700 50px system-ui, -apple-system, sans-serif";
    c.fillText(until, 256, 164);
    tex.needsUpdate = true;
  };
  let to = 0, k = 0;
  return {
    /** `until`: the text under "Closed" (e.g. "until 21 December"); null opens the shop. */
    setClosed: (until: string | null) => {
      if (until != null) paint(until);
      to = until != null ? 1 : 0;
      if (to) all.visible = true;
    },
    tick: (_t: number) => {
      k += (to - k) * 0.08;
      if (Math.abs(to - k) < 0.002) k = to;
      curtain.scale.y = Math.max(0.001, k);
      board.visible = k > 0.02;
      board.scale.setScalar(Math.max(0.001, overshoot(clamp((k - 0.3) / 0.7, 0, 1))));
      if (!to && !k) all.visible = false;
    },
  };
}

/** A straight bookcase along a back wall, from x0 to x1, its back against z: shelves and books in the given tones.
 *  `fill` 0..1 shows that share of its books, from the bottom shelf up, left to right. */
function bookcase(g: THREE.Group, x0: number, x1: number, z: number, levels: number, LH: number, tones: THREE.Material[], seed: number) {
  const white = matte(0xffffff, 0.8);
  const w = x1 - x0, cx = (x0 + x1) / 2, depth = 0.6;
  for (let l = 0; l <= levels; l++) add(g, new THREE.Mesh(new THREE.BoxGeometry(w, 0.08, depth), white), cx, FLOOR + l * LH + 0.08, z + depth / 2);
  const bays = Math.max(1, Math.round(w / 2.6));
  for (let k = 0; k <= bays; k++) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.1, levels * LH, depth), white), x0 + (k * w) / bays, FLOOR + (levels * LH) / 2, z + depth / 2);
  const r = rng(seed);
  const books: THREE.Mesh[] = [];
  for (let l = 0; l < levels; l++) {
    let x = x0 + 0.1;
    while (x < x1 - 0.2) {
      const bw = 0.14 + r() * 0.17, h = LH * (0.6 + r() * 0.28);
      const b = add(g, new THREE.Mesh(new THREE.BoxGeometry(bw * 0.92, h, depth * 0.78), tones[Math.floor(r() * tones.length)]), x + bw / 2, FLOOR + 0.12 + l * LH + h / 2, z + depth / 2);
      if (r() < 0.06) b.rotation.z = 0.2;
      b.visible = false;
      books.push(b);
      x += bw + 0.01;
    }
  }
  return { fill: (k: number) => books.forEach((b, i) => (b.visible = i < Math.round(clamp(k, 0, 1) * books.length))), top: FLOOR + levels * LH };
}

const tonesOf = (color: string) => [new THREE.Color(color), tint(color, 0.4), shade(color, 0.3), new THREE.Color(0xf5f0e6), new THREE.Color(0x334155), new THREE.Color(0xf2b705)].map((c) => matte(c, 0.75));

/** What a company's bookcase shows: what we have read of its files, loose paper for the rest, a taped box for new files. */
function papersOf(g: THREE.Group, w: number, d: number, levels: number, color: string, seed: number) {
  const back = -d / 2 + 0.5;
  const shelf = bookcase(g, -w / 2 + 1.1, w / 2 - 1.1, back, levels, 0.95, tonesOf(color), seed);
  const loose = new THREE.Group();
  add(g, loose, -w / 2 + 1.6, FLOOR, back + 1.5);
  const fresh = parcel();
  add(g, fresh, w / 2 - 1.6, FLOOR, back + 1.5);
  fresh.visible = false;
  let key = "";
  return (files: number, opened: number, unseen: number) => {
    const k = `${files}:${opened}:${unseen}`;
    if (k === key) return;
    key = k;
    shelf.fill(files ? opened / files : 0);
    pile(loose, Math.min(10, Math.ceil(Math.max(0, files - opened) / 5)), seed + 3, color);
    fresh.visible = unseen > 0;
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

/** Our colour: the strip along our building's top. */
const OURS = "#7b61ff";
const OUR_WALL_H = 4.6;

/** The mail desk's colour: the mail room's floor and its pigeonholes. */
const MAIL = "#e4572e";

/** A plant in a white pot. */
function pottedPlant(g: THREE.Object3D, x: number, z: number, s = 1) {
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.42 * s, 0.32 * s, 0.75 * s, 20), matte(0xffffff, 0.7)), x, FLOOR + 0.38 * s, z);
  const leaf = matte(0x4f9d5a, 0.85);
  for (const [lx, ly, lz, r] of [[0, 1.2, 0, 0.55], [0.28, 1.65, 0.1, 0.42], [-0.24, 1.75, -0.1, 0.38], [0.04, 2.1, 0.04, 0.3]])
    add(g, new THREE.Mesh(new THREE.IcosahedronGeometry(r * s, 1), leaf), x + lx * s, FLOOR + ly * s, z + lz * s);
}

/** Our building: one floor under everything; along the back wall a row of rooms (the overseer's office, the data
 *  room, the mail room) parted by walls that run their whole depth and open onto the work floor; a runner along
 *  the lane across the work floor. Local coordinates: the group `g` sits at `origin`. */
function ourBuilding(g: THREE.Group, origin: THREE.Vector3) {
  const L = (x: number, z: number) => [x - origin.x, z - origin.z] as const;
  const w = OUR_X1 - OUR_X0, d = OUR_Z1 - OUR_Z0;
  const [cx, cz] = L((OUR_X0 + OUR_X1) / 2, (OUR_Z0 + OUR_Z1) / 2);
  const wall = WALL_MAT();
  const strip = new THREE.MeshStandardMaterial({ color: OURS, roughness: 0.85 });
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w, FLOOR, d), matte(tint(OURS, 0.9))), cx, FLOOR / 2, cz);
  // a darker edge along the front, like a threshold, and a fine line where the rooms open onto the work floor
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w, 0.05, 0.35), matte(tint(OURS, 0.6))), cx, FLOOR + 0.01, cz + d / 2 - 0.18);
  const [, hallZ] = L(0, ROOMS_Z1);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 0.6, 0.04, 0.22), matte(tint(OURS, 0.65))), cx, FLOOR + 0.01, hallZ);
  // the runner along the lane
  const [, laneZ] = L(0, LANE_Z);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 1.4, 0.03, 1.9), matte(tint(OURS, 0.78), 0.95)), cx + 0.7, FLOOR + 0.015, laneZ);
  // the back wall, our colour on top
  const back = cz - d / 2 + 0.35;
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 0.7, OUR_WALL_H, 0.24), wall), cx, FLOOR + OUR_WALL_H / 2, back);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(w - 0.6, 0.2, 0.36), strip), cx, FLOOR + OUR_WALL_H + 0.1, back);
  // the outer walls of the rooms, as deep as the rooms
  const roomsD = ROOMS_Z1 - OUR_Z0 - 0.35;
  for (const sx of [-1, 1]) {
    const x = cx + sx * (w / 2 - 0.47);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.24, OUR_WALL_H, roomsD), wall), x, FLOOR + OUR_WALL_H / 2, back + roomsD / 2 - 0.12);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.2, roomsD + 0.1), strip), x, FLOOR + OUR_WALL_H + 0.1, back + roomsD / 2 - 0.12);
  }
  // walls between the rooms, lower than the outer walls, a pillar where each meets the work floor
  const PH = 3.0;
  for (const wx of [ARCHIVE_RECT.x0, ARCHIVE_RECT.x1]) {
    const [x] = L(wx, 0);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.24, PH, roomsD), wall), x, FLOOR + PH / 2, back + roomsD / 2 - 0.12);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.16, roomsD + 0.05), strip), x, FLOOR + PH + 0.08, back + roomsD / 2 - 0.12);
    add(g, new THREE.Mesh(new THREE.BoxGeometry(0.5, PH + 0.3, 0.5), wall), x, FLOOR + (PH + 0.3) / 2, hallZ - 0.25);
  }
  // the mail room: a floor in the mail desk's colour and a wall of pigeonholes, some with a letter in them
  const [mx, mz] = L((MAIL_RECT.x0 + MAIL_RECT.x1) / 2, (MAIL_RECT.z0 + MAIL_RECT.z1) / 2);
  const mw = MAIL_RECT.x1 - MAIL_RECT.x0, md = MAIL_RECT.z1 - MAIL_RECT.z0;
  add(g, new THREE.Mesh(new THREE.BoxGeometry(mw - 0.9, 0.03, md - 1.0), matte(tint(MAIL, 0.86))), mx, FLOOR + 0.015, mz + 0.1);
  const white = matte(tint(MAIL, 0.72), 0.8), letter = matte(0xfbfaf6, 0.9), tag = matte(MAIL, 0.8);
  const PW = mw - 2.0, COLS = 6, ROWS = 4, CH = 0.62, PD = 0.55;
  const pz = back + 0.12 + PD / 2;
  for (let r = 0; r <= ROWS; r++) add(g, new THREE.Mesh(new THREE.BoxGeometry(PW, 0.06, PD), white), mx, FLOOR + 0.5 + r * CH, pz);
  for (let c = 0; c <= COLS; c++) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.06, ROWS * CH, PD), white), mx - PW / 2 + (c * PW) / COLS, FLOOR + 0.5 + (ROWS * CH) / 2, pz);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(PW, 0.5, PD), white), mx, FLOOR + 0.25, pz);
  const r = rng(5);
  for (let row = 0; row < ROWS; row++)
    for (let c = 0; c < COLS; c++) {
      if (r() < 0.45) continue;
      const m = add(g, new THREE.Mesh(new THREE.BoxGeometry(PW / COLS - 0.2, 0.03, PD * 0.7), r() < 0.2 ? tag : letter), mx - PW / 2 + ((c + 0.5) * PW) / COLS, FLOOR + 0.55 + row * CH, pz + 0.05);
      m.rotation.z = (r() - 0.5) * 0.15;
    }
  // plants: at the work floor's front corners
  for (const [px, pz2, k] of [[OUR_X0 + 1.2, OUR_Z1 - 1.2, 1.1], [OUR_X1 - 1.2, OUR_Z1 - 1.2, 0.9]]) {
    const [x, z] = L(px, pz2);
    pottedPlant(g, x, z, k);
  }
}

/* ---------- headquarters ---------- */

/** The desks: two staggered rows, the back row behind the lane and the front row in front of it, each front desk
 *  in the gap between two back desks. Filled in hiring order, back and front by turns, from the west; when there
 *  are more desks than fit, the rows close up. World coordinates. */
const DESK_BACK_Z = ROOMS_Z1 + 3.8, DESK_FRONT_Z = LANE_Z + 3.3;
const DESK_X0 = OUR_X0 + 4.5, DESK_X1 = OUR_X1 - 3;
const deskCols = (n: number) => Math.max(4, Math.ceil((n + 1) / 2));
function deskSeats(n: number): THREE.Vector3[] {
  const cols = deskCols(n), dx = (DESK_X1 - DESK_X0) / (cols - 1);
  const out: THREE.Vector3[] = [];
  for (let i = 0; i < n; i++) {
    const col = Math.floor(i / 2), front = i % 2 === 1;
    out.push(new THREE.Vector3(DESK_X0 + (col + (front ? 0.5 : 0)) * dx, 0, front ? DESK_FRONT_Z : DESK_BACK_Z));
  }
  return out;
}

function buildHQ(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const color = OURS;
  const shell = new THREE.Group();
  ourBuilding(shell, HQ);
  g.add(shell);
  let seats: THREE.Vector3[] = [];
  let cols = deskCols(0);
  let desks: { g: THREE.Group; born: number; key: string }[] = [];
  const site: Partial<Site> & { group: THREE.Group } = { group: g };

  const setDesks = (list: { color: string; vacant: boolean }[], now: number, instant: boolean) => {
    seats = deskSeats(list.length);
    cols = deskCols(list.length);
    list.forEach((d, i) => {
      const k = `${d.color}:${d.vacant}:${seats[i].x}:${seats[i].z}`;
      const cur = desks[i];
      if (cur && cur.key === k) return;
      if (cur) g.remove(cur.g);
      const dg = new THREE.Group();
      workstation(dg, 0, 0, d.vacant ? 0xc9c7c0 : d.color, d.vacant);
      dg.position.set(seats[i].x - HQ.x, 0, seats[i].z - HQ.z);
      g.add(dg);
      desks[i] = { g: dg, born: instant ? -100 : now, key: k };
    });
    for (const d of desks.slice(list.length)) g.remove(d.g);
    desks = desks.slice(0, list.length);
  };
  setDesks([], 0, true);

  return Object.assign(site, {
    color,
    rect: HQ_RECT,
    route: [],
    // 0..99: the desks, in hiring order; from 100: standing room along the front, in the gaps between the front
    // desks (in line with the back desks), so whoever walks there from the lane passes no desk
    slot: (i: number) => {
      if (i < 100 && seats[i]) return V(seats[i].x, seats[i].z, FLOOR + 0.5);
      const k = i < 100 ? i : i - 100;
      const per = cols * 2, row = Math.floor(k / per), j = k % per;
      const gap = DESK_X0 + Math.floor(j / 2) * ((DESK_X1 - DESK_X0) / (cols - 1));
      return V(gap + (j % 2 ? 1.1 : -1.1), OUR_Z1 - 2.6 + (row % 2) * 1.4 + Math.floor(row / 2) * 0.35);
    },
    lane: (p: THREE.Vector3) => V(p.x, LANE_Z),
    labelAt: V(OUR_X1 - 3.2, LANE_Z, FLOOR + 0.8), // at the work floor's door, on the runner
    mailAt: V(HQ.x, LANE_Z, 2.2),
    radius: 8,
    setDesks,
    tick: (t: number) => {
      for (const d of desks) d.g.scale.setScalar(Math.max(0.001, overshoot(clamp((t - d.born) / 0.55, 0, 1))));
    },
  });
}

/* ---------- the data room: a library along the back wall ---------- */

export interface Knowledge {
  files: number; // files the customer has given us
  read: number; // distinct files an agent has opened (read or loaded as a table)
  unseen?: number; // new or changed files nobody has opened yet
  drops: number; // deliveries of new data
  notes: number; // what the company has learned: memories and knowledge-base entries
}

/** Standing room in the data room, in front of the reading table, spaced so nobody overlaps (local to its centre). */
const ARCHIVE_STANDING = [[-2.0, 3.6], [2.2, 3.5], [-4.4, 3.0], [4.4, 3.1], [0, 4.8], [-3.4, 4.8], [3.4, 4.9], [-4.8, -0.8]];

/** The shelves fill with what has been read; unread paper waits on the reading table; new deliveries
    stand as taped boxes by the door. */
function buildArchive(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const c = "#2f6fde";
  const room = g;
  const W = ARCHIVE_RECT.x1 - ARCHIVE_RECT.x0, D = ARCHIVE_RECT.z1 - ARCHIVE_RECT.z0;
  const LEVELS = 4, LH = 1.0;
  add(room, new THREE.Mesh(new THREE.BoxGeometry(W - 0.9, 0.03, D - 1.4), matte(tint(c, 0.82))), 0, FLOOR + 0.015, 0.35); // its own floor tone
  const SPINES = ["#1e3a8a", "#2f6fde", "#93c5fd", "#f2b705", "#b45309", "#7f1d1d", "#0f766e", "#f5f0e6", "#e4572e", "#334155"].map((s) => matte(s, 0.75));
  const shelf = bookcase(room, -W / 2 + 0.8, W / 2 - 0.8, -D / 2 + 0.5, LEVELS, LH, SPINES, 7);
  { // a ladder leaning on the books
    const ladder = new THREE.Group();
    const wood = matte("#b45309", 0.7);
    for (const sx of [-0.35, 0.35]) add(ladder, new THREE.Mesh(new THREE.BoxGeometry(0.08, 4.2, 0.08), wood), sx, 2.1, 0);
    for (let k = 0; k < 9; k++) add(ladder, new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.06, 0.06), wood), 0, 0.35 + k * 0.45, 0);
    add(room, ladder, -W / 4, FLOOR, -D / 2 + 1.75).rotation.x = -0.22;
  }
  // the reading table in the middle of the room: paper and a lamp
  const white = matte(0xffffff, 0.8);
  const TABLE = { x: 0, z: 0.6 };
  add(g, new THREE.Mesh(new RoundedBoxGeometry(2.6, 0.1, 1.5, 2, 0.04), white), TABLE.x, FLOOR + 0.95, TABLE.z);
  for (const sx of [-1.1, 1.1]) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.9, 1.3), white), TABLE.x + sx, FLOOR + 0.45, TABLE.z);
  const unread = new THREE.Group();
  add(g, unread, TABLE.x - 0.3, FLOOR + 1.0, TABLE.z + 0.1);
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.7, 8), matte(0x2a2a2e)), TABLE.x + 0.9, FLOOR + 1.35, TABLE.z - 0.4);
  add(g, new THREE.Mesh(new THREE.ConeGeometry(0.32, 0.32, 24, 1, true), new THREE.MeshStandardMaterial({ color: 0xf2b705, emissive: 0xf2b705, emissiveIntensity: 0.35, roughness: 0.6, side: THREE.DoubleSide })), TABLE.x + 0.9, FLOOR + 1.75, TABLE.z - 0.4);
  const ARMCHAIRS = [V(-3.0, 1.0, FLOOR + 0.55), V(3.0, 1.0, FLOOR + 0.55)];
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
    shelf.fill(k.files ? clamp(k.read / k.files, 0, 1) : k.read ? 1 : 0);
    // the table: paper nobody has read yet
    const unreadShare = k.files ? clamp((k.files - k.read) / k.files, 0, 1) : 0;
    pile(unread, k.files > k.read ? Math.round(2 + unreadShare * 12) : 0, 11, c);
    // by the door: one taped box per few new or changed files
    const fresh = k.unseen != null ? Math.min(4, Math.ceil(k.unseen / 5)) : Math.min(4, k.drops);
    const newBox = !instant && lastDrops >= 0 && k.drops > lastDrops;
    boxes.clear();
    parcels = [];
    for (let i = 0; i < fresh; i++) {
      const b = add(boxes, parcel(), 3.9 + (i % 2) * 0.9, FLOOR + Math.floor(i / 2) * 0.62, -1.4 + (i % 2) * 0.5);
      b.rotation.y = 0.3 - i * 0.15;
      parcels.push({ m: b, born: newBox && i === fresh - 1 ? now : -100 });
    }
    lastDrops = k.drops;
  };
  return {
    group: g,
    color: c,
    rect: ARCHIVE_RECT,
    setKnowledge,
    tick: (t: number) => {
      for (const p of parcels) p.m.scale.setScalar(Math.max(0.001, overshoot(clamp((t - p.born) / 0.5, 0, 1))));
    },
    route: doorway(ARCHIVE.x),
    // the two armchairs first, then standing room in front of the table
    slot: (i) => {
      if (i < 2) return V(ARCHIVE.x + ARMCHAIRS[i].x, ARCHIVE.z + ARMCHAIRS[i].z, ARMCHAIRS[i].y);
      const [x, z] = ARCHIVE_STANDING[(i - 2) % ARCHIVE_STANDING.length];
      const ring = Math.floor((i - 2) / ARCHIVE_STANDING.length);
      return V(ARCHIVE.x + x, ARCHIVE.z + z + ring * 1.2);
    },
    labelAt: V(ARCHIVE.x, ARCHIVE_RECT.z0 + 0.6, FLOOR + LEVELS * LH + 1.0),
    mailAt: V(ARCHIVE.x, ARCHIVE.z, 2.4),
    radius: ARCHIVE_W / 2,
  };
}

/* ---------- the bench: one column, two rows of seats, the judges raised at the back ---------- */

const spread = (k: number, step: number) => (k % 2 ? 1 : -1) * Math.ceil(k / 2) * step;
const BENCH_FRONT = 7; // code checks on the front row before they take the back row's ends

/** No door and no road: nobody who is judged walks in (D-033). */
function buildBench(): Partial<Site> & { group: THREE.Group } {
  const g = new THREE.Group();
  const c = "#8a2846";
  const white = new THREE.MeshStandardMaterial({ color: 0xfbfaf7, roughness: 0.85, transparent: true });
  const cap = new THREE.MeshStandardMaterial({ color: new THREE.Color(c), roughness: 0.7, transparent: true });
  const TOP = BENCH_SKY.y, RISE = 1.1;
  const W = 19, ROW = 3.1, D = ROW * 2 + 0.6;
  const parts: THREE.Mesh[] = [];
  const put = (m: THREE.Mesh, x: number, y: number, z: number) => parts.push(add(g, m, x, y, z));
  // the column is the bench itself carried down to the ground: as wide and as deep as the seats it holds
  put(new THREE.Mesh(new THREE.BoxGeometry(W + 0.6, 0.5, D + 0.6), white), 0, 0.25, 0); // its foot
  put(new THREE.Mesh(new THREE.BoxGeometry(W, TOP - 0.5, D), white), 0, 0.5 + (TOP - 0.5) / 2, 0); // the column
  const groove = new THREE.MeshStandardMaterial({ color: 0xe6e3da, roughness: 0.9, transparent: true });
  for (let k = 1; k < 8; k++) put(new THREE.Mesh(new THREE.BoxGeometry(0.16, TOP - 1.6, 0.06), groove), -W / 2 + (k * W) / 8, 0.5 + (TOP - 0.5) / 2, D / 2 + 0.02); // fluting
  put(new THREE.Mesh(new THREE.BoxGeometry(W + 0.4, 0.35, D + 0.4), white), 0, TOP - 0.17, 0); // its capital
  put(new THREE.Mesh(new THREE.BoxGeometry(W - 0.4, RISE, ROW), white), 0, TOP + RISE / 2, -ROW / 2); // the raised back row
  put(new THREE.Mesh(new THREE.BoxGeometry(W + 0.45, 0.14, 0.2), cap), 0, TOP - 0.05, D / 2 + 0.22); // a trim in the bench's colour
  put(new THREE.Mesh(new THREE.BoxGeometry(W - 0.35, 0.14, 0.2), cap), 0, TOP + RISE - 0.05, 0.05);
  for (const m of parts) m.renderOrder = 10; // drawn after the mist, like the overseer
  // 0..99: the judges, on the back row from the middle out; from 100: the code checks, front row first,
  // then the back row's two ends
  const place = (i: number) => {
    if (i < 100) return { x: spread(i, 3.3), z: -ROW / 2, y: TOP + RISE };
    const k = i - 100;
    if (k < BENCH_FRONT) return { x: spread(k, 2.5), z: ROW / 2 + 0.1, y: TOP };
    const j = k - BENCH_FRONT;
    return { x: (j % 2 ? 1 : -1) * (6.2 + Math.floor(j / 2) * 2.4), z: -ROW / 2, y: TOP + RISE };
  };
  return {
    group: g,
    color: c,
    rect: null,
    route: [],
    slot: (i) => {
      const p = place(i);
      return V(BENCH.x + p.x, BENCH.z + p.z, p.y);
    },
    labelAt: V(BENCH.x, BENCH.z + D / 2 + 0.3, TOP * 0.6), // a plaque on the column's face, above our roofline
    mailAt: V(BENCH.x, BENCH.z, TOP + 2),
    radius: W / 2,
  };
}

/* ---------- a customer ---------- */

function buildCustomer(n: number): Partial<Site> & { group: THREE.Group } {
  const centre = customerSpot(n);
  const rect = customerRect(n);
  const color = CUSTOMER_COLORS[n % CUSTOMER_COLORS.length];
  const g = new THREE.Group();
  const { top } = campus(g, CUSTOMER_W, CUSTOMER_D, color, 3.4);
  const setStack = papersOf(g, CUSTOMER_W, CUSTOMER_D, 3, color, 21 + n); // what we hold on this customer
  const setPeople = staff(g, centre, color, { x: 0, perRow: 7, dx: 3.0, rowZ: [-4.2, -0.4, 3.4] });
  const yard = garden(g, centre, CUSTOMER_W, CUSTOMER_D, color);
  // visitors stand along the front of the floor, in front of the people's desks
  const front = (i: number) => V(centre.x - 1 + spread(i % 7, 2.4), rect.z1 - 1.6 + Math.floor(i / 7) * 1.3);
  return {
    group: g,
    color,
    rect,
    route: n === 0 ? [HQ_EAST, C_IN] : [HQ_EAST, C_IN, V(rect.x0 - 1, C_IN.z), V(rect.x0 - 1, rect.z1 - 1.6)],
    slot: front,
    labelAt: V(centre.x, rect.z0 + 0.6, top + 0.8),
    mailAt: V(centre.x, centre.z + 2, 2.2),
    radius: CUSTOMER_W / 2,
    setPeople,
    setAway: yard.setAway,
    setStack,
    // supply at risk shows on its label's badge only: the building itself stays calm
    setAlarm: () => undefined,
    tick: (t) => yard.tick(t),
  };
}

/* ---------- a supplier ---------- */

/** The way to a supplier: across the customer's floor, down the lane at the left of its grid, along the gap in
 *  front of its row, in at its front-left corner. */
function supplierRoute(n: number): THREE.Vector3[] {
  const rect = supplierRect(n);
  const walk = rect.z1 + GAP / 2 + 0.3;
  const firstAlley = SUP_X0 - GAP / 2;
  return [HQ_EAST, C_IN, C_OUT, V(firstAlley, C_OUT.z), V(firstAlley, walk), V(rect.x0 + 1.2, walk)];
}

function buildSupplier(n: number): Partial<Site> & { group: THREE.Group } {
  const centre = supplierSpot(n);
  const rect = supplierRect(n);
  const color = SUPPLIER_COLORS[n % SUPPLIER_COLORS.length];
  const g = new THREE.Group();
  const { top } = campus(g, SUPPLIER_W, SUPPLIER_D, color, 2.6);
  // its paperwork, on a bookcase along the back wall
  const setStack = papersOf(g, SUPPLIER_W, SUPPLIER_D, 2, color, 30 + n);
  const setPeople = staff(g, centre, color, { x: 0, perRow: 2, dx: 2.8, rowZ: [-0.9, 1.9] });
  const front = shutter(g, SUPPLIER_W, SUPPLIER_D, color);
  return {
    group: g,
    color,
    rect,
    setStack,
    setPeople,
    setClosed: front.setClosed,
    tick: front.tick,
    route: supplierRoute(n),
    slot: (i) => V(centre.x - 2.6 + (i % 3) * 2.6, rect.z1 - 0.8 + Math.floor(i / 3) * 1.2),
    labelAt: V(centre.x, rect.z0 + 0.6, top + 0.8),
    mailAt: V(centre.x, centre.z, 2),
    radius: SUPPLIER_W / 2 + 1,
  };
}

/* ---------- roads ---------- */

const roadMat = new THREE.MeshStandardMaterial({ color: 0xdedad0, roughness: 1 });

/** A path from a to b that can unroll: scale.x of the returned group runs 0..1. */
export function tapeRoad(a: THREE.Vector3, b: THREE.Vector3, width = 1.1): THREE.Group {
  const g = new THREE.Group();
  const len = Math.hypot(b.x - a.x, b.z - a.z);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(len + width, width).translate(len / 2, 0, 0), roadMat);
  m.rotation.x = -Math.PI / 2;
  m.receiveShadow = true;
  g.add(m);
  g.position.set(a.x, 0.02, a.z);
  g.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x);
  return g;
}

/** A road along a route: one straight tape per leg. Unroll it with setRoad. */
function roadAlong(pts: THREE.Vector3[]): THREE.Group {
  const g = new THREE.Group();
  for (let i = 1; i < pts.length; i++) if (pts[i].distanceTo(pts[i - 1]) > 0.01) g.add(tapeRoad(pts[i - 1], pts[i]));
  return g;
}

/** Unroll (0..1) a road built by roadAlong or tapeRoad. */
export function setRoad(road: THREE.Group, k: number) {
  const legs = road.children.filter((c) => (c as THREE.Group).isGroup);
  if (!legs.length) road.scale.x = k;
  else for (const leg of legs) leg.scale.x = k;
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
    part = buildArchive(); // a wing of the office: no road between them
  } else if (kind === "jury") {
    centre = BENCH.clone();
    part = buildBench();
  } else if (kind === "customer") {
    centre = customerSpot(indexOfKind);
    part = buildCustomer(indexOfKind);
    road = roadAlong(part.route!);
  } else {
    centre = supplierSpot(indexOfKind);
    part = buildSupplier(indexOfKind);
    road = roadAlong(part.route!.slice(2)); // from the customer's far side on
  }
  part.group.position.set(centre.x, 0, centre.z);
  const site: Site = {
    id,
    kind,
    color: "#9aa3ad",
    centre: centre.setY(0),
    rect: null,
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
  // the office's floor changes with its head count: read it live
  if (kind === "hq") Object.defineProperty(site, "rect", { get: () => part.rect, enumerable: true });
  return site;
}

/** The fixed furniture: nothing beyond the roads each place brings. */
export function buildJunction(): THREE.Group {
  return new THREE.Group();
}

export function roadSlot(i: number): THREE.Vector3 {
  const a = -0.6 + i * 1.15;
  return V(JUNCTION.x + Math.sin(a) * 1.4, JUNCTION.z + Math.cos(a) * 1.5);
}

/** The overseer sits at her desk; anyone else called up takes a visitor's chair, then stands in front. */
export function skySlot(i: number): THREE.Vector3 {
  if (i === 0) return VERA.at.clone();
  if (i <= SUITE_VISITORS.length) {
    const [x, z] = SUITE_VISITORS[i - 1];
    return new THREE.Vector3(SUITE.x + x, SUITE_FLOOR + 0.55, SUITE.z + z);
  }
  const k = i - SUITE_VISITORS.length - 1;
  return new THREE.Vector3(SUITE.x + (k % 2 ? 1 : -1) * (1.5 + Math.floor(k / 2) * 2.4), SUITE_FLOOR, SUITE.z + 4.0);
}

/** Two armchairs in front of her desk, turned to it (local to the suite's centre). */
const SUITE_VISITORS = [[-2.4, 2.0], [2.4, 2.0]];

/** The overseer's office, the first room of our building: white stone and brass, a window at the back,
 *  a broad desk with her high-backed chair, a rug, two armchairs for whoever she calls in, plants in the corners. */
export function buildSuite(): THREE.Group {
  const g = new THREE.Group();
  const W = SUITE_W, D = SUITE_D;
  const stone = new THREE.MeshStandardMaterial({ color: 0xf7f6f2, roughness: 0.3, metalness: 0.05 });
  const brass = new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.3, metalness: 0.75 });
  const wood = new THREE.MeshStandardMaterial({ color: 0x4a3122, roughness: 0.45 });
  const leather = new THREE.MeshStandardMaterial({ color: 0x141416, roughness: 0.4 });
  const night = new THREE.MeshStandardMaterial({ color: 0x23345a, roughness: 0.2, metalness: 0.2, emissive: 0x0f1c3a, emissiveIntensity: 0.4 });
  // a room of our building (its floor and walls come with the office): a stone inset, a tall window onto the
  // night in the back wall, brass along its frame
  add(g, new THREE.Mesh(new THREE.BoxGeometry(W - 1.4, 0.04, D - 1.6), stone), 0, FLOOR + 0.02, 0.2);
  const back = -D / 2 + 0.35, WH = 3.4;
  add(g, new THREE.Mesh(new THREE.BoxGeometry(W * 0.56, WH * 0.6, 0.06), night), 0, FLOOR + WH * 0.52, back + 0.15);
  for (let k = -2; k <= 2; k++) add(g, new THREE.Mesh(new THREE.BoxGeometry(0.07, WH * 0.6, 0.08), brass), (k * W * 0.56) / 4, FLOOR + WH * 0.52, back + 0.18);
  for (const y of [0.22, 0.82]) add(g, new THREE.Mesh(new THREE.BoxGeometry(W * 0.56 + 0.1, 0.07, 0.08), brass), 0, FLOOR + WH * y, back + 0.18);
  // a rug in our company's violet, its border a shade deeper
  add(g, new THREE.Mesh(new THREE.BoxGeometry(8.4, 0.03, 6.0), matte(shade(OURS, 0.3), 0.9)), 0, SUITE_FLOOR + 0.01, 0.6);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(8.0, 0.04, 5.6), matte(OURS, 0.9)), 0, SUITE_FLOOR + 0.02, 0.6);
  // her chair: a high back in black leather, brass on top
  const cz = VERA.at.z - SUITE.z - 0.75;
  add(g, new THREE.Mesh(new RoundedBoxGeometry(2.2, 0.35, 1.8, 3, 0.12), leather), 0, SUITE_FLOOR + 0.6, cz + 0.6);
  add(g, new THREE.Mesh(new RoundedBoxGeometry(2.3, 3.0, 0.35, 3, 0.14), leather), 0, SUITE_FLOOR + 1.9, cz - 0.3);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.1, 0.38), brass), 0, SUITE_FLOOR + 3.42, cz - 0.3);
  // the desk: dark wood, a brass edge, a lamp, a screen turned to her, a folder
  const dz = VERA.at.z - SUITE.z + 1.9;
  add(g, new THREE.Mesh(new RoundedBoxGeometry(5.2, 0.16, 1.9, 2, 0.05), wood), 0, SUITE_FLOOR + 1.12, dz);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(5.24, 0.05, 0.06), brass), 0, SUITE_FLOOR + 1.06, dz + 0.96);
  for (const sx of [-1, 1]) add(g, new THREE.Mesh(new THREE.BoxGeometry(1.2, 1.04, 1.7), wood), sx * 1.9, SUITE_FLOOR + 0.52, dz);
  add(g, new THREE.Mesh(new THREE.BoxGeometry(2.6, 0.9, 0.08), wood), 0, SUITE_FLOOR + 0.6, dz + 0.8); // modesty panel
  add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.8, 8), brass), 2.0, SUITE_FLOOR + 1.6, dz - 0.3);
  add(g, new THREE.Mesh(new THREE.ConeGeometry(0.34, 0.34, 24, 1, true), new THREE.MeshStandardMaterial({ color: 0x1d6b4a, emissive: 0xf2d27a, emissiveIntensity: 0.25, roughness: 0.5, side: THREE.DoubleSide })), 2.0, SUITE_FLOOR + 2.05, dz - 0.3);
  const screen = add(g, new THREE.Mesh(new RoundedBoxGeometry(1.1, 0.7, 0.06, 2, 0.03), leather), -1.5, SUITE_FLOOR + 1.6, dz - 0.2);
  screen.rotation.y = 0.35;
  add(g, new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.04, 0.9), matte(0xfbfaf6, 0.9)), 0.4, SUITE_FLOOR + 1.22, dz + 0.1).rotation.y = -0.2;
  // two armchairs for visitors, turned to the desk
  for (const [x, z] of SUITE_VISITORS) {
    const ch = new THREE.Group();
    const m = matte(0xefe6d2, 0.7);
    add(ch, new THREE.Mesh(new RoundedBoxGeometry(1.4, 0.5, 1.3, 3, 0.18), m), 0, 0.28, 0);
    add(ch, new THREE.Mesh(new RoundedBoxGeometry(1.4, 1.1, 0.32, 3, 0.14), m), 0, 0.75, 0.52);
    for (const ax of [-0.62, 0.62]) add(ch, new THREE.Mesh(new RoundedBoxGeometry(0.24, 0.62, 1.3, 2, 0.1), m), ax, 0.6, 0);
    add(g, ch, x, SUITE_FLOOR, z).rotation.y = x < 0 ? Math.PI - 0.5 : Math.PI + 0.5;
  }
  // plants in brass pots in the back corners
  for (const sx of [-1, 1]) {
    const x = sx * (W / 2 - 1.1), z = back + 1.0;
    add(g, new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.35, 0.8, 20), brass), x, SUITE_FLOOR + 0.4, z);
    const leaf = matte(0x2f7d4f, 0.8);
    for (const [lx, ly, lz, r] of [[0, 1.3, 0, 0.6], [0.3, 1.8, 0.1, 0.45], [-0.25, 1.9, -0.1, 0.4], [0.05, 2.3, 0.05, 0.32]])
      add(g, new THREE.Mesh(new THREE.SphereGeometry(r, 16, 12), leaf), x + lx, SUITE_FLOOR + ly, z + lz);
  }
  g.position.set(SUITE.x, 0, SUITE.z);
  return g;
}

/** The way from one place to another: out to the shared trunk, then in. */
export function routeBetween(a: THREE.Vector3[], b: THREE.Vector3[]): THREE.Vector3[] {
  let k = 0;
  while (k < a.length && k < b.length && a[k].equals(b[k])) k++;
  const up = a.slice(k).reverse();
  const pivot = k > 0 ? [a[k - 1]] : a.length && b.length ? [HUB] : [];
  return [...up, ...pivot, ...b.slice(k)];
}
