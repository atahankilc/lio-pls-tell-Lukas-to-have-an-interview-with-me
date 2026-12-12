/* An agent: a small round white body, two upright eyes, one accessory that says what it does.

   Built in a unit-radius space and scaled by tier. It walks in little hops, looks around
   when idle, blinks, turns to whoever it talks to, and shows three dots while it thinks. */
import * as THREE from "three";
import { C, ROLE_COLORS, Spring, clamp, hash, matte, rand } from "./kit";

export const BODY_R = 0.8; // world radius of a mid-tier agent
const WALK_SPEED = 5.2;
const FLY_SPEED = 7.5;

const ACCESSORIES = ["halo", "glasses", "monocle", "headset", "cap", "hardhat", "tophat", "bowtie", "antenna", "crown", "visor", "beret", "scarf"] as const;
type Accessory = (typeof ACCESSORIES)[number];
const GENERIC: Accessory[] = ["cap", "glasses", "headset", "bowtie", "antenna", "beret", "visor", "scarf", "tophat"];
const BY_ROLE: [RegExp, Accessory][] = [
  [/ceo|chief|founder|exec/, "halo"],
  [/contract|legal|law|compliance/, "monocle"],
  [/analy|data|research/, "glasses"],
  [/relation|account|customer|support|mail/, "headset"],
  [/chas|deliver|logist|expedit|courier/, "cap"],
  [/scout|sourc|explor/, "visor"],
  [/sales|pricing|business/, "bowtie"],
  [/eval|qa|quality|test|audit/, "antenna"],
  [/hr|people|talent/, "scarf"],
  [/engineer|build|ops/, "hardhat"],
];

export function resolveLook(role: string, accessory: string | null, color: string | null): { accessory: Accessory; color: string } {
  const key = (role || "agent").toLowerCase();
  let acc: Accessory | undefined;
  const asked = (accessory || "").toLowerCase().replace(/[\s_-]+/g, "");
  if (asked) acc = ACCESSORIES.find((a) => a === asked) ?? GENERIC[hash(asked) % GENERIC.length];
  if (!acc) acc = BY_ROLE.find(([re]) => re.test(key))?.[1] ?? GENERIC[hash(key) % GENERIC.length];
  const ok = color && /^#[0-9a-f]{3,8}$/i.test(color);
  return { accessory: acc, color: ok ? color! : ROLE_COLORS[hash(key) % ROLE_COLORS.length] };
}

const SEG = 40;
const bodyGeo = new THREE.SphereGeometry(1, 48, 36);
const eyeGeo = new THREE.CapsuleGeometry(0.085, 0.2, 6, 16);
const dotGeo = new THREE.SphereGeometry(0.11, 16, 12);
const bodyMat = matte(C.body, 0.86);
const inkMat = matte(C.ink, 0.6);
const dotMat = matte(C.ink, 0.6);

function mesh(geo: THREE.BufferGeometry, mat: THREE.Material): THREE.Mesh {
  const m = new THREE.Mesh(geo, mat);
  m.castShadow = true;
  return m;
}

/** A point on the unit body, from its sideways and upward position on the face. */
function onFace(x: number, y: number, out = 1): THREE.Vector3 {
  return new THREE.Vector3(x, y, Math.sqrt(Math.max(0, 1 - x * x - y * y))).multiplyScalar(out);
}

function buildAccessory(kind: Accessory, color: string): { group: THREE.Group; float: boolean } {
  const g = new THREE.Group();
  const col = matte(color, 0.7);
  const dark = matte(C.ink, 0.6);
  let float = false;
  switch (kind) {
    case "halo": {
      const m = new THREE.MeshStandardMaterial({ color, roughness: 0.4, emissive: color, emissiveIntensity: 0.55 });
      const ring = mesh(new THREE.TorusGeometry(0.62, 0.075, 12, SEG), m);
      ring.rotation.x = Math.PI / 2;
      ring.position.y = 1.42;
      g.add(ring);
      float = true;
      break;
    }
    case "glasses": {
      for (const x of [-0.3, 0.3]) {
        const n = onFace(x, 0.02);
        const rim = mesh(new THREE.TorusGeometry(0.22, 0.035, 10, 28), col);
        rim.position.copy(n).multiplyScalar(1.02);
        rim.lookAt(n.clone().multiplyScalar(3));
        g.add(rim);
      }
      const bridge = mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.2, 8), col);
      bridge.rotation.z = Math.PI / 2;
      bridge.position.set(0, 0.04, 1.0);
      g.add(bridge);
      break;
    }
    case "monocle": {
      const n = onFace(0.3, 0.02);
      const rim = mesh(new THREE.TorusGeometry(0.25, 0.04, 10, 28), col);
      rim.position.copy(n).multiplyScalar(1.03);
      rim.lookAt(n.clone().multiplyScalar(3));
      g.add(rim);
      const pts = [onFace(0.52, -0.1, 1.02), onFace(0.66, -0.45, 1.04), onFace(0.5, -0.72, 1.02)];
      const chain = mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 16, 0.016, 6), col);
      g.add(chain);
      break;
    }
    case "headset": {
      const band = mesh(new THREE.TorusGeometry(1.03, 0.055, 10, SEG, Math.PI), dark);
      g.add(band);
      for (const s of [-1, 1]) {
        const cup = mesh(new THREE.CylinderGeometry(0.24, 0.24, 0.16, 24), col);
        cup.rotation.z = Math.PI / 2;
        cup.position.set(s * 1.04, -0.02, 0);
        g.add(cup);
      }
      const boom = mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3([new THREE.Vector3(-1.04, -0.1, 0.05), new THREE.Vector3(-0.95, -0.42, 0.5), new THREE.Vector3(-0.5, -0.5, 0.92)]), 16, 0.025, 6), dark);
      const mic = mesh(new THREE.SphereGeometry(0.085, 12, 10), col);
      mic.position.set(-0.5, -0.5, 0.92);
      g.add(boom, mic);
      break;
    }
    case "cap": {
      const dome = mesh(new THREE.SphereGeometry(1.04, SEG, 20, 0, Math.PI * 2, 0, Math.PI * 0.42), col);
      const brim = mesh(new THREE.CylinderGeometry(0.62, 0.62, 0.05, 32, 1, false, -Math.PI / 2, Math.PI), col);
      brim.scale.set(1, 1, 1.25);
      brim.position.set(0, 0.3, 0.72);
      brim.rotation.x = 0.16;
      const knob = mesh(new THREE.SphereGeometry(0.09, 12, 8), col);
      knob.position.y = 1.04;
      g.add(dome, brim, knob);
      g.rotation.x = -0.14;
      break;
    }
    case "hardhat": {
      const dome = mesh(new THREE.SphereGeometry(1.06, SEG, 20, 0, Math.PI * 2, 0, Math.PI * 0.45), col);
      const brim = mesh(new THREE.CylinderGeometry(1.2, 1.2, 0.06, SEG), col);
      brim.scale.z = 1.1;
      brim.position.set(0, 0.2, 0.08);
      const ridge = mesh(new THREE.TorusGeometry(1.07, 0.06, 8, SEG, Math.PI * 0.9), col);
      ridge.rotation.y = Math.PI / 2;
      ridge.rotation.z = 0.05;
      g.add(dome, brim, ridge);
      g.rotation.x = -0.12;
      break;
    }
    case "tophat": {
      const tube = mesh(new THREE.CylinderGeometry(0.5, 0.5, 0.7, 32), dark);
      tube.position.y = 1.22;
      const brim = mesh(new THREE.CylinderGeometry(0.78, 0.78, 0.05, 32), dark);
      brim.position.y = 0.9;
      const band = mesh(new THREE.CylinderGeometry(0.51, 0.51, 0.14, 32), col);
      band.position.y = 0.98;
      g.add(tube, brim, band);
      g.rotation.z = -0.12;
      break;
    }
    case "bowtie": {
      const n = onFace(0, -0.62, 1.03);
      for (const s of [-1, 1]) {
        const wing = mesh(new THREE.ConeGeometry(0.17, 0.3, 4), col);
        wing.rotation.z = (s * Math.PI) / 2;
        wing.position.set(n.x + s * 0.17, n.y, n.z);
        wing.scale.z = 0.5;
        g.add(wing);
      }
      const knot = mesh(new THREE.SphereGeometry(0.075, 12, 8), col);
      knot.position.copy(n);
      g.add(knot);
      break;
    }
    case "antenna": {
      const rod = mesh(new THREE.CylinderGeometry(0.025, 0.025, 0.6, 8), dark);
      rod.position.y = 1.28;
      const ball = mesh(new THREE.SphereGeometry(0.13, 16, 12), new THREE.MeshStandardMaterial({ color, roughness: 0.5, emissive: color, emissiveIntensity: 0.4 }));
      ball.position.y = 1.62;
      g.add(rod, ball);
      g.rotation.z = 0.1;
      break;
    }
    case "crown": {
      const band = mesh(new THREE.CylinderGeometry(0.52, 0.56, 0.22, 24, 1, true), col);
      (band.material as THREE.MeshStandardMaterial).side = THREE.DoubleSide;
      band.position.y = 0.98;
      g.add(band);
      for (let i = 0; i < 6; i++) {
        const a = (i / 6) * Math.PI * 2;
        const tip = mesh(new THREE.ConeGeometry(0.11, 0.24, 8), col);
        tip.position.set(Math.cos(a) * 0.52, 1.2, Math.sin(a) * 0.52);
        g.add(tip);
      }
      break;
    }
    case "visor": {
      const band = mesh(new THREE.TorusGeometry(1.01, 0.07, 8, SEG), col);
      band.rotation.x = Math.PI / 2;
      band.position.y = 0.3;
      band.scale.setScalar(0.96);
      const brim = mesh(new THREE.CylinderGeometry(0.7, 0.7, 0.04, 32, 1, false, -Math.PI / 2, Math.PI), col);
      brim.scale.set(1, 1, 1.15);
      brim.position.set(0, 0.3, 0.66);
      brim.rotation.x = 0.2;
      g.add(band, brim);
      g.rotation.x = -0.1;
      break;
    }
    case "beret": {
      const cap = mesh(new THREE.SphereGeometry(0.78, 32, 16), col);
      cap.scale.set(1, 0.3, 1);
      cap.position.set(0.12, 0.9, 0);
      const stalk = mesh(new THREE.CylinderGeometry(0.03, 0.03, 0.14, 8), col);
      stalk.position.set(0.12, 1.16, 0);
      g.add(cap, stalk);
      g.rotation.z = -0.22;
      break;
    }
    case "scarf": {
      const wrap = mesh(new THREE.TorusGeometry(0.8, 0.13, 10, SEG), col);
      wrap.rotation.x = Math.PI / 2;
      wrap.position.y = -0.62;
      const tail = mesh(new THREE.BoxGeometry(0.2, 0.46, 0.08), col);
      tail.position.set(0.36, -0.84, 0.74);
      tail.rotation.set(0.5, 0, -0.15);
      g.add(wrap, tail);
      break;
    }
  }
  return { group: g, float };
}

let cloudGeo: THREE.ExtrudeGeometry | null = null;
function cloudGeometry(): THREE.ExtrudeGeometry {
  if (cloudGeo) return cloudGeo;
  const s = new THREE.Shape();
  s.moveTo(-1.7, 0);
  s.bezierCurveTo(-2.5, 0, -2.5, 0.95, -1.6, 0.95);
  s.bezierCurveTo(-1.5, 1.75, -0.3, 1.9, 0.05, 1.2);
  s.bezierCurveTo(0.6, 1.8, 1.7, 1.5, 1.55, 0.85);
  s.bezierCurveTo(2.45, 0.9, 2.45, 0, 1.7, 0);
  s.lineTo(-1.7, 0);
  cloudGeo = new THREE.ExtrudeGeometry(s, { depth: 0.12, bevelEnabled: false, curveSegments: 16 });
  cloudGeo.translate(0, 0, -0.06);
  return cloudGeo;
}
const cloudMat = matte(0xfbf8ef, 0.95);
const threadMat = new THREE.LineBasicMaterial({ color: 0xe8e2d0, transparent: true, opacity: 0.55 });

export interface Waypoint {
  p: THREE.Vector3;
  fly?: boolean;
}

export class Character {
  readonly root = new THREE.Group();
  readonly bodyMesh: THREE.Mesh;
  private rig = new THREE.Group();
  private head = new THREE.Group();
  private eyePivot = new THREE.Group();
  private eyes: THREE.Mesh[] = [];
  private acc: THREE.Group | null = null;
  private accFloat = false;
  private dots: THREE.Mesh[] = [];
  private ring: THREE.Mesh;
  private cloud = new THREE.Group();

  private path: Waypoint[] = [];
  private yaw = new Spring(0, 60, 11);
  private lean = new Spring(0, 70, 12);
  private size: Spring;
  private present = new Spring(0, 110, 12);
  private presentTo = 1;
  private cloudK = new Spring(0, 60, 12);
  private think = new Spring(0, 80, 14);
  private sel = new Spring(0, 120, 16);
  private phase = Math.random() * 6;
  private stride = 0;
  private yawTo = 0;
  private glance = 0;
  private glanceIn = rand(0.5, 3);
  private blinkIn = rand(1, 4);
  private blinkT = -1;
  private hopT = -1;
  private talkFor = 0;
  private lookAt: THREE.Vector3 | null = null;
  private lookFor = 0;
  private boost = 1;

  moving = false;
  thinking = false;
  selected = false;
  hovered = false;
  /** Up high on purpose (the bench above the horizon): no cloud under it. */
  grounded = false;
  sizeTo: number;
  look = { accessory: "", color: "" };

  constructor(public id: string, size: number) {
    this.sizeTo = size;
    this.size = new Spring(size, 90, 9);
    this.bodyMesh = mesh(bodyGeo, bodyMat);
    this.bodyMesh.userData.agentId = id;
    this.head.add(this.bodyMesh, this.eyePivot);
    for (const x of [-0.3, 0.3]) {
      const n = onFace(x, 0.02);
      const e = new THREE.Mesh(eyeGeo, inkMat);
      e.position.copy(n).multiplyScalar(0.985);
      e.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
      e.scale.z = 0.4;
      this.eyePivot.add(e);
      this.eyes.push(e);
    }
    this.head.position.y = 1;
    this.rig.add(this.head);
    for (let i = 0; i < 3; i++) {
      const d = new THREE.Mesh(dotGeo, dotMat);
      d.position.set((i - 1) * 0.36, 2.55, 0);
      this.rig.add(d);
      this.dots.push(d);
    }
    this.ring = new THREE.Mesh(
      new THREE.RingGeometry(1.18, 1.36, 48),
      new THREE.MeshBasicMaterial({ color: C.paper, transparent: true, opacity: 0, depthWrite: false }),
    );
    this.ring.rotation.x = -Math.PI / 2;
    this.ring.position.y = 0.05;
    const puff = new THREE.Mesh(cloudGeometry(), cloudMat);
    puff.castShadow = true;
    puff.position.z = 0.95;
    const puff2 = new THREE.Mesh(cloudGeometry(), cloudMat);
    puff2.scale.set(0.8, 0.8, 1);
    puff2.position.set(0.9, 0.25, -0.95);
    const threads = new THREE.LineSegments(
      new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-1.5, 0.9, 0.95), new THREE.Vector3(-1.5, 40, 0.95), new THREE.Vector3(1.5, 0.85, 0.95), new THREE.Vector3(1.5, 40, 0.95)]),
      threadMat,
    );
    this.cloud.add(puff, puff2, threads);
    this.cloud.visible = false;
    this.root.add(this.rig, this.ring, this.cloud);
    this.rig.scale.setScalar(0.001);
  }

  setLook(role: string, accessory: string | null, color: string | null) {
    const l = resolveLook(role, accessory, color);
    if (l.accessory === this.look.accessory && l.color === this.look.color) return;
    this.look = l;
    if (this.acc) {
      this.head.remove(this.acc);
      this.acc.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    }
    const built = buildAccessory(l.accessory, l.color);
    this.acc = built.group;
    this.accFloat = built.float;
    this.head.add(this.acc);
  }

  /** Where it is headed, or where it stands. */
  get destination(): THREE.Vector3 {
    return this.path.length ? this.path[this.path.length - 1].p : this.root.position;
  }

  /** Paint the eyes with another material (the overseer's eyes glow out of her dark body). */
  setEyes(mat: THREE.Material) {
    for (const e of this.eyes) e.material = mat;
  }

  teleport(p: THREE.Vector3) {
    this.path = [];
    this.root.position.copy(p);
    this.moving = false;
  }

  /** Walk the given points. If it is already under way it joins the new route at its nearest point. */
  walk(points: Waypoint[]) {
    if (!points.length) return;
    if (this.path.length) {
      let best = 0, bestD = Infinity;
      points.forEach((w, i) => {
        const d = w.p.distanceTo(this.root.position);
        if (d <= bestD + 0.01) { bestD = d; best = i; }
      });
      points = points.slice(best);
    }
    this.path = points;
  }

  appear(instant = false) {
    this.presentTo = 1;
    if (instant) {
      this.present.set(1);
      this.size.set(this.sizeTo);
    }
  }
  vanish() {
    this.presentTo = 0;
  }
  get gone() {
    return this.presentTo === 0 && this.present.v < 0.02;
  }
  hide() {
    this.present.set(0);
  }

  hop() {
    if (this.hopT < 0) this.hopT = 0;
  }
  talk(seconds: number) {
    this.talkFor = Math.max(this.talkFor, seconds);
  }
  face(p: THREE.Vector3, seconds: number) {
    this.lookAt = p.clone();
    this.lookFor = seconds;
  }

  /** The point above the head where its tags sit. */
  top(out: THREE.Vector3): THREE.Vector3 {
    return out.copy(this.root.position).setY(this.root.position.y + this.rig.position.y + this.size.v * 2.2 + (this.think.v > 0.3 ? this.size.v * 0.5 : 0));
  }
  centre(out: THREE.Vector3): THREE.Vector3 {
    return out.copy(this.root.position).setY(this.root.position.y + this.size.v);
  }
  get radius() {
    return this.size.v;
  }

  update(dt: number, t: number, speed: number) {
    const pos = this.root.position;
    // travel
    let travelling = false, airborne = pos.y > 0.4;
    let step = 0;
    while (this.path.length) {
      const w = this.path[0];
      const to = w.p;
      const d = to.distanceTo(pos);
      // hurry when there is a long way to go, so nobody arrives after the story has moved on
      const far = this.path.length > 3 ? 1.35 : 1;
      this.boost += (far - this.boost) * Math.min(1, dt * 3);
      const v = (w.fly ? FLY_SPEED : WALK_SPEED) * this.boost * dt - step;
      if (d <= v) {
        pos.copy(to);
        step += d;
        this.path.shift();
        continue;
      }
      const dx = to.x - pos.x, dz = to.z - pos.z;
      if (Math.hypot(dx, dz) > 0.05) this.yawTo = Math.atan2(dx, dz);
      pos.addScaledVector(to.clone().sub(pos).normalize(), v);
      travelling = true;
      airborne = !!w.fly || pos.y > 0.4;
      this.stride += (v / BODY_R) * 1.25;
      break;
    }
    this.moving = travelling;

    // where to face
    if (!travelling) {
      if (this.lookFor > 0 && this.lookAt) {
        this.lookFor -= dt;
        const dx = this.lookAt.x - pos.x, dz = this.lookAt.z - pos.z;
        if (Math.hypot(dx, dz) > 0.1) this.yawTo = Math.atan2(dx, dz);
        this.glance = 0;
      } else {
        this.glanceIn -= dt / Math.max(1, speed);
        if (this.glanceIn <= 0) {
          const pick = Math.random();
          if (pick < 0.45) { this.yawTo = rand(-0.25, 0.25); this.glance = 0; } // out at the viewer
          else this.glance = rand(-0.9, 0.9);
          this.glanceIn = rand(1.4, 4.2);
          if (Math.random() < 0.5 && this.blinkT < 0) this.blinkT = 0;
        }
      }
    } else this.glance = 0;

    // turn the short way round
    const want = this.yawTo + this.glance;
    let cur = this.yaw.v;
    const diff = Math.atan2(Math.sin(want - cur), Math.cos(want - cur));
    cur = this.yaw.step(cur + diff, dt);

    // hop along; idle breath; talking bounce
    this.phase += dt * 1.7;
    let lift = 0, sx = 1, sy = 1;
    const ground = travelling && !airborne;
    if (ground) {
      const s = Math.abs(Math.sin(this.stride));
      lift = s * 0.3;
      const land = Math.pow(1 - s, 6);
      sy = 1 - land * 0.12 + s * 0.04;
      sx = 1 + land * 0.09 - s * 0.02;
    } else if (airborne) {
      lift = Math.sin(this.phase * 0.9) * 0.1;
    } else {
      sy = 1 + Math.sin(this.phase) * 0.012;
      sx = 1 - Math.sin(this.phase) * 0.006;
    }
    if (this.talkFor > 0) {
      this.talkFor -= dt;
      const b = Math.abs(Math.sin(t * 9.5));
      lift += b * 0.09;
      sy *= 1 + b * 0.03;
    }
    if (this.hopT >= 0) {
      this.hopT += dt;
      const k = this.hopT / 0.55;
      if (k < 1) {
        const a = Math.sin(k * Math.PI);
        lift += a * 0.75;
        sy *= 1 + a * 0.08;
        sx *= 1 - a * 0.05;
      } else this.hopT = -1;
    }
    const th = this.think.step(this.thinking ? 1 : 0, dt);
    const lean = this.lean.step(ground ? 0.2 : airborne && travelling ? 0.28 : th * -0.1, dt);

    const present = clamp(this.present.step(this.presentTo, dt), 0, 1.4);
    const size = this.size.step(this.sizeTo, dt);
    const k = Math.max(0.001, size * present);
    this.rig.scale.set(k * sx, k * sy, k * sx);
    this.rig.position.y = lift * size;
    this.rig.visible = present > 0.01;
    this.head.rotation.set(lean, cur, Math.sin(this.phase * 0.6) * 0.02 + (this.talkFor > 0 ? Math.sin(t * 6) * 0.05 : 0));

    // eyes
    this.blinkIn -= dt / Math.max(1, speed);
    if (this.blinkIn <= 0 && this.blinkT < 0) { this.blinkT = 0; this.blinkIn = rand(2.2, 5.5); }
    let open = 1;
    if (this.blinkT >= 0) {
      this.blinkT += dt / Math.max(1, speed);
      const b = this.blinkT / 0.16;
      if (b < 1) open = Math.abs(1 - 2 * b) * 0.92 + 0.08;
      else this.blinkT = -1;
    }
    const happy = this.hopT >= 0 ? 0.45 : 0;
    for (const e of this.eyes) e.scale.y = open * (1 - happy);
    this.eyePivot.rotation.set(th * -0.22, clamp(diff * 0.5, -0.2, 0.2), 0);

    if (this.acc && this.accFloat) this.acc.position.y = Math.sin(t * 2.2 + this.phase) * 0.05;

    // thinking dots
    this.dots.forEach((d, i) => {
      d.visible = th > 0.02;
      const wave = Math.max(0, Math.sin(t * 5.5 - i * 0.9));
      d.scale.setScalar(Math.max(0.001, th * (0.75 + wave * 0.55)));
      d.position.y = 2.5 + wave * 0.16;
    });

    // ground ring: hover and selection
    const s = this.sel.step(this.selected ? 1 : this.hovered ? 0.5 : 0, dt);
    const ringMat = this.ring.material as THREE.MeshBasicMaterial;
    ringMat.opacity = clamp(s, 0, 1) * 0.95;
    this.ring.visible = s > 0.01 && pos.y > -1 && pos.y < 2; // on the ground or on a chair
    this.ring.scale.setScalar(size * (0.9 + 0.1 * clamp(s, 0, 1.3)));
    if (this.selected) this.ring.rotation.z = t * 0.6;

    // the cloud it sits on while above the world
    const c = this.cloudK.step(pos.y > 3 && !travelling && !this.grounded ? 1 : 0, dt);
    this.cloud.visible = c > 0.02 && present > 0.05;
    this.cloud.scale.setScalar(Math.max(0.001, c * size * 0.66));
    this.cloud.position.y = -0.5 * size + Math.sin(this.phase * 0.9) * 0.06;
  }

  dispose() {
    this.acc?.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
    (this.ring.material as THREE.Material).dispose();
    this.ring.geometry.dispose();
  }
}
