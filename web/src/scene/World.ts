/* The scene: the mat, the places, the agents, and what they visibly do.

   It has two inputs. `snap(state)` puts everything where the state says, at once
   (first load, after a reload, when a replay seeks). `apply(event, before, after)`
   plays one event: someone walks, a letter flies, the CEO acts. Nothing here knows
   about particular agents, suppliers or customers. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { WorldEvent } from "../api";
import { iconSvg } from "../icons";
import { FIXED_KINDS, caseFamily, isLiveObjective, isOpen, isShortage, jurorName, mailAgent, money, objectiveOf, outIn, placeOfCase, rates, shortages, tierRank, toolFamily, type AgentState, type JurorState, type WorldState } from "../state";
import { BEAT_COLOR, type Beat } from "../ui/caseStory";
import { BODY_R, Character, type Waypoint } from "./character";
import { C, Spring, carton, clamp, easeInOut, easeOut, lerp, matte, overshoot, rng } from "./kit";
import { HQ_BACK, HUB, JUNCTION, POST_DOOR, SKY_Y, buildJunction, buildSite, roadSlot, routeBetween, skySlot, type Site } from "./places";

export type WorldTarget = { kind: "agent"; id: string } | { kind: "mail"; threadId?: number } | { kind: "cases"; caseId?: number } | { kind: "story"; caseId: number };

/** What the world needs to draw one case's story. */
export interface StoryView {
  caseId: number;
  beats: Beat[];
  places: string[];
  participants: string[];
}

interface StoryNode {
  beat: Beat;
  pos: THREE.Vector3;
  mesh: THREE.Mesh;
  arc: THREE.Mesh | null; // from the node before
}

export interface WorldHooks {
  onSelect(id: string | null): void;
  onAuto(auto: boolean): void;
  /** Someone clicked a speech bubble or a marker: show the whole story behind it. */
  onOpen?(target: WorldTarget): void;
  /** A node of the case being followed was clicked. */
  onBeat?(index: number): void;
}

interface Say {
  text: string;
  head: string;
  cls: string;
  seconds: number;
  target: WorldTarget | null;
}

type Fx = (dt: number) => boolean; // returns true when finished

interface Tag {
  el: HTMLDivElement;
  anchor: (out: THREE.Vector3) => THREE.Vector3;
  stamps: HTMLDivElement;
  depthBias: number;
  bubble?: HTMLDivElement;
  bubbleUntil?: number;
  queue?: Say[];
  sx?: number; // last screen position
  sy?: number;
}

interface SiteTag extends Tag {
  sub: HTMLDivElement;
  badge: HTMLDivElement;
  radar: HTMLDivElement;
}

interface Pin {
  g: THREE.Group;
  head: THREE.Mesh;
  place: string;
  slot: number;
  born: number;
  leaving: number;
}

const FAMILY_COLOR: Record<string, number> = { money: 0xe9b213, supply: 0xf0532d, quality: 0xb04fd1, contract: 0x2f6fde, other: 0xf5f0e2 };
const SUPPLY_WORDS = /suppl|shortage|stock|deliver|production|line stop|receiv/i;

interface AgentTag extends Tag {
  bubble: HTMLDivElement;
  act: HTMLDivElement;
  actIco: HTMLSpanElement;
  actText: HTMLSpanElement;
  obj: HTMLDivElement;
  name: HTMLElement;
  title: HTMLDivElement;
  swatch: HTMLElement;
  bubbleUntil: number;
}

const TIER_SIZE: Record<string, number> = { junior: 0.84, mid: 1, senior: 1.15 };
const MAT_W = 64, MAT_D = 44, MAT_Z = -5;
const ROAD_ROUTE = [HQ_BACK, JUNCTION];
const tmp = new THREE.Vector3();
const tmp2 = new THREE.Vector3();

const clip = (s: unknown, n: number) => {
  const t = typeof s === "string" ? s.trim() : "";
  return t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t;
};

function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls: string, parent?: HTMLElement): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  e.className = cls;
  parent?.appendChild(e);
  return e;
}

function matTexture(): THREE.CanvasTexture {
  const PX = 32;
  const c = document.createElement("canvas");
  c.width = MAT_W * PX;
  c.height = MAT_D * PX;
  const g = c.getContext("2d")!;
  g.fillStyle = "#1d6a57";
  g.fillRect(0, 0, c.width, c.height);
  const r = rng(3);
  for (let i = 0; i < 9000; i++) {
    g.fillStyle = r() < 0.5 ? `rgba(255,255,255,${r() * 0.035})` : `rgba(0,0,0,${r() * 0.05})`;
    g.fillRect(r() * c.width, r() * c.height, 2 + r() * 3, 2);
  }
  const line = (x0: number, y0: number, x1: number, y1: number, w: number, a: number) => {
    g.strokeStyle = `rgba(191,233,216,${a})`;
    g.lineWidth = w;
    g.beginPath();
    g.moveTo(x0, y0);
    g.lineTo(x1, y1);
    g.stroke();
  };
  const M = 2 * PX; // margin to the printed frame
  for (let x = 2; x <= MAT_W - 2; x++) line(x * PX, M, x * PX, c.height - M, x % 5 === 2 ? 2 : 1, x % 5 === 2 ? 0.3 : 0.13);
  for (let y = 2; y <= MAT_D - 2; y++) line(M, y * PX, c.width - M, y * PX, y % 5 === 2 ? 2 : 1, y % 5 === 2 ? 0.3 : 0.13);
  // the angle guides every cutting mat has
  const cx = c.width / 2, cy = c.height - M;
  for (const deg of [30, 45, 60, 120, 135, 150]) {
    const a = (deg * Math.PI) / 180;
    line(cx, cy, cx + Math.cos(a) * 1500, cy - Math.sin(a) * 1500, 1.5, 0.12);
  }
  g.strokeStyle = "rgba(191,233,216,0.14)";
  g.lineWidth = 1.5;
  for (const rad of [10, 20]) {
    g.beginPath();
    g.arc(cx, cy, rad * PX, Math.PI, 2 * Math.PI);
    g.stroke();
  }
  g.strokeStyle = "rgba(191,233,216,0.5)";
  g.lineWidth = 3;
  g.strokeRect(M, M, c.width - 2 * M, c.height - 2 * M);
  g.fillStyle = "rgba(191,233,216,0.62)";
  g.font = `600 ${PX * 0.62}px "Sofia Sans Condensed Variable", "Arial Narrow", sans-serif`;
  g.textAlign = "center";
  g.textBaseline = "middle";
  for (let x = 2; x <= MAT_W - 2; x += 5) g.fillText(String(x - 2), x * PX, c.height - M * 0.5);
  for (let x = 2; x <= MAT_W - 2; x += 5) g.fillText(String(x - 2), x * PX, M * 0.5);
  for (let y = 7; y <= MAT_D - 2; y += 5) {
    g.fillText(String(MAT_D - 2 - y), M * 0.5, y * PX);
    g.fillText(String(MAT_D - 2 - y), c.width - M * 0.5, y * PX);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function roundedRect(w: number, h: number, r: number): THREE.Shape {
  const s = new THREE.Shape();
  const x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y);
  s.lineTo(x + w - r, y);
  s.quadraticCurveTo(x + w, y, x + w, y + r);
  s.lineTo(x + w, y + h - r);
  s.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  s.lineTo(x + r, y + h);
  s.quadraticCurveTo(x, y + h, x, y + h - r);
  s.lineTo(x, y + r);
  s.quadraticCurveTo(x, y, x + r, y);
  return s;
}

const INTAKE_ID = "intake";
/* Stand-ins: parts of the company that are code, not agents, drawn as figures so the viewer sees who does what.
   Their ids start with "~" so they can never be taken for an agent. */
const AUDITOR_ID = "~auditor";
const MAILDESK_ID = "~mail-desk";
const JUROR = (name: string) => `~juror:${name}`;

function standIn(id: string, name: string, title: string, role: string, accessory: string, color: string, location: string, activity = ""): AgentState {
  return { id, name, title, role, tier: "junior", model: null, managerId: null, accessory, color, version: 1, location, activity,
    thinking: false, tool: null, hiredBy: "", costUsd: 0, turns: 0, traceUrl: null };
}

const pct = (v: number | null) => (v == null ? "?" : `${Math.round(v * 100)}%`);

export class World {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(30, 1, 0.5, 400);
  private controls: OrbitControls;
  private layer: HTMLDivElement;
  private raf = 0;
  private clock = new THREE.Clock();
  private now = 0; // scene time: runs faster in a replay
  private speed = 1;
  private ro: ResizeObserver;

  private sites = new Map<string, Site>();
  private siteTags = new Map<string, SiteTag>();
  private pins = new Map<number, Pin>();
  private story: { view: StoryView; nodes: StoryNode[]; group: THREE.Group; lights: THREE.PointLight[]; halo: THREE.Mesh; tag: Tag; at: number } | null = null;
  private storyDim = new Spring(0, 40, 12);
  private chars = new Map<string, Character>();
  private tags = new Map<string, AgentTag>();
  private leavingChars: Character[] = [];
  private occupancy = new Map<string, (string | null)[]>();
  private where = new Map<string, { place: string; index: number }>();
  private fx: Fx[] = [];
  private beams = new Map<string, { t: number; total: number }>();
  private timers: { at: number; fn: () => void }[] = [];
  private flyers: Tag[] = [];

  private auto = true;
  private goal = { target: new THREE.Vector3(0, 1.5, -3), dist: 52 };
  private camDir = new THREE.Vector3();
  private inset = new Spring(0, 70, 17);
  private insetTo = 0;
  private lastInset = -1;
  private size = { w: 1, h: 1 };
  private selected: string | null = null;
  private hovered: string | null = null;
  private ray = new THREE.Raycaster();
  private down: { x: number; y: number } | null = null;
  private dim = new Spring(0, 40, 12);
  private dimTo = 0;
  private hemi: THREE.HemisphereLight;
  private key: THREE.DirectionalLight;

  constructor(private host: HTMLElement, private hooks: WorldHooks) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.domElement.className = "world-canvas";
    host.appendChild(this.renderer.domElement);
    this.layer = el("div", "world-tags", host);

    this.scene.background = new THREE.Color(C.desk);
    this.scene.fog = new THREE.Fog(C.desk, 95, 210);

    this.hemi = new THREE.HemisphereLight(0xfff7e6, 0x1f5a4a, 1.25);
    this.key = new THREE.DirectionalLight(0xfff0d8, 2.3);
    this.key.position.set(-16, 30, 16);
    this.key.target.position.set(0, 0, -5);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(4096, 4096);
    const sc = this.key.shadow.camera;
    sc.left = -40; sc.right = 40; sc.top = 32; sc.bottom = -32; sc.near = 1; sc.far = 90;
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = 0.03;
    this.key.shadow.radius = 5;
    const fill = new THREE.DirectionalLight(0xcfe8ff, 0.5);
    fill.position.set(14, 10, 20);
    this.scene.add(this.hemi, this.key, this.key.target, fill);

    this.buildGround();
    this.scene.add(buildJunction());

    this.camDir.setFromSphericalCoords(1, THREE.MathUtils.degToRad(57), 0.12);
    this.camera.position.copy(this.goal.target).addScaledVector(this.camDir, this.goal.dist);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(this.goal.target);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.09;
    this.controls.minDistance = 14;
    this.controls.maxDistance = 130;
    this.controls.minPolarAngle = 0.25;
    this.controls.maxPolarAngle = 1.42;
    this.controls.zoomSpeed = 0.7;
    const dom = this.renderer.domElement;
    dom.addEventListener("pointermove", this.onMove);
    dom.addEventListener("pointerdown", this.onDown);
    dom.addEventListener("pointerup", this.onUp);
    dom.addEventListener("pointerleave", this.onLeave);
    dom.addEventListener("wheel", this.takeOver, { passive: true });

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    this.frame();
  }

  /* ---------- ground ---------- */

  private buildGround() {
    const desk = new THREE.Mesh(new THREE.PlaneGeometry(600, 600), matte(0x132b25, 1));
    desk.rotation.x = -Math.PI / 2;
    desk.position.y = -0.16;
    desk.receiveShadow = true;
    const geo = new THREE.ExtrudeGeometry(roundedRect(MAT_W, MAT_D, 1.4), { depth: 0.15, bevelEnabled: false, curveSegments: 10 });
    const uv = geo.attributes.uv as THREE.BufferAttribute;
    const pos = geo.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, pos.getX(i) / MAT_W + 0.5, pos.getY(i) / MAT_D + 0.5);
    geo.rotateX(-Math.PI / 2);
    geo.translate(0, -0.15, MAT_Z);
    const mat = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ map: matTexture(), roughness: 0.93 }));
    mat.receiveShadow = true;
    mat.castShadow = true;
    this.scene.add(desk, mat);
  }

  /* ---------- places ---------- */

  private siteIndex(state: WorldState, id: string): number {
    const p = state.places[id];
    const fixed = FIXED_KINDS.has(p.kind);
    return Object.values(state.places).filter((q) => (fixed ? q.kind === p.kind : !FIXED_KINDS.has(q.kind)) && q.order < p.order).length;
  }

  private ensureSites(state: WorldState, instant: boolean) {
    let changed = false;
    for (const p of Object.values(state.places).sort((a, b) => a.order - b.order)) {
      const known = this.sites.get(p.id);
      if (known && known.leaving < 0) {
        const tag = this.siteTags.get(p.id);
        const nameEl = tag?.el.querySelector(".site-name");
        if (nameEl && nameEl.textContent !== p.name) nameEl.textContent = p.name;
        continue;
      }
      if (known) this.dropSite(known);
      const site = buildSite(p.id, p.kind, this.siteIndex(state, p.id), this.now, instant);
      this.sites.set(p.id, site);
      this.scene.add(site.group);
      if (site.road) this.scene.add(site.road);
      const tagEl = el("div", `tag site kind-${p.kind}`, this.layer);
      const stack = el("div", "tag-stack", tagEl);
      const stamps = el("div", "stamps", stack);
      const bubble = el("div", "bubble", stack);
      const badge = el("div", "site-badge", stack);
      const radar = el("div", "site-radar", stack);
      const name = el("div", "site-name", stack);
      name.textContent = p.name;
      const sub = el("div", "site-sub", stack);
      const tag: SiteTag = { el: tagEl, anchor: (out) => out.copy(site.labelAt), stamps, depthBias: -1000, bubble, bubbleUntil: 0, queue: [], sub, badge, radar };
      this.wireBubble(tag);
      this.siteTags.set(p.id, tag);
      if (!instant) tagEl.classList.add("fresh");
      changed = true;
    }
    for (const site of this.sites.values())
      if (!state.places[site.id] && site.leaving < 0) {
        if (instant) this.dropSite(site);
        else site.leaving = this.now;
        changed = true;
      }
    if (changed) this.reframe();
  }

  private dropSite(site: Site) {
    this.scene.remove(site.group);
    if (site.road) this.scene.remove(site.road);
    this.siteTags.get(site.id)?.el.remove();
    this.siteTags.delete(site.id);
    if (this.sites.get(site.id) === site) this.sites.delete(site.id);
  }

  /* ---------- where agents stand ---------- */

  private placeOf(location: string): string {
    if (location === "sky" || location === "road" || location === "post") return location;
    return this.sites.has(location) ? location : "hq";
  }

  private spot(place: string, index: number): THREE.Vector3 {
    if (place === "sky") return skySlot(index);
    if (place === "road") return roadSlot(index);
    if (place === "post") return POST_DOOR.clone().add(new THREE.Vector3(index * 1.3, 0, 0));
    return this.sites.get(place)?.slot(index) ?? HUB.clone();
  }

  private take(agentId: string, place: string): THREE.Vector3 {
    const cur = this.where.get(agentId);
    if (cur && cur.place === place) return this.spot(place, cur.index);
    this.release(agentId);
    let row = this.occupancy.get(place);
    if (!row) this.occupancy.set(place, (row = []));
    let i = row.indexOf(null);
    if (i < 0) i = row.length;
    row[i] = agentId;
    this.where.set(agentId, { place, index: i });
    return this.spot(place, i);
  }

  private release(agentId: string) {
    const cur = this.where.get(agentId);
    if (!cur) return;
    const row = this.occupancy.get(cur.place);
    if (row && row[cur.index] === agentId) row[cur.index] = null;
    this.where.delete(agentId);
  }

  private routeOf(place: string): THREE.Vector3[] {
    if (place === "road") return ROAD_ROUTE;
    return this.sites.get(place)?.route ?? [];
  }

  private send(agentId: string, to: string) {
    const ch = this.chars.get(agentId);
    if (!ch) return;
    const from = this.where.get(agentId)?.place ?? "hq";
    const place = this.placeOf(to);
    if (place === from) return;
    const dest = this.take(agentId, place);
    const pts: Waypoint[] = [];
    if (place === "sky") pts.push({ p: dest, fly: true });
    else if (from === "sky") {
      // down to the office first, then out by road like everyone else
      if (place === "hq") pts.push({ p: dest, fly: true });
      else {
        pts.push({ p: HUB.clone(), fly: true });
        for (const p of this.routeOf(place)) pts.push({ p });
        pts.push({ p: dest });
      }
    } else {
      for (const p of routeBetween(this.routeOf(from), this.routeOf(place))) pts.push({ p });
      pts.push({ p: dest });
    }
    ch.walk(pts);
  }

  /* ---------- agents ---------- */

  private sizeOf(a: AgentState, state: WorldState): number {
    if (a.role === "worker") return BODY_R * 0.55;
    if (a.role === "juror") return BODY_R * 0.72;
    const boss = /ceo|chief exec/.test(a.role.toLowerCase()) || (!a.managerId && Object.values(state.agents).some((o) => o.managerId === a.id));
    return BODY_R * (TIER_SIZE[a.tier] ?? 1) * (boss ? 1.5 : 1);
  }

  private addChar(a: AgentState, state: WorldState): Character {
    const ch = new Character(a.id, this.sizeOf(a, state));
    ch.setLook(a.role, a.accessory, a.color);
    this.chars.set(a.id, ch);
    this.scene.add(ch.root);
    ch.teleport(this.take(a.id, this.placeOf(a.location)));

    const tagEl = el("div", "tag agent", this.layer);
    const stack = el("div", "tag-stack", tagEl);
    const stamps = el("div", "stamps", stack);
    const bubble = el("div", "bubble", stack);
    const act = el("div", "act", stack);
    const actIco = el("span", "act-ico", act);
    const actText = el("span", "act-text", act);
    const obj = el("div", "obj", stack);
    const nameRow = el("div", "name", stack);
    const swatch = el("i", "swatch", nameRow);
    const name = el("b", "", nameRow);
    const pips = el("span", "pips", nameRow);
    for (let i = 0; i < 3; i++) el("i", "", pips);
    el("em", "alert", nameRow).textContent = "!";
    const title = el("div", "title", stack);
    const tag: AgentTag = { el: tagEl, anchor: (out) => ch.top(out), stamps, bubble, act, actIco, actText, obj, name, title, swatch, bubbleUntil: 0, depthBias: 0, queue: [] };
    this.wireBubble(tag);
    this.tags.set(a.id, tag);
    this.syncTag(a, state);
    return ch;
  }

  private syncTag(a: AgentState, state: WorldState) {
    const tag = this.tags.get(a.id);
    const ch = this.chars.get(a.id);
    if (!tag || !ch) return;
    if (tag.name.textContent !== a.name) tag.name.textContent = a.name;
    const title = [a.title, a.tier].filter(Boolean).join(" · ");
    if (tag.title.textContent !== title) tag.title.textContent = title;
    tag.el.dataset.tier = a.tier;
    tag.swatch.style.background = ch.look.color;
    const line = a.activity || "";
    const busy = !!line;
    tag.act.classList.toggle("on", busy);
    if (busy && tag.actText.textContent !== line) tag.actText.textContent = clip(line, 64);
    const fam = a.tool ? toolFamily(a.tool) : "";
    if (tag.actIco.dataset.fam !== fam) {
      tag.actIco.dataset.fam = fam;
      tag.actIco.innerHTML = fam ? iconSvg(fam, 13) : "";
      if (a.tool) tag.actIco.title = a.tool;
    }
    const o = objectiveOf(state, a.id);
    const objLine = !o ? "" : o.status === "waiting" && o.waitingFor ? `Waiting for ${o.waitingFor}` : `For: ${o.title}`;
    if (tag.obj.dataset.line !== objLine) {
      tag.obj.dataset.line = objLine;
      tag.obj.innerHTML = (o?.status === "waiting" ? iconSvg("wait", 12) : "") ;
      el("span", "", tag.obj).textContent = clip(objLine, 40);
    }
    tag.obj.title = o ? `${o.title}${o.nextStep ? ` · next: ${o.nextStep}` : ""}` : "";
    tag.obj.classList.toggle("on", !!o);
    tag.obj.classList.toggle("is-waiting", o?.status === "waiting");
    tag.el.classList.toggle("waiting", Object.values(state.approvals).some((p) => p.agentId === a.id));
    tag.el.classList.toggle("selected", this.selected === a.id);
    ch.thinking = a.thinking;
    ch.sizeTo = this.sizeOf(a, state);
    ch.setLook(a.role, a.accessory, a.color);
  }

  /* ---------- intake (D-031): reading the customer's files, shown as its own ball in the data room ---------- */

  /** Not an agent: a stand-in built from the ingestion progress, for drawing only. A colleague with a
   *  name and a title (from the backend); when there is nothing to read they wander off (D-031). */
  private intakeOf(state: WorldState): AgentState | null {
    const all = Object.values(state.intake).filter((i) => i.indexed + i.pending + i.failed > 0);
    if (!all.length) return null;
    const pending = all.reduce((n, i) => n + i.pending, 0);
    const read = all.reduce((n, i) => n + i.indexed, 0);
    const total = read + pending + all.reduce((n, i) => n + i.failed, 0);
    const last = all.map((i) => i.last).filter(Boolean).sort((a, b) => (a!.at < b!.at ? 1 : -1))[0];
    const file = last?.path.split("/").pop() ?? "";
    const who = all[0].clerk ?? { name: "Intake", title: "Document Controller" };
    const idle = pending === 0 ? this.intakeIdle : null;
    return {
      id: INTAKE_ID, name: who.name, title: `${who.title} · ${read}/${total} files read`, role: "intake", tier: "junior",
      model: null, managerId: null, accessory: "visor", color: "#7d8a99", version: 1,
      location: idle?.place ?? "archive",
      activity: pending ? (file ? `Reading ${file}` : "Reading the customer's files") : (idle?.activity ?? "All files read"),
      thinking: pending > 0, tool: pending ? "read_document" : null, hiredBy: "", costUsd: 0, turns: 0, traceUrl: null,
    };
  }

  private intakeIdle: { place: string; activity: string } | null = null;
  private intakeStrolling = false;
  private lastState: WorldState | null = null;

  /** Somewhere to be while there is nothing to read: coffee at HQ, a look at a supplier or the plant. */
  private intakeStroll() {
    const state = this.lastState;
    if (!state) return (this.intakeStrolling = false);
    const pending = Object.values(state.intake).reduce((n, i) => n + i.pending, 0);
    if (pending > 0 || !this.chars.has(INTAKE_ID)) {
      this.intakeStrolling = false;
      return;
    }
    const places = Object.values(state.places);
    const pick = <T,>(xs: T[]): T | undefined => xs[Math.floor(Math.random() * xs.length)];
    const supplier = pick(places.filter((p) => p.kind === "supplier"));
    const customer = pick(places.filter((p) => p.kind === "customer"));
    const options: { place: string; activity: string }[] = [
      { place: "hq", activity: "Getting a coffee" },
      { place: "hq", activity: "Chatting with whoever is around" },
      { place: "archive", activity: "Tidying the shelves" },
      { place: "archive", activity: "Leafing through old files" },
    ];
    if (supplier) options.push({ place: supplier.id, activity: `Watching the trucks at ${supplier.name}` });
    if (customer) options.push({ place: customer.id, activity: `Walking around ${customer.name}'s plant` });
    const next = pick(options.filter((o) => o.activity !== this.intakeIdle?.activity)) ?? options[0];
    this.intakeIdle = next;
    this.send(INTAKE_ID, next.place);
    const a = this.intakeOf(state);
    if (a) this.syncTag(a, state);
    this.after(35 + Math.random() * 40, () => this.intakeStroll());
  }

  private syncIntake(state: WorldState) {
    this.lastState = state;
    const a = this.intakeOf(state);
    if (!a) {
      if (this.chars.has(INTAKE_ID)) this.removeChar(INTAKE_ID, "fade");
      return;
    }
    if (!this.chars.has(INTAKE_ID)) this.addChar(a, state).appear(true);
    else this.syncTag(a, state);
    const pending = Object.values(state.intake).reduce((n, i) => n + i.pending, 0);
    if (pending > 0 && this.intakeIdle) {
      // new files: back to the archive
      this.intakeIdle = null;
      this.send(INTAKE_ID, "archive");
      this.syncTag(this.intakeOf(state)!, state);
    } else if (pending === 0 && !this.intakeStrolling) {
      this.intakeStrolling = true;
      this.after(20 + Math.random() * 20, () => this.intakeStroll());
    }
  }

  /* ---------- stand-ins: the auditor, the mail desk, the jury ---------- */

  private standIns(state: WorldState): AgentState[] {
    const out: AgentState[] = [];
    // the detectors run once a customer's data is in
    const a = state.audit;
    const hasData = a.runs > 0 || Object.values(state.intake).some((i) => i.indexed > 0);
    if (hasData)
      out.push(standIn(AUDITOR_ID, "Auditor", a.runs ? `Data checks · last run: ${a.findings} findings` : "Data checks · run on every sync",
        "auditor", "monocle", "#c9a227", "archive"));
    const checker = Object.values(state.jury).find((j) => j.mailDesk);
    const d = state.mailDesk;
    if (checker || d.passed + d.stopped > 0) {
      const how = checker ? ` · ${checker.version} · ${checker.calibrated ? "trusted" : "in training"}` : "";
      const tally = d.passed + d.stopped ? `${d.passed} passed · ${d.stopped} sent back` : "";
      out.push(standIn(MAILDESK_ID, "Mail desk", `Reads every request before it leaves${how}`, "mail desk", "visor", "#e4572e", "post", tally));
    }
    const jurors = Object.values(state.jury).sort((x, y) => (x.kind === y.kind ? x.name.localeCompare(y.name) : x.kind === "judge" ? -1 : 1));
    for (const j of jurors) out.push(this.jurorOf(j));
    return out;
  }

  private jurorOf(j: JurorState): AgentState {
    const title = j.kind === "code" ? "Code check · always trusted" : `${j.version} · ${j.calibrated ? "trusted" : "still in training"}`;
    const color = j.kind === "code" ? "#e9b213" : j.calibrated ? "#1f9d6b" : "#9aa3ad";
    return standIn(JUROR(j.name), jurorName(j.name), title, "juror", j.kind === "code" ? "glasses" : "tophat", color, "jury");
  }

  private syncStandIns(state: WorldState, instant: boolean) {
    const want = this.standIns(state);
    const ids = new Set(want.map((a) => a.id));
    for (const id of [...this.chars.keys()]) if (id.startsWith("~") && !ids.has(id)) this.removeChar(id, instant ? "now" : "fade");
    for (const a of want) {
      if (!this.chars.has(a.id)) {
        this.addChar(a, state).appear(instant);
        const el = this.tags.get(a.id)?.el;
        el?.classList.add("stand-in");
        if (a.role === "juror") el?.classList.add("juror");
      } else this.syncTag(a, state);
    }
    this.syncScoreboard(state);
  }

  /** The jury room's label is its scoreboard: per judge, how often it catches bad work and passes good work. */
  private syncScoreboard(state: WorldState) {
    const tag = this.siteTags.get("jury");
    if (!tag) return;
    const judges = Object.values(state.jury).filter((j) => j.kind === "judge");
    const codes = Object.values(state.jury).filter((j) => j.kind === "code").length;
    const key = JSON.stringify([judges, codes]);
    if (tag.sub.dataset.key === key) return;
    tag.sub.dataset.key = key;
    tag.sub.replaceChildren();
    tag.sub.classList.add("on", "scoreboard");
    for (const j of judges) {
      const row = el("div", `score-row ${j.calibrated ? "ok" : "training"}`, tag.sub);
      el("b", "", row).textContent = `${jurorName(j.name)} ${j.version}`;
      el("span", "", row).textContent = j.calibrated === null ? "not calibrated yet" : rates(j);
      el("em", "", row).textContent = j.calibrated ? "trusted" : "in training";
      row.title = `Catches bad work ${pct(j.tpr)} of the time and passes good work ${pct(j.tnr)}; counts only once both are reliably above the bar (the lower end of their range, not the point estimate).`;
    }
    if (codes) el("div", "score-row code", tag.sub).textContent = `${codes} code check${codes === 1 ? "" : "s"} · always trusted`;
  }

  /** A case card travels from one figure to another (or a point), after a delay so bursts read one by one. */
  private cardAt = 0;
  private flyCard(from: () => THREE.Vector3 | null, to: () => THREE.Vector3 | null, color: number, done?: () => void) {
    const delay = Math.max(0, this.cardAt - this.now);
    this.cardAt = this.now + delay + 0.22;
    this.after(delay, () => {
      const a0 = from(), b0 = to();
      if (!a0 || !b0) return;
      const a = a0.clone(), b = b0.clone();
      const card = new THREE.Group();
      const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.04, 0.8), matte(C.paper, 0.8));
      const band = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.05, 0.2), matte(color, 0.6));
      band.position.z = -0.28;
      sheet.castShadow = true;
      card.add(sheet, band);
      const fa = new THREE.Vector3(), fb = new THREE.Vector3();
      this.flight(card, () => fa.copy(from() ?? a), () => fb.copy(to() ?? b), 1.15, 2.6, () => done?.());
    });
  }

  private charAt(id: string | null | undefined): (() => THREE.Vector3 | null) {
    const v = new THREE.Vector3();
    return () => {
      const ch = id ? this.chars.get(id) : undefined;
      return ch ? ch.centre(v) : null;
    };
  }

  /** An envelope from the writer to the mail desk; a stopped one goes back to its writer. */
  private toMailDesk(writer: string | null, pass: boolean, onBack?: () => void) {
    const desk = this.chars.get(MAILDESK_ID);
    if (!desk || !writer || !this.chars.has(writer)) return;
    const env = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.05, 0.48), matte(C.paper, 0.8));
    env.castShadow = true;
    const fa = new THREE.Vector3(), fb = new THREE.Vector3();
    this.flight(env, () => this.chars.get(writer)?.centre(fa) ?? fa, () => desk.centre(fb), 1.0, 2.4, () => {
      desk.hop();
      this.stamp(MAILDESK_ID, pass ? "Passed" : "Sent back", pass ? "good" : "signal", 2.6);
      if (pass) return;
      const back = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.05, 0.48), matte(C.signal, 0.7));
      back.castShadow = true;
      const ba = new THREE.Vector3(), bb = new THREE.Vector3();
      this.flight(back, () => desk.centre(ba), () => this.chars.get(writer)?.centre(bb) ?? bb, 1.0, 2.4, () => onBack?.());
    });
  }

  private removeChar(id: string, how: "now" | "fade") {
    const ch = this.chars.get(id);
    if (!ch) return;
    this.chars.delete(id);
    this.release(id);
    this.tags.get(id)?.el.remove();
    this.tags.delete(id);
    if (this.hovered === id) this.hovered = null;
    if (how === "now") {
      this.scene.remove(ch.root);
      ch.dispose();
    } else {
      ch.vanish();
      this.leavingChars.push(ch);
    }
  }

  /* ---------- the two inputs ---------- */

  /** Put everything where the state says, with no animation. */
  snap(state: WorldState) {
    for (const id of [...this.chars.keys()]) this.removeChar(id, "now");
    for (const ch of this.leavingChars) { this.scene.remove(ch.root); ch.dispose(); }
    this.leavingChars = [];
    for (const f of this.fx) f(1e6);
    this.fx = [];
    this.beams.clear();
    this.timers = [];
    for (const f of this.flyers) f.el.remove();
    this.flyers = [];
    this.occupancy.clear();
    this.where.clear();
    for (const site of [...this.sites.values()]) if (!state.places[site.id] || site.leaving >= 0) this.dropSite(site);
    this.ensureSites(state, true);
    for (const site of this.sites.values()) site.born = -100;
    for (const t of this.siteTags.values()) t.stamps.replaceChildren();
    this.dimTo = 0;
    for (const a of Object.values(state.agents)) this.addChar(a, state).appear(true);
    for (const t of [...this.tags.values(), ...this.siteTags.values()]) this.hush(t);
    for (const pin of this.pins.values()) this.scene.remove(pin.g);
    this.pins.clear();
    this.syncWorld(state, true);
    this.reframe();
  }

  /** Play one event. `before` and `after` are the states around it. */
  apply(e: WorldEvent, before: WorldState, after: WorldState) {
    const p = e.payload || {};
    const id = e.agent_id;

    if (after.epoch !== before.epoch) {
      // the world behind the stream was restarted: everyone we knew packs up
      for (const cid of [...this.chars.keys()]) this.removeChar(cid, "fade");
    }
    this.ensureSites(after, false);
    this.syncWorld(after, false);

    switch (e.type) {
      case "agent.hired": {
        const a = after.agents[p.agent?.id];
        if (a) this.hire(a, after, p.by);
        break;
      }
      case "agent.fired":
        if (id) this.fire(id, p.by);
        break;
      case "agent.updated": {
        const a = id ? after.agents[id] : undefined;
        const was = id ? before.agents[id] : undefined;
        if (!a || !was || !this.chars.has(a.id)) break;
        this.syncTag(a, after);
        const ch = this.chars.get(a.id)!;
        this.beam(p.by, a.id, 1.5, true);
        ch.hop();
        if (a.tier !== was.tier) {
          const up = tierRank(a.tier) > tierRank(was.tier);
          this.stamp(a.id, `${up ? "Up" : "Down"} to ${a.tier}`, up ? "good" : "ceo", 4.2);
        } else this.stamp(a.id, `Retuned · v${a.version}`, "ceo", 3.4);
        break;
      }
      case "agent.moved":
        if (id && after.agents[id]) this.send(id, after.agents[id].location);
        break;
      case "message.sent":
        this.message(String(p.from ?? ""), String(p.to ?? ""), String(p.preview ?? ""), p.kind);
        break;
      case "email.sent":
      case "email.received": {
        const who = mailAgent(after, id, p.thread_id);
        const party = String(p.party ?? "");
        const out = e.type === "email.sent";
        if (who) this.letter(who, party, out, String(p.subject ?? ""));
        const target: WorldTarget = { kind: "mail", threadId: typeof p.thread_id === "number" ? p.thread_id : undefined };
        const text = clip(p.preview || p.subject, 110);
        if (out && who) this.say(this.tags.get(who), { text: clip(p.subject, 80), head: `mail to ${clip(p.to_name || "", 30)}`, cls: "mail-out", seconds: 4, target });
        // the other side answers from its own building
        if (!out) this.after(1.2, () => this.say(this.siteTags.get(party), { text, head: clip(p.from_name || "Reply", 40), cls: "from-site", seconds: clamp(3 + text.length * 0.03, 3.5, 6.5), target }));
        break;
      }
      case "email.draft_created": {
        if (!id || !this.chars.has(id)) break;
        const reviewer = String(p.reviewer || "human");
        const rv = this.chars.get(reviewer);
        if (rv && reviewer !== id) {
          // the draft goes up to whoever must sign it off
          const author = this.chars.get(id)!;
          this.flyDraft(author, rv);
          author.face(rv.root.position, 3);
          rv.face(author.root.position, 4);
          this.stamp(id, `Draft for ${after.agents[reviewer]?.name ?? reviewer}`, "plain", 3.6);
          this.after(1.0, () => this.stamp(reviewer, "Reviewing a draft", "ceo", 3.6));
        } else this.stamp(id, "Draft · needs you", "signal", 5);
        break;
      }
      case "email.draft_decided": {
        const author = id && this.chars.has(id) ? id : null;
        if (!author) break;
        const ok = p.status === "approved";
        if (typeof p.by === "string" && this.chars.has(p.by) && p.by !== author) this.beam(p.by, author, 1.8, !ok);
        this.stamp(author, ok ? "Draft approved" : "Draft rejected", ok ? "good" : "signal", 4);
        if (!ok) this.chars.get(author)?.talk(0.6);
        break;
      }
      case "experiment.completed": {
        const subject = String(p.subject_agent ?? "");
        this.beam(id, subject, 2.4, false);
        if (this.chars.has(subject)) this.stamp(subject, "Experiment run", "ceo", 3.8);
        break;
      }
      case "case.opened": {
        const worth = typeof p.value_amount === "number" ? money(p.value_amount, p.value_currency) : "";
        const owner = typeof p.owner === "string" && p.owner ? p.owner : id;
        const byCheck = typeof p.by === "string" && p.by.startsWith("detector:");
        if (byCheck && this.chars.has(AUDITOR_ID) && owner && this.chars.has(owner)) {
          // the auditor drops the card on its owner's desk
          this.chars.get(AUDITOR_ID)!.talk(0.6);
          this.stamp(AUDITOR_ID, clip(p.by.slice("detector:".length).replace(/_/g, " "), 34), "money", 2.6);
          this.flyCard(this.charAt(AUDITOR_ID), this.charAt(owner), FAMILY_COLOR[caseFamily(String(p.case_type ?? ""))] ?? FAMILY_COLOR.other, () => {
            this.chars.get(owner)?.hop();
            this.stamp(owner, worth ? `Case · ${worth}` : "New case", "money", 3.6);
          });
        } else if (owner) {
          this.stamp(owner, worth ? `Case · ${worth}` : "Case opened", "money", 4.2);
          this.chars.get(owner)?.hop();
        }
        break;
      }
      case "case.updated": {
        const status = String(p.status || "").replace(/_/g, " ");
        const was = before.cases[p.case_id]?.ownerId ?? null;
        const now = after.cases[p.case_id]?.ownerId ?? null;
        if (!p.status && now && was && now !== was) {
          // a case changes hands (the overseer staffed its supplier, or released an owner): its card moves desks
          const c = after.cases[p.case_id];
          this.flyCard(this.charAt(was), this.charAt(now), FAMILY_COLOR[caseFamily(c?.type ?? "")] ?? FAMILY_COLOR.other, () => this.chars.get(now)?.hop());
          if (typeof p.by === "string" && this.chars.has(p.by)) this.beam(p.by, now, 1.4, false);
          break;
        }
        if (id && status) this.stamp(id, status, /resolv|done|closed/.test(status) ? "good" : "plain", 3.4);
        break;
      }
      case "detector.ran": {
        const aud = this.chars.get(AUDITOR_ID);
        if (!aud) break;
        aud.hop();
        aud.talk(1.2);
        const found = Number(p.findings) || 0, fresh = Number(p.new_cases) || 0, gone = Number(p.gone) || 0;
        this.stamp(AUDITOR_ID, `${found} finding${found === 1 ? "" : "s"}${fresh ? ` · ${fresh} new` : ""}`, fresh ? "money" : "plain", 4);
        if (gone) {
          // findings no longer in the data: their cards come back to the auditor
          this.after(0.6, () => this.stamp(AUDITOR_ID, `${gone} gone from the data`, "good", 3.6));
          const hq = this.sites.get("hq");
          for (let i = 0; i < Math.min(gone, 4); i++)
            this.flyCard(() => (hq ? hq.centre.clone().setY(1.4) : null), this.charAt(AUDITOR_ID), FAMILY_COLOR.other);
        }
        break;
      }
      case "mail.checked": {
        const pass = p.verdict === "pass";
        if (p.stage !== "checker" && pass) break;
        const writer = id && this.chars.has(id) ? id : null;
        const reasons = clip(p.reasons, 140);
        this.toMailDesk(writer, pass, () => {
          if (!writer) return;
          this.chars.get(writer)?.hop();
          this.say(this.tags.get(writer), { text: reasons || "Sent back without a reason", head: p.stage === "hard" ? "a rule stopped it" : "the mail desk sent it back", cls: "to-you", seconds: clamp(3 + reasons.length * 0.03, 3.5, 6.5), target: writer ? { kind: "agent", id: writer } : null });
        });
        if (!writer && this.chars.has(MAILDESK_ID)) this.stamp(MAILDESK_ID, pass ? "Passed" : "Sent back", pass ? "good" : "signal", 2.6);
        break;
      }
      case "eval.calibrated": {
        const jid = JUROR(String(p.judge ?? ""));
        if (!this.chars.has(jid)) break;
        this.chars.get(jid)!.hop();
        this.stamp(jid, p.calibrated ? "Calibrated · trusted" : `In training · ${pct(typeof p.tpr === "number" ? p.tpr : null)} / ${pct(typeof p.tnr === "number" ? p.tnr : null)}`, p.calibrated ? "good" : "plain", 4.4);
        break;
      }
      case "overseer.woke": {
        if (!id || !this.chars.has(id)) break;
        const reasons = Array.isArray(p.reasons) ? p.reasons.map((r: unknown) => String(r).split(":")[0]) : [];
        this.chars.get(id)!.hop();
        this.stamp(id, "Woke up", "ceo", 3.2);
        this.say(this.tags.get(id), { text: clip(reasons.join(" · "), 110) || "A look at the company", head: "looking at", cls: "", seconds: 4.5, target: { kind: "agent", id } });
        break;
      }
      case "overseer.note": {
        if (!id || !this.chars.has(id)) break;
        const text = clip(p.text, 140);
        this.chars.get(id)!.talk(1.5);
        this.say(this.tags.get(id), { text, head: "note to you", cls: "to-you", seconds: clamp(3 + text.length * 0.03, 4, 7), target: { kind: "agent", id } });
        break;
      }
      case "approval.requested":
        if (id) this.stamp(id, "Decision request sent", "signal", 4.2);
        break;
      case "worker.started": {
        // a short-lived worker (D-031): a small ball next to what its task is about, gone when it reports back
        const wid = String(p.worker_id ?? "");
        if (!wid || this.chars.has(wid)) break;
        const c = typeof p.case_id === "number" ? after.cases[p.case_id] : undefined;
        const parentLoc = id && after.agents[id] ? after.agents[id].location : "hq";
        const where = c ? placeOfCase(after, c) : parentLoc;
        const w: AgentState = {
          id: wid, name: "Worker", title: clip(p.objective, 60), role: "worker", tier: "junior", model: null,
          managerId: id ?? null, accessory: "antenna", color: "#a7b4c2", version: 1, location: where,
          activity: clip(p.objective, 60), thinking: true, tool: "read_document", hiredBy: id ?? "", costUsd: 0, turns: 0,
          traceUrl: null,
        };
        const ch = this.addChar(w, after);
        ch.appear(false);
        if (id) this.beam(id, wid, 1.2, false);
        break;
      }
      case "worker.finished": {
        const wid = String(p.worker_id ?? "");
        if (!this.chars.has(wid)) break;
        this.stamp(wid, p.status === "done" ? "Reported back" : String(p.status || "stopped"), p.status === "done" ? "good" : "signal", 1.6);
        if (id && this.chars.has(id)) this.beam(wid, id, 1.2, p.status !== "done");
        this.after(1.4, () => this.removeChar(wid, "fade"));
        break;
      }
      case "document.indexed": {
        const ch = this.chars.get(INTAKE_ID);
        if (!ch) break;
        if (this.intakeIdle) {
          this.intakeIdle = null;
          this.send(INTAKE_ID, "archive");
        }
        ch.talk(0.5);
        if (Number(p.unverified) > 0) this.stamp(INTAKE_ID, `${p.unverified} record${Number(p.unverified) > 1 ? "s" : ""} not in the source`, "signal", 3.2);
        else if (p.via === "vision") this.stamp(INTAKE_ID, "Scan read", "plain", 2.2);
        break;
      }
      case "approval.decided":
        if (id) this.stamp(id, String(p.status || "decided"), p.status === "approved" ? "good" : "signal", 3.6);
        break;
      case "review.completed": {
        const subject = String(p.subject_agent ?? "");
        this.beam(id, subject, 3.2, false);
        if (this.chars.has(subject)) this.stamp(subject, `Review · ${clip(p.verdict, 22)}`, "ceo", 4.4);
        break;
      }
      case "eval.created":
        if (id) this.stamp(id, `New check · ${clip(String(p.name || "").replace(/_/g, " "), 26)}`, "ceo", 4);
        break;
      case "eval.scored": {
        const subject = String(p.subject_agent ?? "");
        const v = typeof p.value === "number" ? (Math.abs(p.value) <= 1 ? p.value.toFixed(2) : String(p.value)) : "";
        this.beam(id, subject, 1.8, false);
        if (this.chars.has(subject)) this.stamp(subject, `${clip(String(p.name || "score").replace(/_/g, " "), 22)} ${v}`, "ceo", 3.8);
        this.chars.get(JUROR(String(p.name ?? "")))?.hop(); // the juror who scored it
        break;
      }
      case "memory.added":
        if (id) this.stamp(id, p.scope === "company" ? "Shared a lesson" : "Noted", "quiet", 2.4);
        break;
      case "document.read":
      case "table.loaded": {
        // a file read for the first time travels from where it belongs to the data room's shelves
        const fresh = e.type === "document.read" ? p.first === true : !p.reloaded;
        const from = typeof p.place === "string" ? this.sites.get(p.place) : undefined;
        const shelf = this.sites.get("archive");
        if (!fresh || !from || !shelf || from === shelf || this.now - this.lastFiling < 0.7) break;
        this.lastFiling = this.now;
        const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.03, 0.7), matte(e.type === "table.loaded" ? 0x8fb7d9 : C.paper, 0.8));
        sheet.castShadow = true;
        const a = from.centre.clone().setY(1.6), b = shelf.centre.clone().setY(2.0);
        this.flight(sheet, () => tmp.copy(a), () => tmp2.copy(b), 1.4, 3, () => this.bump(shelf));
        break;
      }
      case "workspace.synced": {
        const n = (p.added || 0) + (p.changed || 0) + (p.removed || 0);
        const site = this.sites.get("archive");
        if (!n || !site) break;
        const at = site.centre.clone().setY(0.1);
        at.x += 1.9;
        at.z += 1.6;
        this.dropCrate(this.makeCrate(1.1), at.clone().setY(18), at, 1.1, () => this.bump(site));
        this.after(1.1, () => this.siteStamp("archive", `New data · ${n} file${n === 1 ? "" : "s"}`, "plain", 4));
        break;
      }
      case "place.discovered":
        if (after.places[p.place] && !before.places[p.place]) this.siteStamp(p.place, "Found", "plain", 3);
        break;
    }
    // the camera looks at what matters
    switch (e.type) {
      case "case.opened": {
        const c = after.cases[p.case_id];
        const plant = c?.customerId ? `customer:${c.customerId}` : null;
        if (c && isShortage(c.type) && plant && this.sites.has(plant)) {
          // a part is going to run out: the plant it would stop says so, and the camera goes there
          const s = shortages(after, c.customerId!).find((x) => x.c.id === c.id);
          this.siteStamp(plant, s ? `${s.part || "A part"} ${outIn(s.days)}` : "Shortage ahead", "signal", 5);
          this.lookAt(this.siteSpot(plant), 6, 6);
          break;
        }
        this.lookAt(c ? this.siteSpot(placeOfCase(after, c)) : this.agentSpot(id), 5, 6);
        break;
      }
      case "email.received":
        this.lookAt(this.siteSpot(String(p.party ?? "")) ?? this.agentSpot(id), 5, 6);
        break;
      case "approval.requested":
        this.lookAt(this.agentSpot(id), 5, 5);
        break;
      case "email.draft_created":
        if (!p.reviewer || p.reviewer === "human") this.lookAt(this.agentSpot(id), 5, 5);
        break;
      case "agent.hired":
        this.lookAt(this.agentSpot(p.agent?.id), 4, 5);
        break;
      case "overseer.woke":
      case "overseer.note":
        this.lookAt(this.agentSpot(id), 4, 4);
        break;
      case "place.discovered":
        if (after.places[p.place] && !before.places[p.place]) this.lookAt(this.siteSpot(p.place), 4, 5);
        break;
      case "workspace.synced":
        if ((p.added || 0) + (p.changed || 0) + (p.removed || 0)) this.lookAt(this.siteSpot("archive"), 3, 4);
        break;
      case "email.sent":
        this.lookAt(this.siteSpot(String(p.party ?? "")), 3, 4);
        break;
    }

    // whoever the event is about shows its new line of work
    const touched = id && after.agents[id] ? after.agents[id] : null;
    if (touched && this.chars.has(touched.id)) this.syncTag(touched, after);
    if (e.type.startsWith("approval.") || e.type === "objective.updated") for (const a of Object.values(after.agents)) if (this.chars.has(a.id)) this.syncTag(a, after);
  }

  /* ---------- acts ---------- */

  private makeCrate(size: number): THREE.Group {
    const g = new THREE.Group();
    const box = carton(size, size, size);
    box.position.y = size / 2;
    const tape = new THREE.Mesh(new THREE.BoxGeometry(size * 0.24, 0.02, size + 0.02), matte(C.tape));
    tape.position.y = size + 0.011;
    const side = new THREE.Mesh(new THREE.BoxGeometry(size * 0.24, size * 0.36, size + 0.02), matte(C.tape));
    side.position.y = size * 0.83;
    g.add(box, tape, side);
    return g;
  }

  private hire(a: AgentState, state: WorldState, by: unknown) {
    if (this.chars.has(a.id)) this.removeChar(a.id, "now");
    const ch = this.addChar(a, state);
    const boss = typeof by === "string" ? this.chars.get(by) : undefined;
    const spot = ch.root.position.clone();
    if (spot.y > 3 || !boss) {
      // nobody above to send it down: it simply arrives
      ch.hide();
      if (spot.y <= 3) {
        const crate = this.makeCrate(ch.sizeTo * 2.3);
        this.dropCrate(crate, spot.clone().setY(22), spot, 0.85, () => { ch.appear(); ch.hop(); });
      } else ch.appear();
      this.stamp(a.id, "Joined", "plain", 3.2);
      return;
    }
    ch.hide();
    const from = boss.centre(new THREE.Vector3());
    this.beam(by as string, a.id, 2.3, false);
    const crate = this.makeCrate(ch.sizeTo * 2.3);
    this.dropCrate(crate, from, spot, 1.25, () => { ch.appear(); ch.hop(); });
    boss.hop();
    this.stamp(a.id, "Hired", "good", 4.2);
  }

  /** A crate comes down, lands with a bump, and folds away to show what was inside. */
  private dropCrate(crate: THREE.Group, from: THREE.Vector3, to: THREE.Vector3, seconds: number, opened: () => void) {
    this.scene.add(crate);
    crate.position.copy(from);
    let t = 0, done = false;
    this.fx.push((dt) => {
      t += dt;
      const k = clamp(t / seconds, 0, 1);
      if (k < 1) {
        const e = k * k;
        crate.position.lerpVectors(from, to, easeInOut(k));
        crate.position.y = lerp(from.y, to.y, e);
        crate.scale.setScalar(0.35 + 0.65 * easeOut(k * 1.6));
        crate.rotation.y = (1 - k) * 2.4;
        return false;
      }
      const after = t - seconds;
      if (!done) { done = true; opened(); }
      const s = clamp(after / 0.45, 0, 1);
      crate.position.copy(to);
      crate.rotation.y = 0;
      crate.scale.set(1 + s * 0.5, Math.max(0.001, 1 - easeOut(s)), 1 + s * 0.5);
      if (s >= 1) {
        this.scene.remove(crate);
        return true;
      }
      return false;
    });
  }

  private fire(id: string, by: unknown) {
    const ch = this.chars.get(id);
    if (!ch) return;
    this.beam(by, id, 2.2, true);
    this.stamp(id, "Let go", "signal", 2.6);
    const tag = this.tags.get(id);
    const at = ch.root.position.clone();
    this.chars.delete(id);
    this.release(id);
    if (this.hovered === id) this.hovered = null;
    const crate = this.makeCrate(ch.sizeTo * 2.5);
    this.scene.add(crate);
    let t = 0, packed = false;
    this.fx.push((dt) => {
      t += dt;
      if (t < 0.6) {
        // the crate comes down over it
        const k = easeInOut(t / 0.6);
        crate.position.set(at.x, lerp(at.y + 9, at.y, k * k), at.z);
        crate.scale.setScalar(1);
        return false;
      }
      if (!packed) {
        packed = true;
        this.scene.remove(ch.root);
        ch.dispose();
        tag?.el.remove();
        this.tags.delete(id);
      }
      const k = clamp((t - 1.0) / 1.5, 0, 1);
      if (t < 1.0) {
        const b = Math.sin(((t - 0.6) / 0.4) * Math.PI);
        crate.scale.set(1 + b * 0.08, 1 - b * 0.1, 1 + b * 0.08);
        return false;
      }
      crate.position.y = at.y + k * k * 26;
      crate.rotation.y = k * 2;
      crate.scale.setScalar(1 - k * 0.5);
      if (k >= 1) {
        this.scene.remove(crate);
        return true;
      }
      return false;
    });
  }

  /** The CEO's light: a cone from whoever acts down onto whoever it concerns. */
  private beam(from: unknown, to: unknown, seconds: number, sharp: boolean) {
    const a = typeof from === "string" ? this.chars.get(from) : undefined;
    const b = typeof to === "string" ? this.chars.get(to) : undefined;
    if (!a || !b || a === b) return;
    // several acts on the same agent in one breath share one light
    const key = `${from}>${to}`;
    const running = this.beams.get(key);
    if (running) {
      running.total = Math.max(running.total, running.t + seconds * 0.8);
      return;
    }
    const life = { t: 0, total: seconds };
    this.beams.set(key, life);
    const geo = new THREE.CylinderGeometry(0.12, 1, 1, 28, 1, true);
    geo.translate(0, -0.5, 0);
    const mat = new THREE.MeshBasicMaterial({ color: sharp ? 0xfff6cf : C.beam, transparent: true, opacity: 0, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending });
    const cone = new THREE.Mesh(geo, mat);
    const pool = new THREE.Mesh(new THREE.CircleGeometry(1, 36), mat.clone());
    pool.rotation.x = -Math.PI / 2;
    this.scene.add(cone, pool);
    this.dimTo += 1;
    const up = new THREE.Vector3(0, -1, 0);
    this.fx.push((dt) => {
      life.t += dt;
      const t = life.t;
      const left = life.total - t;
      if (left <= 0) {
        this.scene.remove(cone, pool);
        geo.dispose(); mat.dispose(); pool.geometry.dispose(); (pool.material as THREE.Material).dispose();
        this.dimTo = Math.max(0, this.dimTo - 1);
        this.beams.delete(key);
        return true;
      }
      const src = a.centre(tmp);
      const dst = b.root.position;
      const dir = tmp2.copy(dst).sub(src);
      const len = dir.length();
      cone.position.copy(src);
      cone.quaternion.setFromUnitVectors(up, dir.normalize());
      const w = b.radius * (sharp ? 1.25 : 2.3);
      cone.scale.set(w, len, w);
      const fade = Math.min(1, t * 4) * Math.min(1, left * 2.5);
      const flick = sharp ? 0.75 + 0.25 * Math.sin(t * 46) : 1;
      mat.opacity = (sharp ? 0.34 : 0.24) * fade * flick;
      pool.position.set(dst.x, dst.y + 0.13, dst.z);
      pool.scale.setScalar(w * 1.02);
      (pool.material as THREE.MeshBasicMaterial).opacity = 0.3 * fade * flick;
      return false;
    });
  }

  private message(from: string, to: string, preview: string, kind: unknown) {
    if (kind === "wake" || from === "system") return;
    const a = this.chars.get(from);
    const b = this.chars.get(to);
    const text = clip(preview, 120);
    const hold = clamp(2.6 + text.length * 0.035, 3.2, 6.5);
    if (a) {
      const head = to === "human" ? "to you" : this.tags.has(to) ? `to ${this.tags.get(to)!.name.textContent}` : "";
      this.say(this.tags.get(from), { text, head, cls: to === "human" ? "to-you" : "", seconds: hold, target: { kind: "agent", id: to !== "human" && this.chars.has(to) ? to : from } });
      a.talk(Math.min(hold, 3));
      if (b) a.face(b.root.position, hold);
    } else if (from === "human" && b) {
      this.say(this.tags.get(to), { text, head: "from you", cls: "from-you", seconds: hold, target: { kind: "agent", id: to } });
      b.hop();
    }
    if (a && b) {
      b.face(a.root.position, hold);
      if (a.root.position.distanceTo(b.root.position) > 4.5) this.flyNote(a, b);
    }
  }

  /** Clicking a bubble opens the whole story behind it. */
  private wireBubble(tag: Tag) {
    const b = tag.bubble!;
    b.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const t = b.dataset.target ? (JSON.parse(b.dataset.target) as WorldTarget) : null;
      if (t) this.hooks.onOpen?.(t);
    });
  }

  /** Speak through a tag's bubble; if it is already speaking, wait in line (the line stays short). */
  private say(tag: Tag | undefined, line: Say, story = false) {
    if (!tag?.bubble || !line.text) return;
    if (this.story && !story) return; // while a case is followed, live chatter keeps quiet
    const q = tag.queue!;
    if ((tag.bubbleUntil ?? 0) > this.now) {
      q.push(line);
      while (q.length > 2) q.shift(); // old news gives way
      return;
    }
    this.showBubble(tag, line);
  }

  private showBubble(tag: Tag, line: Say) {
    const b = tag.bubble!;
    b.className = `bubble on ${line.cls}${line.target ? " can-open" : ""}`;
    b.replaceChildren();
    if (line.head) el("span", "bubble-head", b).textContent = line.head;
    el("span", "bubble-text", b).textContent = line.text;
    b.dataset.target = line.target ? JSON.stringify(line.target) : "";
    b.title = line.target ? "Open the whole conversation" : "";
    b.style.animation = "none";
    void b.offsetWidth;
    b.style.animation = "";
    // a queue in waiting speeds the current line up a little
    const secs = tag.queue!.length ? Math.max(2.2, line.seconds * 0.7) : line.seconds;
    const until = this.now + secs;
    tag.bubbleUntil = until;
    this.after(secs, () => {
      if (tag.bubbleUntil !== until) return;
      const next = tag.queue!.shift();
      if (next) this.showBubble(tag, next);
      else {
        b.classList.remove("on");
        tag.bubbleUntil = 0;
      }
    });
  }

  private hush(tag: Tag) {
    if (!tag.bubble) return;
    tag.bubble.classList.remove("on");
    tag.bubbleUntil = 0;
    tag.queue = [];
  }

  /* ---------- the world follows the state: office size, data pile, alarms, case pins ---------- */

  private syncWorld(state: WorldState, instant: boolean) {
    const hq = this.sites.get("hq");
    hq?.setDesks?.(
      state.desks.map((d) => ({ color: this.chars.get(d.id)?.look.color ?? "#cbbf9f", vacant: d.vacant })),
      this.now,
      instant,
    );
    this.syncKnowledge(state, instant);
    this.syncIntake(state);
    this.syncStandIns(state, instant);

    // open cases: pins over the place each one is about, and a count on its label
    const want = new Map<number, string>();
    for (const c of Object.values(state.cases)) if (isOpen(c)) want.set(c.id, placeOfCase(state, c));
    for (const [id, pin] of this.pins)
      if (pin.leaving < 0 && (want.get(id) !== pin.place || !this.sites.has(pin.place))) {
        pin.leaving = instant ? this.now - 10 : this.now;
        if (!instant && want.has(id) === false) this.siteStamp(pin.place, "Case closed", "good", 3);
      }
    const perPlace = new Map<string, number[]>();
    for (const [id, place] of want) if (this.sites.has(place)) perPlace.set(place, [...(perPlace.get(place) || []), id]);
    for (const [place, ids] of perPlace) {
      ids.sort((a, b) => a - b);
      ids.forEach((id, slot) => {
        const live = this.pins.get(id);
        if (live && live.leaving < 0) {
          live.slot = slot;
          return;
        }
        const c = state.cases[id];
        const pin = this.makePin(place, slot, caseFamily(c.type), c.amount != null, instant);
        pin.head.userData.caseId = id;
        this.pins.set(id, pin);
      });
    }
    for (const [id, tag] of this.siteTags) {
      const n = perPlace.get(id)?.length ?? 0;
      const covered = Object.values(state.coverage).some((c) => c.places.some((p) => p.id === id));
      if (id !== "archive" && id !== "jury" && !covered) {
        const country = state.places_meta[id]?.country ?? "";
        if (tag.sub.textContent !== country) tag.sub.textContent = country;
        tag.sub.classList.toggle("on", !!country);
      }
      const text = n ? `${n} open case${n === 1 ? "" : "s"}` : "";
      if (tag.badge.textContent !== text) tag.badge.textContent = text;
      tag.badge.classList.toggle("on", n > 0);
      tag.badge.onclick = n ? () => this.hooks.onOpen?.({ kind: "cases", caseId: perPlace.get(id)![0] }) : null;
    }

    // a customer's plant raises its alarm when its supply is at risk
    for (const site of this.sites.values()) {
      if (site.kind !== "customer" || !site.setAlarm) continue;
      const cid = site.id.slice("customer:".length);
      const caseRisk = Object.values(state.cases).some((c) => isOpen(c) && caseFamily(c.type) === "supply" && placeOfCase(state, c) === site.id);
      const goalRisk = Object.values(state.objectives).some((o) => o.customerId === cid && o.status === "waiting" && isLiveObjective(o.status) && SUPPLY_WORDS.test(o.title));
      // Shortage Radar (D-043): the first part to run out, counted down in days
      const short = shortages(state, cid);
      site.setAlarm(caseRisk || goalRisk || short.length > 0);
      const tag = this.siteTags.get(site.id);
      tag?.badge.classList.toggle("risk", caseRisk || goalRisk || short.length > 0);
      if (tag) {
        const first = short[0];
        const text = first ? `Line at risk · ${first.part || "a part"} ${outIn(first.days)}${short.length > 1 ? ` · +${short.length - 1} more` : ""}` : "";
        if (tag.radar.textContent !== text) tag.radar.textContent = text;
        tag.radar.classList.toggle("on", !!first);
        tag.radar.classList.toggle("urgent", !!first && first.days <= 7);
        tag.radar.onclick = first ? () => this.hooks.onOpen?.({ kind: "story", caseId: first.c.id }) : null;
        tag.radar.title = short.map((x) => `${x.part || x.c.title}: ${outIn(x.days)}${x.supplier ? ` (supplier ${x.supplier})` : ""}`).join("\n");
      }
    }
  }

  /** The data room's contents and its label: files given, share read, what was learned. */
  private syncKnowledge(state: WorldState, instant: boolean) {
    // the workspace's own count when we have it (live); otherwise what the events tell (replay)
    const cov = Object.values(state.coverage);
    let files: number, read: number, unseen: number | undefined, notes: number;
    if (cov.length) {
      files = cov.reduce((a, c) => a + c.totals.files, 0);
      read = cov.reduce((a, c) => a + c.totals.opened, 0);
      unseen = cov.reduce((a, c) => a + c.totals.unseen + c.totals.stale, 0);
      notes = cov.reduce((a, c) => a + c.knowledge.kb_entries + c.knowledge.agent_memories, 0);
      for (const c of cov)
        for (const p of c.places) {
          this.sites.get(p.id)?.setStack?.(p.files, p.opened, p.unseen + p.stale);
          const tag = this.siteTags.get(p.id);
          if (tag) {
            const country = state.places_meta[p.id]?.country;
            const line = [country, `${p.opened} of ${p.files} files read`].filter(Boolean).join(" · ");
            if (tag.sub.textContent !== line) tag.sub.textContent = line;
            tag.sub.classList.add("on");
          }
        }
    } else {
      files = Object.values(state.files).reduce((a, b) => a + b, 0);
      read = Object.keys(state.docsRead).length;
      notes = state.notes;
    }
    this.sites.get("archive")?.setKnowledge?.({ files, read, unseen, drops: state.dataDrops, notes }, this.now, instant);
    const tag = this.siteTags.get("archive");
    if (!tag) return;
    const parts: string[] = [];
    if (files) parts.push(`${files} files`, `${Math.min(100, Math.round((read / files) * 100))}% understood`);
    else if (read) parts.push(`${read} read`);
    if (unseen) parts.push(`${unseen} new`);
    if (notes) parts.push(`${notes} learned`);
    const line = parts.join(" · ");
    if (tag.sub.textContent !== line) tag.sub.textContent = line;
    tag.sub.classList.toggle("on", !!line);
  }

  /** Counts arrived from outside the event stream (files in a workspace). */
  snapKnowledge(state: WorldState) {
    this.syncKnowledge(state, true);
  }

  private makePin(place: string, slot: number, family: string, valued: boolean, instant: boolean): Pin {
    const g = new THREE.Group();
    const r = valued ? 0.34 : 0.24;
    const head = new THREE.Mesh(new THREE.SphereGeometry(r, 18, 14), new THREE.MeshStandardMaterial({ color: FAMILY_COLOR[family] ?? FAMILY_COLOR.other, roughness: 0.45 }));
    head.position.y = 1.1;
    head.castShadow = true;
    const needle = new THREE.Mesh(new THREE.CylinderGeometry(0.03, 0.005, 1.1, 6), matte(0xc9c9c9, 0.3));
    needle.position.y = 0.55;
    g.add(head, needle);
    this.scene.add(g);
    return { g, head, place, slot, born: instant ? -100 : this.now, leaving: -1 };
  }

  private tickPins(t: number) {
    for (const [id, pin] of this.pins) {
      const site = this.sites.get(pin.place);
      if (!site) {
        this.scene.remove(pin.g);
        this.pins.delete(id);
        continue;
      }
      // a ring of pins stuck into the roof line, front first
      const ring = Math.floor(pin.slot / 6);
      const a = -Math.PI / 2 + ((pin.slot % 6) - 2.5) * 0.48 + ring * 0.24;
      const rad = Math.min(2.3, site.radius * 0.55) + ring * 0.7;
      const base = site.labelAt;
      pin.g.position.set(base.x + Math.cos(a) * rad, base.y - 1.9 + Math.sin(t * 1.6 + pin.slot) * 0.06, base.z - Math.sin(a) * rad * 0.55 + 0.6);
      if (pin.leaving >= 0) {
        const k = clamp((this.now - pin.leaving) / 0.5, 0, 1);
        pin.g.position.y += k * 3;
        pin.g.scale.setScalar(Math.max(0.001, 1 - k));
        if (k >= 1) {
          this.scene.remove(pin.g);
          pin.g.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
          this.pins.delete(id);
        }
      } else if (pin.born > -50) {
        const k = clamp((this.now - pin.born) / 0.7, 0, 1);
        pin.g.position.y += (1 - easeOut(k)) * 6;
        pin.g.scale.setScalar(Math.max(0.001, overshoot(k)));
        if (k >= 1) pin.born = -100;
      }
    }
  }

  private flyNote(a: Character, b: Character) {
    const note = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.05, 0.62), matte(a.look.color || 0xf7d94c, 0.8));
    note.castShadow = true;
    this.flight(note, () => a.centre(tmp), () => b.centre(tmp2), 0.95, 3.2, () => b.hop());
  }

  /** A sheet of paper with a red pen line: the draft going to its reviewer. */
  private flyDraft(a: Character, b: Character) {
    const g = new THREE.Group();
    const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.78, 0.04, 1.05), matte(C.paper, 0.8));
    sheet.castShadow = true;
    g.add(sheet);
    for (let i = 0; i < 4; i++) {
      const line = new THREE.Mesh(new THREE.BoxGeometry(i === 3 ? 0.3 : 0.55, 0.045, 0.05), matte(C.ink));
      line.position.set(i === 3 ? -0.12 : 0, 0.004, -0.33 + i * 0.2);
      g.add(line);
    }
    this.flight(g, () => a.centre(tmp), () => b.centre(tmp2), 1.3, 3.4, () => b.hop());
  }

  private letter(agentId: string, party: string, out: boolean, subject: string) {
    const ch = this.chars.get(agentId);
    const site = this.sites.get(party);
    if (!ch || !site) return;
    const env = new THREE.Group();
    const body = new THREE.Mesh(new THREE.BoxGeometry(1.25, 0.07, 0.85), matte(C.paper, 0.8));
    body.castShadow = true;
    const flapShape = new THREE.Shape();
    flapShape.moveTo(-0.62, 0.42);
    flapShape.lineTo(0, -0.08);
    flapShape.lineTo(0.62, 0.42);
    const flapLine = new THREE.Line(new THREE.BufferGeometry().setFromPoints(flapShape.getPoints().map((q) => new THREE.Vector3(q.x, 0.04, -q.y))), new THREE.LineBasicMaterial({ color: C.ink }));
    const seal = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.03, 14), matte(C.signal));
    seal.position.set(0, 0.045, 0.06);
    env.add(body, flapLine, seal);
    const atAgent = () => ch.centre(tmp);
    const atSite = () => tmp2.copy(site.mailAt);
    const dist = ch.root.position.distanceTo(site.mailAt);
    const secs = clamp(dist / 9, 1.3, 2.4);
    const label = el("div", "tag flyer", this.layer);
    const stack = el("div", "tag-stack", label);
    const chip = el("div", `chip mail ${out ? "out" : "in"}`, stack);
    chip.innerHTML = iconSvg("mail", 12);
    el("span", "", chip).textContent = clip(subject, 44) || (out ? "Mail out" : "Mail in");
    const flyer: Tag = { el: label, anchor: (o) => o.copy(env.position).setY(env.position.y + 0.7), stamps: stack, depthBias: 500 };
    this.flyers.push(flyer);
    const end = () => {
      label.remove();
      this.flyers = this.flyers.filter((f) => f !== flyer);
      if (out) this.bump(site);
      else ch.hop();
    };
    this.flight(env, out ? atAgent : atSite, out ? atSite : atAgent, secs, Math.max(3.5, dist * 0.32), end);
    if (out) ch.talk(0.8);
    else this.bump(site);
  }

  /** Something small travels in an arc from one moving point to another. */
  private flight(obj: THREE.Object3D, from: () => THREE.Vector3, to: () => THREE.Vector3, seconds: number, height: number, done: () => void) {
    this.scene.add(obj);
    const a = new THREE.Vector3(), b = new THREE.Vector3();
    obj.position.copy(from());
    let t = 0;
    this.fx.push((dt) => {
      t += dt;
      const k = clamp(t / seconds, 0, 1);
      if (k >= 1) {
        this.scene.remove(obj);
        obj.traverse((o) => (o as THREE.Mesh).geometry?.dispose());
        done();
        return true;
      }
      a.copy(from());
      b.copy(to());
      const e = easeInOut(k);
      obj.position.lerpVectors(a, b, e);
      obj.position.y += Math.sin(Math.PI * e) * height;
      obj.rotation.set(Math.sin(k * Math.PI) * 0.5, Math.atan2(b.x - a.x, b.z - a.z), Math.sin(k * 9) * 0.12);
      obj.scale.setScalar(Math.min(1, k * 6, (1 - k) * 6 + 0.25));
      return false;
    });
  }

  /** A building takes a little knock: mail has landed, or left. */
  private bump(site: Site) {
    let t = 0;
    this.fx.push((dt) => {
      t += dt;
      const k = clamp(t / 0.5, 0, 1);
      const b = Math.sin(k * Math.PI);
      site.group.scale.set(1 + b * 0.04, 1 - b * 0.07, 1 + b * 0.04);
      if (k >= 1) site.group.scale.setScalar(1);
      return k >= 1;
    });
  }

  private stamp(agentId: string, text: string, tone: string, seconds: number) {
    const tag = this.tags.get(agentId);
    if (tag) this.pushStamp(tag, text, tone, seconds);
  }
  private siteStamp(placeId: string, text: string, tone: string, seconds: number) {
    const tag = this.siteTags.get(placeId);
    if (tag) this.pushStamp(tag, text, tone, seconds);
  }
  private pushStamp(tag: Tag, text: string, tone: string, seconds: number) {
    const s = el("div", `stamp tone-${tone}`);
    s.textContent = text;
    s.style.setProperty("--tilt", `${(Math.random() * 6 - 3).toFixed(1)}deg`);
    tag.stamps.prepend(s);
    while (tag.stamps.children.length > 3) tag.stamps.lastElementChild!.remove();
    this.after(seconds, () => {
      s.classList.add("out");
      this.after(0.3, () => s.remove());
    });
  }

  private after(seconds: number, fn: () => void) {
    this.timers.push({ at: this.now + seconds, fn });
  }

  /* ---------- following one case ---------- */

  private storyGoal = { target: new THREE.Vector3(), dist: 34 };

  /* The director's camera: when something that matters happens, look at it for a moment,
     then go back to the overview. Only while the camera is ours (auto) and no case is followed. */
  private lastFiling = -10;
  private focus: { target: THREE.Vector3; dist: number; until: number; weight: number } | null = null;

  private lookAt(pos: THREE.Vector3 | null | undefined, weight: number, seconds: number) {
    if (!pos || this.story || !this.auto) return;
    const t = this.clock.elapsedTime;
    const busy = this.focus && t < this.focus.until;
    // a bigger moment may cut in; a smaller one waits its turn (and is simply skipped)
    if (busy && weight <= this.focus!.weight) return;
    const hold = this.speed > 4 ? Math.min(seconds, 2.6) : seconds;
    this.focus = { target: pos.clone().setY(1.4), dist: 30, until: t + hold, weight };
  }

  private siteSpot(place: string): THREE.Vector3 | null {
    const site = this.sites.get(place);
    return site ? site.centre.clone() : null;
  }

  private agentSpot(id: string | null | undefined): THREE.Vector3 | null {
    const ch = id ? this.chars.get(id) : undefined;
    return ch && ch.root.position.y < 3 ? ch.root.position.clone() : null;
  }

  /** Show one case as a path through the world, or (null) go back to the normal view. */
  follow(view: StoryView | null) {
    if (this.story) {
      const st = this.story;
      this.scene.remove(st.group);
      st.group.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        (m.material as THREE.Material | undefined)?.dispose?.();
      });
      for (const l of st.lights) this.scene.remove(l);
      st.tag.el.remove();
      this.story = null;
    }
    for (const t of this.tags.values()) t.el.classList.remove("faded");
    for (const t of this.siteTags.values()) t.el.classList.remove("faded");
    for (const p of this.pins.values()) p.g.visible = true;
    if (!view) {
      this.reframe();
      return;
    }
    const group = new THREE.Group();
    const perPlace = new Map<string, number>();
    const nodes: StoryNode[] = [];
    for (const beat of view.beats) {
      const place = this.sites.has(beat.place) ? beat.place : "hq";
      const k = perPlace.get(place) ?? 0;
      perPlace.set(place, k + 1);
      const pos = this.nodeSpot(place, k);
      const r = 0.2 + Math.min(0.22, Math.log2(beat.steps.length + 1) * 0.05);
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(r, 20, 14),
        new THREE.MeshStandardMaterial({ color: BEAT_COLOR[beat.kind], emissive: BEAT_COLOR[beat.kind], emissiveIntensity: 0.25, roughness: 0.4, transparent: true }),
      );
      mesh.position.copy(pos);
      mesh.userData.beat = beat.index;
      group.add(mesh);
      let arc: THREE.Mesh | null = null;
      const prev = nodes[nodes.length - 1];
      if (prev) {
        const a = prev.pos, b = pos;
        const lift = Math.min(6, 0.8 + a.distanceTo(b) * 0.22);
        const mid = a.clone().add(b).multiplyScalar(0.5);
        mid.y += lift;
        const curve = new THREE.QuadraticBezierCurve3(a.clone(), mid, b.clone());
        arc = new THREE.Mesh(
          new THREE.TubeGeometry(curve, 24, 0.045, 6, false),
          new THREE.MeshBasicMaterial({ color: BEAT_COLOR[beat.kind], transparent: true, opacity: 0.2, depthWrite: false }),
        );
        group.add(arc);
      }
      nodes.push({ beat, pos, mesh, arc });
    }
    const halo = new THREE.Mesh(new THREE.TorusGeometry(0.75, 0.06, 10, 40), new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9 }));
    halo.rotation.x = Math.PI / 2;
    group.add(halo);
    this.scene.add(group);
    // the places of the case stay lit while everything else goes dim
    const lights: THREE.PointLight[] = [];
    for (const id of view.places) {
      const site = this.sites.get(id);
      if (!site) continue;
      const l = new THREE.PointLight(0xfff1d6, 90, 16, 1.6);
      l.position.copy(site.centre).setY(7);
      this.scene.add(l);
      lights.push(l);
    }
    const tagEl = el("div", "tag story-tag", this.layer);
    const stack = el("div", "tag-stack", tagEl);
    const tag: Tag = { el: tagEl, anchor: (o) => o.copy(this.story?.nodes[this.story.at]?.pos ?? HUB).setY((this.story?.nodes[this.story.at]?.pos.y ?? 0) + 0.7), stamps: stack, depthBias: 3000 };
    this.story = { view, nodes, group, lights, halo, tag, at: -1 };
    const involved = new Set(view.participants);
    for (const [id, t] of this.tags) t.el.classList.toggle("faded", !involved.has(id));
    const lit = new Set(view.places);
    for (const [id, t] of this.siteTags) t.el.classList.toggle("faded", !lit.has(id));
    for (const [id, p] of this.pins) p.g.visible = id === view.caseId;
    this.auto = true;
    this.hooks.onAuto(true);
  }

  /** Where the k-th node at a place floats: an arc in front of the building, above head height. */
  private nodeSpot(place: string, k: number): THREE.Vector3 {
    const site = this.sites.get(place);
    const centre = site?.centre ?? HUB;
    const ring = Math.floor(k / 9);
    const a = Math.PI * (0.15 + ((k % 9) / 8) * 0.7) + ring * 0.17;
    const R = (place === "hq" ? 3.4 : Math.max(2.2, (site?.radius ?? 3) * 0.7)) + ring * 0.9;
    const y = (place === "hq" ? 3.3 : 2.6) + (k % 2) * 0.4 + ring * 0.55;
    return new THREE.Vector3(centre.x - Math.cos(a) * R, y, centre.z + Math.sin(a) * R * 0.55 + 0.8);
  }

  /** Move the story to one beat: the camera goes there and the people in it act it out. */
  focusBeat(index: number, play: boolean) {
    const st = this.story;
    if (!st || !st.nodes[index]) return;
    st.at = index;
    const node = st.nodes[index];
    st.nodes.forEach((n, i) => {
      const m = n.mesh.material as THREE.MeshStandardMaterial;
      m.opacity = i <= index ? 1 : 0.14;
      m.emissiveIntensity = i === index ? 0.9 : i < index ? 0.3 : 0.1;
      if (n.arc) (n.arc.material as THREE.MeshBasicMaterial).opacity = i <= index ? (i === index ? 0.95 : 0.55) : 0.12;
    });
    const b = node.beat;
    st.tag.stamps.replaceChildren();
    const chip = el("div", `story-chip kind-${b.kind}`, st.tag.stamps);
    chip.textContent = `${index + 1} · ${clip(b.title, 60)}`;
    this.storyGoal.target.copy(node.pos).setY(1.6);
    this.storyGoal.dist = 46;
    this.auto = true;
    this.hooks.onAuto(true);
    if (play) this.act(b, node.pos);
  }

  /** The people in a beat do it again, briefly, so the story reads as action, not a list. */
  private act(b: Beat, at: THREE.Vector3) {
    const first = b.steps[0];
    const actor = first?.actor && this.chars.has(first.actor) ? first.actor : null;
    const site = this.sites.get(b.place);
    const hold = 3.2;
    switch (b.kind) {
      case "evidence":
      case "work":
      case "discovered": {
        for (const id of b.actors) {
          const ch = this.chars.get(id);
          if (!ch) continue;
          ch.face(at, hold);
          ch.hop();
          if (b.kind !== "discovered") this.flyPaper(at, ch);
        }
        if (actor) this.stamp(actor, b.kind === "discovered" ? "Opened the case" : clip(first?.title, 34), b.kind === "discovered" ? "money" : "plain", hold);
        break;
      }
      case "talk": {
        for (const s of b.steps.slice(0, 3)) {
          const a = s.actor ? this.chars.get(s.actor) : undefined;
          const t = s.target ? this.chars.get(s.target) : undefined;
          if (a && t && a !== t) {
            this.flyNote(a, t);
            a.face(t.root.position, hold);
            t.face(a.root.position, hold);
          }
        }
        const s = b.steps.find((x) => x.kind !== "update") ?? first;
        if (s?.actor && this.tags.has(s.actor)) this.say(this.tags.get(s.actor), { text: clip(s.detail || s.title, 120), head: s.target_name ? `to ${s.target_name}` : "", cls: "", seconds: hold, target: null }, true);
        break;
      }
      case "review": {
        const r = b.steps.find((x) => x.kind === "review");
        if (r?.actor && r.target) this.beam(r.actor, r.target, 2.2, /reject/i.test(r.title || ""));
        if (r?.target) this.stamp(r.target, clip(r.title, 34), /reject/i.test(r.title || "") ? "signal" : "good", hold);
        break;
      }
      case "email_out":
        if (actor && site) this.letter(actor, b.place, true, first?.title || "Mail");
        break;
      case "email_in": {
        const owner = b.steps[0]?.target && this.chars.has(b.steps[0].target!) ? b.steps[0].target! : [...this.chars.keys()].find((id) => this.story?.view.participants.includes(id) && id !== "ceo");
        if (owner && site) this.letter(owner, b.place, false, first?.title || "Reply");
        this.after(1.0, () => this.say(this.siteTags.get(b.place), { text: clip(first?.detail || first?.title, 130), head: clip(first?.actor_name || "Reply", 40), cls: "from-site", seconds: 4.5, target: null }, true));
        break;
      }
      default:
        if (actor) this.stamp(actor, clip(first?.title, 34), "plain", hold);
    }
  }

  private flyPaper(from: THREE.Vector3, to: Character) {
    const sheet = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.03, 0.7), matte(C.paper, 0.8));
    sheet.castShadow = true;
    const start = from.clone();
    this.flight(sheet, () => tmp.copy(start), () => to.centre(tmp2), 1.1, 1.8, () => to.hop());
  }

  private tickStory(t: number) {
    const st = this.story!;
    const node = st.nodes[st.at];
    st.halo.visible = !!node;
    if (node) {
      st.halo.position.copy(node.pos);
      st.halo.rotation.z = t * 0.8;
      st.halo.scale.setScalar(1 + Math.sin(t * 4) * 0.08);
      (st.halo.material as THREE.MeshBasicMaterial).color.set(BEAT_COLOR[node.beat.kind]);
    }
    const { w, h } = this.size;
    st.tag.anchor(tmp).project(this.camera);
    st.tag.el.style.visibility = node && Math.abs(tmp.z) <= 1 ? "" : "hidden";
    st.tag.el.style.transform = `translate3d(${((tmp.x * 0.5 + 0.5) * w).toFixed(1)}px, ${((-tmp.y * 0.5 + 0.5) * h).toFixed(1)}px, 0)`;
    st.tag.el.style.zIndex = "4000";
  }

  /* ---------- camera ---------- */

  /** Choose the distance that keeps every place, and the sky, inside the free part of the view. */
  private reframe() {
    const pts: THREE.Vector3[] = [new THREE.Vector3(0, SKY_Y + 3.6, -3.4), new THREE.Vector3(0, 0, 5.2)];
    let minX = -8, maxX = 8, minZ = -9, maxZ = 6;
    for (const s of this.sites.values()) {
      if (s.leaving >= 0) continue;
      const r = s.radius;
      minX = Math.min(minX, s.centre.x - r); maxX = Math.max(maxX, s.centre.x + r);
      minZ = Math.min(minZ, s.centre.z - r * 0.8); maxZ = Math.max(maxZ, s.centre.z + r);
      for (const [dx, dz] of [[-r, 0], [r, 0], [0, -r * 0.8], [0, r]]) pts.push(new THREE.Vector3(s.centre.x + dx, 0, s.centre.z + dz));
      pts.push(s.labelAt.clone().setY(s.labelAt.y + 1.2));
    }
    const target = new THREE.Vector3((minX + maxX) / 2, 2.2, (minZ + maxZ) / 2 + 0.5);
    const cam = this.camera.clone();
    cam.clearViewOffset();
    cam.aspect = this.size.w / this.size.h;
    cam.updateProjectionMatrix();
    const free = clamp((this.size.w - this.insetTo) / this.size.w, 0.4, 1);
    const fits = (d: number) => {
      cam.position.copy(target).addScaledVector(this.camDir, d);
      cam.lookAt(target);
      cam.updateMatrixWorld();
      for (const p of pts) {
        tmp.copy(p).project(cam);
        if (Math.abs(tmp.x) > 0.94 * free || tmp.y > 0.86 || tmp.y < -0.93) return false;
      }
      return true;
    };
    let lo = 16, hi = 170;
    for (let i = 0; i < 16; i++) {
      const mid = (lo + hi) / 2;
      if (fits(mid)) hi = mid;
      else lo = mid;
    }
    this.goal.target.copy(target);
    this.goal.dist = hi;
  }

  recenter() {
    this.focus = null;
    this.auto = true;
    this.hooks.onAuto(true);
    this.reframe();
  }

  setInset(px: number) {
    if (px === this.insetTo) return;
    this.insetTo = px;
    this.reframe();
  }

  setSpeed(x: number) {
    this.speed = clamp(x, 0, 16);
  }

  setSelected(id: string | null) {
    this.selected = id;
    for (const [cid, ch] of this.chars) {
      ch.selected = cid === id;
      this.tags.get(cid)?.el.classList.toggle("selected", cid === id);
    }
  }

  private resize() {
    const w = Math.max(1, this.host.clientWidth), h = Math.max(1, this.host.clientHeight);
    this.size = { w, h };
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.lastInset = -1;
    this.camera.updateProjectionMatrix();
    this.reframe();
  }

  /* ---------- pointer ---------- */

  private pick(ev: PointerEvent): string | null {
    const r = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
    this.ray.setFromCamera(ndc, this.camera);
    const bodies = [...this.chars.values()].map((c) => c.bodyMesh);
    const hit = this.ray.intersectObjects(bodies, false)[0];
    return hit ? (hit.object.userData.agentId as string) : null;
  }

  private setHover(id: string | null) {
    if (id === this.hovered) return;
    if (this.hovered) {
      const c = this.chars.get(this.hovered);
      if (c) c.hovered = false;
      this.tags.get(this.hovered)?.el.classList.remove("hover");
    }
    this.hovered = id;
    if (id) {
      const c = this.chars.get(id);
      if (c) c.hovered = true;
      this.tags.get(id)?.el.classList.add("hover");
    }
    this.renderer.domElement.style.cursor = id ? "pointer" : "";
  }

  /** The viewer moved the camera: stop framing the world for them until they ask. */
  private takeOver = () => {
    if (!this.auto) return;
    this.auto = false;
    this.hooks.onAuto(false);
  };

  private onMove = (ev: PointerEvent) => {
    if (ev.buttons) {
      if (this.down && Math.hypot(ev.clientX - this.down.x, ev.clientY - this.down.y) > 5) this.takeOver();
      return;
    }
    this.setHover(this.pick(ev));
  };
  private onDown = (ev: PointerEvent) => {
    this.down = { x: ev.clientX, y: ev.clientY };
  };
  private onUp = (ev: PointerEvent) => {
    const d = this.down;
    this.down = null;
    if (!d || Math.hypot(ev.clientX - d.x, ev.clientY - d.y) > 5) return;
    const id = this.pick(ev); // also aims the ray
    // a node of the story being followed, or a case pin, before anyone standing behind it
    const marks = [...(this.story?.nodes.map((n) => n.mesh) ?? []), ...[...this.pins.values()].filter((p) => p.leaving < 0).map((p) => p.head)];
    const mark = this.ray.intersectObjects(marks, false)[0];
    if (mark) {
      const beat = mark.object.userData.beat;
      if (typeof beat === "number") return this.hooks.onBeat?.(beat);
      const caseId = mark.object.userData.caseId;
      if (typeof caseId === "number") return this.hooks.onOpen?.({ kind: "story", caseId });
    }
    if (id === INTAKE_ID || id?.startsWith("worker-") || id?.startsWith("~")) this.chars.get(id)?.hop(); // not agents: nothing to open
    else if (id) {
      this.chars.get(id)?.hop();
      this.hooks.onSelect(id);
    } else this.hooks.onSelect(null);
  };
  private onLeave = () => this.setHover(null);

  /* ---------- the loop ---------- */

  private frame = () => {
    this.raf = requestAnimationFrame(this.frame);
    const real = Math.min(this.clock.getDelta(), 0.1);
    const dt = real * this.speed;
    this.now += dt;
    const t = this.clock.elapsedTime;

    if (this.timers.length) {
      const due = this.timers.filter((x) => x.at <= this.now);
      if (due.length) {
        this.timers = this.timers.filter((x) => x.at > this.now);
        for (const x of due) x.fn();
      }
    }
    if (this.fx.length) this.fx = this.fx.filter((f) => !f(dt));

    for (const ch of this.chars.values()) ch.update(dt, t, this.speed);
    if (this.leavingChars.length) {
      for (const ch of this.leavingChars) ch.update(dt, t, this.speed);
      this.leavingChars = this.leavingChars.filter((ch) => {
        if (!ch.gone) return true;
        this.scene.remove(ch.root);
        ch.dispose();
        return false;
      });
    }

    this.tickPins(t);
    for (const s of this.sites.values()) {
      s.tick?.(this.now);
      if (s.leaving >= 0) {
        const k = clamp((this.now - s.leaving) / 0.6, 0, 1);
        s.group.scale.setScalar(Math.max(0.001, 1 - easeOut(k)));
        if (s.road) s.road.scale.x = Math.max(0.001, 1 - k);
        if (k >= 1) this.dropSite(s);
      } else if (s.born > -50) {
        const age = this.now - s.born;
        const k = clamp((age - 0.5) / 0.75, 0, 1);
        s.group.scale.set(1, Math.max(0.001, overshoot(k)), 1);
        s.group.position.y = (1 - easeOut(clamp(age / 0.5, 0, 1))) * -0.01;
        s.group.visible = age > 0.5;
        if (s.road) s.road.scale.x = Math.max(0.001, easeOut(clamp(age / 0.7, 0, 1)));
        if (age > 1.4) {
          s.born = -100;
          s.group.scale.setScalar(1);
          this.siteTags.get(s.id)?.el.classList.remove("fresh");
        }
      }
    }

    // the room dims a little while the CEO's light is on
    const dim = clamp(this.dim.step(this.dimTo > 0 ? 1 : 0, real), 0, 1);
    const sd = clamp(this.storyDim.step(this.story ? 1 : 0, real), 0, 1);
    this.hemi.intensity = (1.25 - dim * 0.4) * (1 - sd * 0.62);
    this.key.intensity = (2.3 - dim * 0.75) * (1 - sd * 0.7);
    if (this.story) this.tickStory(t);

    // camera
    const inset = this.inset.step(this.insetTo, real);
    if (Math.abs(inset - this.lastInset) > 0.5) {
      this.lastInset = inset;
      if (inset > 1) this.camera.setViewOffset(this.size.w, this.size.h, inset / 2, 0, this.size.w, this.size.h);
      else this.camera.clearViewOffset();
    }
    if (this.auto) {
      const k = 1 - Math.exp(-real * (this.story ? 1.8 : 2.6));
      const focused = this.focus && this.clock.elapsedTime < this.focus.until ? this.focus : null;
      const goal = this.story ? this.storyGoal : focused ?? this.goal;
      this.controls.target.lerp(goal.target, k);
      const d = lerp(this.camera.position.distanceTo(this.controls.target), goal.dist, k);
      this.camera.position.copy(this.controls.target).addScaledVector(this.camDir, d);
      this.camera.lookAt(this.controls.target);
    } else this.controls.update();

    this.renderer.render(this.scene, this.camera);
    this.placeTags();
  };

  private placeTags() {
    const { w, h } = this.size;
    const put = (tag: Tag) => {
      tag.anchor(tmp).project(this.camera);
      if (tmp.z > 1 || tmp.z < -1) {
        tag.el.style.visibility = "hidden";
        return;
      }
      const x = (tmp.x * 0.5 + 0.5) * w, y = (-tmp.y * 0.5 + 0.5) * h;
      tag.el.style.visibility = "";
      tag.sx = x;
      tag.sy = y;
      tag.el.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
      tag.el.style.zIndex = String(Math.round(1000 + y + tag.depthBias));
    };
    for (const tag of this.tags.values()) put(tag);
    for (const tag of this.siteTags.values()) put(tag);
    for (const tag of this.flyers) put(tag);
    this.declutter();
  }

  /** Agents standing together: only the one in front (or the one you look at) shows its full lines. */
  private declutter() {
    const list = [...this.tags.entries()];
    const rank = ([id, t]: [string, AgentTag]) =>
      (id === this.selected ? 1e6 : 0) + (id === this.hovered ? 5e5 : 0) + ((t.bubbleUntil ?? 0) > this.now ? 1e4 : 0) + (t.sy ?? 0);
    list.sort((a, b) => rank(b) - rank(a));
    const kept: AgentTag[] = [];
    for (const [, t] of list) {
      const crowded = kept.some((k) => Math.abs((k.sx ?? 0) - (t.sx ?? 0)) < 170 && Math.abs((k.sy ?? 0) - (t.sy ?? 0)) < 70);
      t.el.classList.toggle("compact", crowded);
      kept.push(t);
    }
  }

  dispose() {
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    const dom = this.renderer.domElement;
    dom.removeEventListener("pointermove", this.onMove);
    dom.removeEventListener("pointerdown", this.onDown);
    dom.removeEventListener("pointerup", this.onUp);
    dom.removeEventListener("pointerleave", this.onLeave);
    dom.removeEventListener("wheel", this.takeOver);
    this.controls.dispose();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
    });
    this.renderer.dispose();
    dom.remove();
    this.layer.remove();
  }
}
