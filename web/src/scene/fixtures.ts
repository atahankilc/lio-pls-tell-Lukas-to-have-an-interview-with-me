/* Fixtures: things in the world that show background work the agents do not do by walking about.

   The post office every outgoing mail passes, with the tray of drafts held for a person and the box of decision
   requests waiting for their batch; a rulebook on the desk of each person who decides; the vault with what is at
   risk, claimed and recovered; a ship for each late order already on its way; the lamp on the jury's bench.

   Each is a plain three.js group with setters fed from the world state or the API, and a tick for its motion.
   Nothing here knows a particular customer, supplier, person or amount. */
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { clamp, easeOut, lerp, matte, overshoot } from "./kit";
import { FLOOR, POST_DOOR, SUITE_RECT, tint } from "./places";

function put<T extends THREE.Object3D>(g: THREE.Object3D, m: T, x: number, y: number, z: number): T {
  m.position.set(x, y, z);
  m.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh) mesh.castShadow = mesh.receiveShadow = true;
  });
  g.add(m);
  return m;
}

const MAIL = "#e4572e"; // the mail desk's colour
const OURS = "#7b61ff";
const WHITE = 0xfbfaf7;

/* ---------- the post office ---------- */

/** At the front of our office, beside the mail desk's clerk, toward the customer. */
const POST_AT = new THREE.Vector3(POST_DOOR.x + 2.3, 0, POST_DOOR.z + 0.3);

export class PostOffice {
  group = new THREE.Group();
  private tray: THREE.Mesh[] = [];
  private boxLetters: THREE.Mesh[] = [];
  private stampBlock: THREE.Group;
  private markMat: THREE.MeshStandardMaterial;
  private stampAt = -100;
  private held = 0;
  private boxed = 0;
  private pulseTray = -100;
  private pulseBox = -100;
  private trayGroup = new THREE.Group();
  private boxGroup = new THREE.Group();
  /** The book of lessons the company took from your decisions on its drafts. */
  book: Book;

  constructor() {
    const g = this.group;
    const white = matte(WHITE, 0.8);
    const band = matte(MAIL, 0.7);
    // the counter: white, a band in the mail desk's colour along its front
    put(g, new THREE.Mesh(new RoundedBoxGeometry(2.8, 1.05, 1.0, 2, 0.08), white), 0, FLOOR + 0.52, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(2.82, 0.16, 1.02), band), 0, FLOOR + 0.86, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(2.9, 0.06, 1.1), white), 0, FLOOR + 1.08, 0);
    // the held tray on the left of the counter: a shallow tray; one envelope per draft waiting for a person
    const tg = this.trayGroup;
    put(tg, new THREE.Mesh(new THREE.BoxGeometry(0.95, 0.08, 0.72), matte(0xd9d5cb, 0.8)), 0, 0, 0);
    for (const sx of [-1, 1]) put(tg, new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.16, 0.72), matte(0xd9d5cb, 0.8)), sx * 0.47, 0.06, 0);
    const envGeo = new THREE.BoxGeometry(0.78, 0.035, 0.52);
    for (let i = 0; i < 14; i++) {
      const e = put(tg, new THREE.Mesh(envGeo, matte(i % 2 ? 0xffffff : 0xf7f3ea, 0.85)), (i % 3 - 1) * 0.02, 0.07 + i * 0.04, ((i * 7) % 5 - 2) * 0.012);
      e.rotation.y = ((i * 13) % 7 - 3) * 0.03;
      e.visible = false;
      this.tray.push(e);
    }
    tg.position.set(-0.85, FLOOR + 1.12, 0.05);
    g.add(tg);
    // the stamp: a wooden handle on a rubber block, at the middle of the counter; its mark shows the verdict
    this.stampBlock = new THREE.Group();
    put(this.stampBlock, new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.11, 0.42, 12), matte(0x8a5a35, 0.6)), 0, 0.36, 0);
    put(this.stampBlock, new THREE.Mesh(new THREE.SphereGeometry(0.14, 14, 10), matte(0x8a5a35, 0.6)), 0, 0.6, 0);
    put(this.stampBlock, new THREE.Mesh(new THREE.BoxGeometry(0.36, 0.1, 0.36), matte(0x2a2a2e, 0.6)), 0, 0.1, 0);
    this.stampBlock.position.set(0.15, FLOOR + 1.11, -0.1);
    g.add(this.stampBlock);
    this.markMat = new THREE.MeshStandardMaterial({ color: 0x1f9d6b, roughness: 0.6, transparent: true, opacity: 0 });
    put(g, new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.26, 0.012, 24), this.markMat), 0.15, FLOOR + 1.12, 0.22);
    // the decision box: a post box in our colour; letters wait inside for the next batch to their decider
    const bg = this.boxGroup;
    const box = matte(OURS, 0.6);
    put(bg, new THREE.Mesh(new RoundedBoxGeometry(0.9, 1.5, 0.8, 3, 0.12), box), 0, FLOOR + 0.75, 0);
    put(bg, new THREE.Mesh(new RoundedBoxGeometry(1.0, 0.18, 0.9, 2, 0.06), matte(tint(OURS, 0.25), 0.6)), 0, FLOOR + 1.56, 0);
    put(bg, new THREE.Mesh(new THREE.BoxGeometry(0.56, 0.06, 0.04), matte(0x1c1b18, 0.5)), 0, FLOOR + 1.22, 0.41); // the slot
    const peekGeo = new THREE.BoxGeometry(0.5, 0.3, 0.02);
    for (let i = 0; i < 6; i++) {
      const l = put(bg, new THREE.Mesh(peekGeo, matte(0xffffff, 0.85)), (i - 2.5) * 0.06, FLOOR + 1.36, 0.36 - i * 0.012);
      l.rotation.x = -0.12;
      l.visible = false;
      this.boxLetters.push(l);
    }
    bg.position.set(2.05, 0, -0.15);
    g.add(bg);
    // the lessons book stands at the counter's right end
    this.book = new Book("#1c1b18");
    this.book.group.position.set(1.05, FLOOR + 1.11, 0.1);
    this.book.group.rotation.y = -0.4;
    g.add(this.book.group);
    g.position.copy(POST_AT);
  }

  /** Drafts held for a person's approval. */
  setHeld(n: number, now: number) {
    if (n > this.held) this.pulseTray = now;
    this.held = n;
    this.tray.forEach((e, i) => (e.visible = i < n));
  }

  /** Decision requests waiting in the box for their batch. */
  setBoxed(n: number, now: number) {
    if (n !== this.boxed) this.pulseBox = now;
    this.boxed = n;
    this.boxLetters.forEach((l, i) => (l.visible = i < n));
  }

  /** The checker's verdict on one mail: the stamp comes down, its mark green or red. */
  stamp(pass: boolean, now: number) {
    this.stampAt = now;
    this.markMat.color.set(pass ? 0x1f9d6b : 0xf0532d);
  }

  /** Where an envelope lands to be stamped, where held drafts wait, where the decision box's slot is (world). */
  counterAt(out: THREE.Vector3) {
    return out.set(POST_AT.x + 0.15, FLOOR + 1.6, POST_AT.z + 0.1);
  }
  trayAt(out: THREE.Vector3) {
    return out.set(POST_AT.x - 0.85, FLOOR + 1.4, POST_AT.z + 0.05);
  }
  boxAt(out: THREE.Vector3) {
    return out.set(POST_AT.x + 2.05, FLOOR + 1.6, POST_AT.z + 0.2);
  }
  labelAt(out: THREE.Vector3) {
    return out.set(POST_AT.x + 4.6, FLOOR + 1.4, POST_AT.z + 0.6);
  }

  tick(now: number) {
    const k = clamp((now - this.stampAt) / 0.6, 0, 1);
    // down fast, up slower
    const dip = k < 0.25 ? easeOut(k / 0.25) : 1 - easeOut((k - 0.25) / 0.75);
    this.stampBlock.position.y = FLOOR + 1.11 + 0.32 * (1 - dip);
    this.markMat.opacity = k > 0.2 ? clamp(1 - (now - this.stampAt - 0.2) / 3, 0, 0.95) : 0;
    const tp = clamp((now - this.pulseTray) / 0.45, 0, 1);
    this.trayGroup.scale.setScalar(tp < 1 ? 1 + 0.12 * Math.sin(tp * Math.PI) : 1);
    const bp = clamp((now - this.pulseBox) / 0.45, 0, 1);
    this.boxGroup.scale.setScalar(bp < 1 ? 1 + 0.08 * Math.sin(bp * Math.PI) : 1);
    this.book.tick(now);
  }
}

/* ---------- a rulebook ---------- */

/** A book that thickens with every rule it holds; it opens a little when one is added. */
export class Book {
  group = new THREE.Group();
  private pages: THREE.Mesh;
  private cover: THREE.Mesh;
  private count = 0;
  private born = -100;
  private shown = 0;

  constructor(color: string) {
    const g = this.group;
    const coverMat = matte(color, 0.6);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.035, 0.82), coverMat), 0, 0.018, 0);
    this.pages = put(g, new THREE.Mesh(new THREE.BoxGeometry(0.56, 1, 0.76), matte(0xfbfaf3, 0.9)), 0.01, 0.04, 0);
    this.cover = put(g, new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.035, 0.82).translate(0.31, 0, 0), coverMat), -0.31, 0.06, 0);
    this.setCount(0, 0);
  }

  get rules() {
    return this.count;
  }

  setCount(n: number, now: number) {
    if (n > this.count) this.born = now;
    this.count = Math.max(0, n);
  }

  tick(now: number) {
    // thickness follows the count, softly: a page for each rule, capped so a long book stays a book
    const want = 0.03 + Math.min(this.count, 40) * 0.009;
    this.shown = lerp(this.shown, want, 0.12);
    this.pages.scale.y = this.shown;
    this.pages.position.y = 0.035 + this.shown / 2;
    this.cover.position.y = 0.05 + this.shown;
    // a new rule: the cover lifts and falls back
    const k = clamp((now - this.born) / 1.2, 0, 1);
    this.cover.rotation.z = k < 1 ? -Math.sin(k * Math.PI) * 1.1 : 0;
    this.group.visible = this.count > 0;
  }
}

/* ---------- the vault ---------- */

export type MoneyByState = { at_risk: Record<string, number>; claimed: Record<string, number>; recovered: Record<string, number>; cases?: Record<string, number> };

/** In the overseer's office, in its front corner: three open compartments, each with one stack per currency. */
const VAULT_AT = new THREE.Vector3(SUITE_RECT.x0 + 1.9 + 1.5, 0, SUITE_RECT.z1 - 2.4);
const COMPARTMENTS: { key: "at_risk" | "claimed" | "recovered"; color: string }[] = [
  { key: "at_risk", color: "#f0532d" },
  { key: "claimed", color: "#e9b213" },
  { key: "recovered", color: "#1f9d6b" },
];

export class Vault {
  group = new THREE.Group();
  private stacks: THREE.Group[] = [];
  private key = "";
  private born = -100;

  constructor() {
    const g = this.group;
    const steel = new THREE.MeshStandardMaterial({ color: 0x3a3d44, roughness: 0.35, metalness: 0.55 });
    const brass = new THREE.MeshStandardMaterial({ color: 0xc9a227, roughness: 0.3, metalness: 0.75 });
    const W = 3.3, H = 1.7, D = 1.0;
    // the body, open at the front, split into three by two walls
    put(g, new THREE.Mesh(new THREE.BoxGeometry(W, 0.14, D), steel), 0, FLOOR + 0.07, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(W, 0.14, D), steel), 0, FLOOR + H - 0.07, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(W, H, 0.1), steel), 0, FLOOR + H / 2, -D / 2 + 0.05);
    for (const x of [-W / 2 + 0.06, -W / 6, W / 6, W / 2 - 0.06]) put(g, new THREE.Mesh(new THREE.BoxGeometry(0.12, H, D), steel), x, FLOOR + H / 2, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(W + 0.08, 0.06, 0.06), brass), 0, FLOOR + H, D / 2);
    // each compartment's floor in its own colour, so an empty one still reads as there and empty
    COMPARTMENTS.forEach((c, i) => {
      const x = (i - 1) * (W / 3);
      put(g, new THREE.Mesh(new THREE.BoxGeometry(W / 3 - 0.2, 0.03, D - 0.2), matte(tint(c.color, 0.55), 0.8)), x, FLOOR + 0.155, 0.04);
      put(g, new THREE.Mesh(new THREE.BoxGeometry(W / 3 - 0.2, 0.1, 0.04), matte(c.color, 0.6)), x, FLOOR + H - 0.2, D / 2 - 0.02);
      const s = new THREE.Group();
      s.position.set(x, FLOOR + 0.17, 0.05);
      g.add(s);
      this.stacks.push(s);
    });
    g.position.copy(VAULT_AT);
  }

  labelAt(out: THREE.Vector3) {
    return out.set(VAULT_AT.x, FLOOR + 2.6, VAULT_AT.z);
  }

  /** One stack of coins per currency held in a compartment. Heights never compare currencies: every stack in a
   *  compartment has the same height, and a compartment with nothing in it stays empty. */
  setMoney(m: MoneyByState | null, now: number) {
    const key = JSON.stringify(m ? [Object.keys(m.at_risk ?? {}), Object.keys(m.claimed ?? {}), Object.keys(m.recovered ?? {})] : null);
    if (key === this.key) return;
    this.key = key;
    this.born = now;
    COMPARTMENTS.forEach((c, i) => {
      const s = this.stacks[i];
      s.clear();
      const currencies = Object.keys((m && m[c.key]) || {}).filter((k) => (m![c.key][k] ?? 0) > 0);
      const n = currencies.length;
      currencies.forEach((_cur, j) => {
        const x = n === 1 ? 0 : (j - (n - 1) / 2) * 0.24;
        const coin = matte(c.key === "at_risk" ? 0xd8b04a : 0xe9c45a, 0.35);
        for (let h = 0; h < 6; h++) put(s, new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.06, 16), coin), x, 0.04 + h * 0.065, (j % 2) * 0.12 - 0.06);
      });
    });
  }

  tick(now: number) {
    const k = clamp((now - this.born) / 0.6, 0, 1);
    for (const s of this.stacks) s.scale.y = Math.max(0.001, k < 1 ? overshoot(k) : 1);
  }
}

/* ---------- a ship ---------- */

/** One late order whose goods have left the supplier: a small freighter in the supplier's colour on the way in. */
export class Ship {
  group = new THREE.Group();
  progress = 0;
  shown = -1;
  path: THREE.Vector3[] = [];
  lane = 0;
  born = -100;
  leaving = -1;

  constructor(color: string) {
    const g = this.group;
    const hull = matte(0x2a2f3a, 0.5);
    put(g, new THREE.Mesh(new RoundedBoxGeometry(2.2, 0.5, 0.9, 2, 0.16), hull), 0, 0.35, 0);
    put(g, new THREE.Mesh(new THREE.ConeGeometry(0.45, 0.8, 4).rotateZ(-Math.PI / 2).rotateX(Math.PI / 4), hull), 1.35, 0.35, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(2.3, 0.08, 0.95), matte(0xf0532d, 0.6)), 0.05, 0.16, 0); // waterline
    const box = matte(color, 0.6);
    for (let i = 0; i < 3; i++) put(g, new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.36, 0.7), box), -0.55 + i * 0.52, 0.8, 0);
    put(g, new THREE.Mesh(new THREE.BoxGeometry(0.4, 0.6, 0.6), matte(WHITE, 0.8)), -0.95, 0.9, 0); // the bridge
    g.scale.setScalar(0.9);
  }

  /** Where it is along its path, 0 at the supplier, 1 at the customer's door. */
  private at(k: number, out: THREE.Vector3) {
    const pts = this.path;
    if (pts.length < 2) return out.copy(pts[0] ?? new THREE.Vector3());
    let total = 0;
    for (let i = 1; i < pts.length; i++) total += pts[i].distanceTo(pts[i - 1]);
    let left = clamp(k, 0, 1) * total;
    for (let i = 1; i < pts.length; i++) {
      const d = pts[i].distanceTo(pts[i - 1]);
      if (left <= d || i === pts.length - 1) {
        out.copy(pts[i - 1]).lerp(pts[i], d ? clamp(left / d, 0, 1) : 1);
        // face along the leg
        this.group.rotation.y = -Math.atan2(pts[i].z - pts[i - 1].z, pts[i].x - pts[i - 1].x);
        return out;
      }
      left -= d;
    }
    return out;
  }

  labelAt(out: THREE.Vector3) {
    return out.copy(this.group.position).setY(2.2);
  }

  tick(now: number) {
    this.shown = this.shown < 0 ? this.progress : lerp(this.shown, this.progress, 0.04);
    const p = this.at(this.shown, new THREE.Vector3());
    p.z += this.lane * 1.1;
    this.group.position.set(p.x, 0.05 + Math.sin(now * 1.6 + this.lane) * 0.05, p.z);
    const grow = clamp((now - this.born) / 0.5, 0, 1);
    const shrink = this.leaving >= 0 ? clamp(1 - (now - this.leaving) / 0.5, 0, 1) : 1;
    this.group.scale.setScalar(0.9 * Math.max(0.001, easeOut(grow) * shrink));
  }

  get gone() {
    return this.leaving >= 0 && this.group.scale.x < 0.01;
  }
}

/* ---------- the jury's alarm lamp ---------- */

/** A lamp on the bench, dark while every judge behaves; it glows and pulses while an alarm is set. */
export class Lamp {
  group = new THREE.Group();
  private bulbMat: THREE.MeshStandardMaterial;
  private light: THREE.PointLight;
  on = false;

  constructor() {
    const g = this.group;
    const dark = matte(0x2a2a2e, 0.5);
    put(g, new THREE.Mesh(new THREE.CylinderGeometry(0.32, 0.4, 0.3, 18), dark), 0, 0.15, 0);
    this.bulbMat = new THREE.MeshStandardMaterial({ color: 0x8a8a8a, emissive: 0xf0532d, emissiveIntensity: 0, roughness: 0.3, transparent: true, opacity: 0.95 });
    put(g, new THREE.Mesh(new THREE.SphereGeometry(0.34, 20, 14, 0, Math.PI * 2, 0, Math.PI / 2), this.bulbMat), 0, 0.3, 0);
    this.light = new THREE.PointLight(0xf0532d, 0, 9, 2);
    this.light.position.y = 0.7;
    g.add(this.light);
    g.traverse((o) => ((o as THREE.Mesh).renderOrder = 11));
  }

  tick(t: number) {
    const pulse = this.on ? 0.55 + 0.45 * Math.sin(t * 4.2) : 0;
    this.bulbMat.emissiveIntensity = this.on ? 0.8 + pulse * 1.4 : 0;
    this.bulbMat.color.set(this.on ? 0xf0532d : 0x8a8a8a);
    this.light.intensity = this.on ? 6 + pulse * 10 : 0;
  }
}
