/* The scene: the mat, the places, the agents, and what they visibly do.

   It has two inputs. `snap(state)` puts everything where the state says, at once
   (first load, after a reload, when a replay seeks). `apply(event, before, after)`
   plays one event: someone walks, a letter flies, the CEO acts. Nothing here knows
   about particular agents, suppliers or customers. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { PersonRow, WorldEvent } from "../api";
import { iconSvg } from "../icons";
import { FIXED_KINDS, caseFamily, doesOf, isLiveObjective, isOpen, isShortage, jurorName, mailAgent, money, objectiveOf, outIn, placeOfCase, rates, shortages, tierRank, toolFamily, type AgentState, type JurorState, type WorldState } from "../state";
import { BEAT_COLOR, type Beat } from "../ui/caseStory";
import { BODY_R, Character, type Waypoint } from "./character";
import { Book, Lamp, PostOffice, Ship, Vault, type MoneyByState } from "./fixtures";
import { C, Spring, clamp, easeInOut, easeOut, lerp, matte, overshoot } from "./kit";
import { BENCH_SKY, HUB, POST_DOOR, POST_ROUTE, ROAD_ROUTE, VERA, WORLD_END_Z, SUITE_RECT, buildJunction, buildSite, buildSuite, roadSlot, routeBetween, setRoad, shade, skySlot, tint, type LeisureKind, type Rect, type Site } from "./places";

export type WorldTarget = { kind: "agent"; id: string } | { kind: "jury" } | { kind: "mail"; threadId?: number } | { kind: "cases"; caseId?: number } | { kind: "story"; caseId: number };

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
  lift?: number; // px the label is raised to clear a neighbour's
}

interface SiteTag extends Tag {
  sub: HTMLDivElement;
  badge: HTMLDivElement;
  radar: HTMLDivElement;
}

/** One open case: a block in the ring round the company it is about. */
interface Pin {
  g: THREE.Group;
  head: THREE.Mesh;
  place: string;
  slot: number;
  born: number;
  leaving: number;
  /** The ring's layout this block was cut for: its slot, how many share the ring, the floor's radius. */
  cut: string;
  height: number;
  title: string;
  family: string;
}

const FAMILY_COLOR: Record<string, number> = { money: 0xe9b213, supply: 0xf0532d, quality: 0xb04fd1, contract: 0x2f6fde, other: 0x9aa3ad };
const FAMILY_NAME: Record<string, string> = { supply: "Supply", money: "Money", quality: "Quality", contract: "Contract", other: "Other" };
const SUPPLY_WORDS = /suppl|shortage|stock|deliver|production|line stop|receiv/i;

interface AgentTag extends Tag {
  bubble: HTMLDivElement;
  act: HTMLDivElement;
  actIco: HTMLSpanElement;
  actText: HTMLSpanElement;
  obj: HTMLDivElement;
  name: HTMLElement;
  title: HTMLDivElement;
  does: HTMLDivElement;
  swatch: HTMLElement;
  bubbleUntil: number;
}

const TIER_SIZE: Record<string, number> = { junior: 0.84, mid: 1, senior: 1.15 };
/** The room colour: sky, mist and the far ground all fade to it. */
const SKY = 0xf4f3ef;
/** Characters are drawn larger than the body radius the rest of the code reasons with. */
const SCALE = 1.5;

/** Dress a person by what their title says (generic words, not names). */
const ROLE_LOOK: [RegExp, string][] = [
  [/head|director|chief|managing|vp\b|vice president|owner|ceo|cfo|coo/i, "tophat"],
  [/buyer|purchas|procure|sourcing/i, "bowtie"],
  [/logistic|warehouse|shipping|transport|planner|supply chain/i, "cap"],
  [/\bit\b|system|software|data|digital/i, "antenna"],
  [/quality|compliance|audit/i, "monocle"],
  [/engineer|production|plant|operations|technical/i, "hardhat"],
  [/sales|account|customer service|key account/i, "scarf"],
  [/finance|account(ing|ant)|controller|legal|contract/i, "glasses"],
];

/** Blend a material into the room colour: below `a` gone, above `b` whole, along z ("back") or height. */
function fadeOut(mat: THREE.Material, mode: "back" | "height", a: number, b: number) {
  mat.onBeforeCompile = (sh) => {
    sh.uniforms.roomCol = { value: new THREE.Vector3(((SKY >> 16) & 255) / 255, ((SKY >> 8) & 255) / 255, (SKY & 255) / 255) };
    sh.vertexShader = sh.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vWP;")
      .replace("#include <project_vertex>", "#include <project_vertex>\nvWP = (modelMatrix * vec4(transformed, 1.0)).xyz;");
    const k = mode === "back" ? `1.0 - smoothstep(${a.toFixed(1)}, ${b.toFixed(1)}, vWP.z)` : `1.0 - smoothstep(${a.toFixed(1)}, ${b.toFixed(1)}, vWP.y)`;
    sh.fragmentShader = sh.fragmentShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vWP;\nuniform vec3 roomCol;")
      .replace("#include <dithering_fragment>", `#include <dithering_fragment>\ngl_FragColor.rgb = mix(gl_FragColor.rgb, roomCol, ${k});`);
  };
  mat.needsUpdate = true;
}

const tmp = new THREE.Vector3();
const tmp2 = new THREE.Vector3();
const tmp3 = new THREE.Vector3();
const tmp4 = new THREE.Vector3();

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
  private camera = new THREE.PerspectiveCamera(36, 1, 0.5, 700);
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
  private paint: THREE.Mesh | null = null;
  private hoverPin: number | null = null;
  private tip: HTMLDivElement;
  private paintKey = "";
  /** Where the sides' names are written on the ground: the camera keeps them in view. */
  private zoneLabels: THREE.Vector3[] = [];
  /** Spots that belong to someone: an agent's own desk, a judge's seat on the bench. */
  private fixed = new Map<string, { place: string; index: number }>();
  private deskKey = "";
  /** The overseer's gaze moves from agent to agent. */
  private gaze = { at: 0, next: 0 };
  /** The customer's and the suppliers' people. Not agents: they are shown, never selected. */
  private people = new Map<string, { ch: Character; row: PersonRow; tag: HTMLDivElement; leisure?: { kind: LeisureKind; y: number; next: number }; home?: boolean }>();
  private peopleRows: PersonRow[] = [];
  private peopleKey = "";
  private card: HTMLDivElement | null = null;
  private cardFor: string | null = null;
  private overseerId: string | null = null;
  private key: THREE.DirectionalLight;

  constructor(private host: HTMLElement, private hooks: WorldHooks) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.domElement.className = "world-canvas";
    host.appendChild(this.renderer.domElement);
    this.layer = el("div", "world-tags", host);
    this.tip = el("div", "case-tip", host);
    // what the blocks round each company mean
    const legend = el("div", "case-legend", host);
    el("b", "", legend).textContent = "Open cases in front of each company";
    for (const f of ["supply", "money", "quality", "contract", "other"]) {
      const row = el("span", "", legend);
      el("i", "", row).style.background = `#${new THREE.Color(FAMILY_COLOR[f]).getHexString()}`;
      row.append(FAMILY_NAME[f]);
    }
    el("em", "", legend).textContent = "One block per case · taller when money is at stake · click to follow it";

    this.scene.background = new THREE.Color(SKY);

    this.hemi = new THREE.HemisphereLight(0xffffff, 0xdcd8ce, 1.75);
    this.key = new THREE.DirectionalLight(0xffffff, 1.55);
    this.key.position.set(20, 50, 34);
    this.key.target.position.set(0, 0, 0);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(4096, 4096);
    const sc = this.key.shadow.camera;
    sc.left = -60; sc.right = 60; sc.top = 60; sc.bottom = -60; sc.near = 1; sc.far = 220;
    this.key.shadow.bias = -0.0004;
    this.key.shadow.normalBias = 0.03;
    this.key.shadow.radius = 5;
    this.scene.add(this.hemi, this.key, this.key.target);

    this.scene.add(buildJunction());
    this.scene.add(buildSuite()); // the overseer's own office
    this.buildFixtures();

    this.camDir.setFromSphericalCoords(1, THREE.MathUtils.degToRad(43), 0);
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
    window.addEventListener("keydown", this.onKey);

    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(host);
    this.resize();
    this.frame();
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
      tagEl.style.setProperty("--site", site.color);
      const stack = el("div", "tag-stack", tagEl);
      const stamps = el("div", "stamps", stack);
      const bubble = el("div", "bubble", stack);
      const badge = el("div", "site-badge", stack);
      const radar = el("div", "site-radar", stack);
      const name = el("div", "site-name", stack);
      name.textContent = p.name;
      const sub = el("div", "site-sub", stack);
      if (p.kind === "jury") {
        tagEl.classList.add("opens");
        tagEl.title = "Open the jury";
        const open = () => this.hooks.onOpen?.({ kind: "jury" });
        name.addEventListener("click", open);
        sub.addEventListener("click", open);
      }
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
    if (changed) {
      this.paintGround();
      this.reframe();
    }
  }

  /** The ground carries only the names of the three sides (us, the customer, its suppliers), written along the front
   *  of each; the companies' colours are on their own floors and walls. */
  private paintGround() {
    const sites = [...this.sites.values()].filter((s) => s.leaving < 0 && s.kind !== "jury");
    const rectOf = (s: Site): Rect => s.rect ?? { x0: s.centre.x - s.radius, x1: s.centre.x + s.radius, z0: s.centre.z - s.radius, z1: s.centre.z + s.radius };
    const key = sites.map((s) => { const r = rectOf(s); return `${s.id}:${r.x0}:${r.x1}:${r.z0}:${r.z1}`; }).join("|");
    if (key === this.paintKey) return;
    this.paintKey = key;
    const X0 = -70, X1 = 70, Z0 = -45, Z1 = 60, PX = 12;
    const cv = document.createElement("canvas");
    cv.width = (X1 - X0) * PX;
    cv.height = (Z1 - Z0) * PX;
    const g = cv.getContext("2d")!;
    const at = (x: number, z: number) => [(x - X0) * PX, (z - Z0) * PX] as const;
    this.zoneLabels = [];
    const SIDES: { name: string; kinds: string[]; color: string | null }[] = [
      { name: "Our company", kinds: ["hq", "archive"], color: null },
      { name: "Customer", kinds: ["customer"], color: null },
      { name: "Suppliers", kinds: ["supplier"], color: "#7c8a99" },
    ];
    for (const side of SIDES) {
      const list = sites.filter((s) => side.kinds.includes(s.kind));
      if (!list.length) continue;
      const color = side.color ?? list[0].color;
      // its name, written along the front edge of the zone
      const rects = list.map(rectOf);
      if (side.kinds.includes("hq")) rects.push(SUITE_RECT); // the overseer's office is a room of our building
      const front = Math.max(...rects.map((r) => r.z1)) + 3.4;
      const mid = (Math.min(...rects.map((r) => r.x0)) + Math.max(...rects.map((r) => r.x1))) / 2;
      g.globalAlpha = 0.55;
      g.fillStyle = `#${shade(color, 0.35).getHexString()}`;
      g.font = `800 ${2.2 * PX}px "Sofia Sans Condensed Variable", "Sofia Sans Condensed", sans-serif`;
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.letterSpacing = `${0.5 * PX}px`;
      const [tx, ty] = at(mid, front);
      this.zoneLabels.push(new THREE.Vector3(mid - 7, 0, front + 1), new THREE.Vector3(mid + 7, 0, front + 1));
      g.fillText(side.name.toUpperCase(), tx, ty);
    }
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    if (this.paint) {
      this.scene.remove(this.paint);
      this.paint.geometry.dispose();
      const m = this.paint.material as THREE.MeshStandardMaterial;
      m.map?.dispose();
      m.dispose();
    }
    const mat = new THREE.MeshStandardMaterial({ map: tex, transparent: true, depthWrite: false, roughness: 1, polygonOffset: true, polygonOffsetFactor: -1 });
    fadeOut(mat, "back", WORLD_END_Z - 26, WORLD_END_Z + 4);
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(X1 - X0, Z1 - Z0), mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set((X0 + X1) / 2, 0.012, (Z0 + Z1) / 2);
    mesh.receiveShadow = true;
    this.scene.add(mesh);
    this.paint = mesh;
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
    const own = this.fixed.get(agentId);
    let i: number;
    if (own && own.place === place && !row[own.index]) i = own.index;
    else {
      // the office's desks and the judges' seats belong to someone: others take the standing room
      i = place === "hq" || place === "jury" ? 100 : 0;
      while (row[i]) i++;
    }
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
    if (place === "post") return POST_ROUTE;
    return this.sites.get(place)?.route ?? [];
  }

  private send(agentId: string, to: string) {
    const ch = this.chars.get(agentId);
    if (!ch) return;
    const from = this.where.get(agentId)?.place ?? "hq";
    const place = this.placeOf(to);
    if (place === from) return;
    const here = ch.root.position.clone();
    const dest = this.take(agentId, place);
    const pts: Waypoint[] = [];
    const outLane = this.sites.get(from)?.lane?.(here);
    const inLane = this.sites.get(place)?.lane?.(dest);
    if (place === "sky") pts.push({ p: dest, fly: true });
    else if (from === "sky") {
      // down to the office first, then out by road like everyone else
      if (place === "hq") pts.push({ p: dest, fly: true });
      else {
        pts.push({ p: HUB.clone(), fly: true });
        for (const p of this.routeOf(place)) pts.push({ p });
        if (inLane) pts.push({ p: inLane });
        pts.push({ p: dest });
      }
    } else {
      if (outLane) pts.push({ p: outLane });
      for (const p of routeBetween(this.routeOf(from), this.routeOf(place))) pts.push({ p });
      if (inLane) pts.push({ p: inLane });
      pts.push({ p: dest });
    }
    ch.walk(pts);
  }

  /* ---------- agents ---------- */

  private sizeOf(a: AgentState, state: WorldState): number {
    if (a.role === "overseer") return VERA.size;
    if (a.role === "worker") return BODY_R * 0.55 * SCALE;
    if (a.role === "juror") return (this.isJudge(a.id, state) ? 1.15 : 0.8) * BENCH_SKY.scale;
    const boss = /ceo|chief exec/.test(a.role.toLowerCase()) || (!a.managerId && Object.values(state.agents).some((o) => o.managerId === a.id));
    return BODY_R * SCALE * (TIER_SIZE[a.tier] ?? 1) * (boss ? 1.3 : 1);
  }

  private isJudge(id: string, state: WorldState): boolean {
    return id.startsWith(JUROR("")) && state.jury[id.slice(JUROR("").length)]?.kind === "judge";
  }

  /** Jurors sit on the bench above the horizon: drawn after the mist. Judges are told apart by their hats. */
  private dress(ch: Character, a: AgentState) {
    if (a.role === "juror") {
      // up on the bench above the horizon: drawn after the mist, like the bench itself
      ch.grounded = true;
      ch.root.traverse((o) => {
        const m = o as THREE.Mesh;
        if (!m.isMesh || m.userData.sky) return;
        m.userData.sky = true;
        m.renderOrder = 11;
        if (m !== ch.bodyMesh) {
          const mat = (m.material as THREE.Material).clone();
          mat.transparent = true;
          m.material = mat;
        }
      });
      if (!(ch.bodyMesh.material as THREE.Material).userData.sky) {
        const body = (ch.bodyMesh.material as THREE.Material).clone();
        body.transparent = true;
        body.userData.sky = true;
        ch.bodyMesh.material = body;
      }
    }
  }

  private addChar(a: AgentState, state: WorldState): Character {
    const ch = new Character(a.id, this.sizeOf(a, state));
    ch.setLook(a.role, a.accessory, a.color);
    this.dress(ch, a);
    if (a.role === "overseer") this.overseerId = a.id;
    this.chars.set(a.id, ch);
    this.scene.add(ch.root);
    ch.teleport(this.take(a.id, this.placeOf(a.location)));

    const tagEl = el("div", "tag agent", this.layer);
    const stack = el("div", "tag-stack", tagEl);
    const stamps = el("div", "stamps", stack);
    const bubble = el("div", "bubble", stack);
    // one card: who (name, rank), what they are for, then what they are doing now and for which case
    const card = el("div", "card", stack);
    const nameRow = el("div", "name", card);
    const swatch = el("i", "swatch", nameRow);
    const name = el("b", "", nameRow);
    const pips = el("span", "pips", nameRow);
    for (let i = 0; i < 3; i++) el("i", "", pips);
    el("em", "alert", nameRow).textContent = "!";
    const does = el("div", "does", card);
    const title = el("div", "title", card);
    const act = el("div", "act", card);
    const actIco = el("span", "act-ico", act);
    const actText = el("span", "act-text", act);
    const obj = el("div", "obj", card);
    const tag: AgentTag = { el: tagEl, anchor: (out) => ch.top(out), stamps, bubble, act, actIco, actText, obj, name, title, does, swatch, bubbleUntil: 0, depthBias: 0, queue: [] };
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
    const does = doesOf(a, state);
    if (tag.does.textContent !== does) tag.does.textContent = does;
    tag.does.classList.toggle("on", !!does && does !== a.title);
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
    ch.thinking = a.role === "overseer" ? false : a.thinking; // her thinking shows on her tag, not as dots over the sky
    ch.sizeTo = this.sizeOf(a, state);
    ch.setLook(a.role, a.accessory, a.color);
    this.dress(ch, a);
  }

  /* ---------- stand-ins: the auditor, the mail desk, the jury ---------- */

  private standIns(state: WorldState): AgentState[] {
    const out: AgentState[] = [];
    // the detectors run once a customer's data is in
    const a = state.audit;
    const hasData = a.runs > 0 || Object.values(state.intake).some((i) => i.indexed > 0);
    if (hasData)
      out.push(standIn(AUDITOR_ID, "Auditor", a.runs ? `Last run: ${a.findings} findings` : "Runs on every sync",
        "auditor", "monocle", "#c9a227", "archive"));
    const checker = Object.values(state.jury).find((j) => j.mailDesk);
    const d = state.mailDesk;
    if (checker || d.passed + d.stopped > 0) {
      const how = checker ? `${checker.version} · ${checker.calibrated ? "trusted" : "in training"}` : "Code checks only";
      const tally = d.passed + d.stopped ? `${d.passed} passed · ${d.stopped} sent back` : "";
      out.push(standIn(MAILDESK_ID, "Mail desk", how, "mail desk", "visor", "#e4572e", "post", tally));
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

  /** Who owns which spot: each agent its desk (hiring order), each judge a seat on the bench, each code check one on the side benches. */
  private learnSpots(state: WorldState) {
    state.desks.forEach((d, i) => {
      if (!d.vacant) this.fixed.set(d.id, { place: "hq", index: i });
    });
    const jurors = Object.values(state.jury).sort((x, y) => x.name.localeCompare(y.name));
    jurors.filter((j) => j.kind === "judge").forEach((j, k) => this.fixed.set(JUROR(j.name), { place: "jury", index: k }));
    jurors.filter((j) => j.kind !== "judge").forEach((j, k) => this.fixed.set(JUROR(j.name), { place: "jury", index: 100 + k }));
  }

  /** The office's desks; when the layout changes, whoever sits moves to their desk's new place. */
  private syncDesks(state: WorldState, instant: boolean) {
    this.learnSpots(state);
    const hq = this.sites.get("hq");
    hq?.setDesks?.(
      state.desks.map((d) => ({ color: this.chars.get(d.id)?.look.color ?? "#cbbf9f", vacant: d.vacant })),
      this.now,
      instant,
    );
    const key = String(state.desks.length);
    if (key === this.deskKey) return;
    this.deskKey = key;
    for (const [id, w] of this.where) {
      if (w.place !== "hq") continue;
      const ch = this.chars.get(id);
      if (ch && !ch.moving) ch.teleport(this.spot("hq", w.index));
    }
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
    this.flight(env, () => this.chars.get(writer)?.centre(fa) ?? fa, () => this.post.counterAt(fb), 1.0, 2.4, () => {
      desk.hop();
      this.post.stamp(pass, this.now);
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
    this.deskKey = "";
    this.syncDesks(state, true);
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
        } else {
          // held for a person: the draft goes to the post office's tray
          this.stamp(id, "Draft · needs you", "signal", 5);
          this.toPost(this.charAt(id), () => this.post.trayAt(tmp3), C.paper);
        }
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
        if (!writer) {
          this.post.stamp(pass, this.now);
          if (this.chars.has(MAILDESK_ID)) this.stamp(MAILDESK_ID, pass ? "Passed" : "Sent back", pass ? "good" : "signal", 2.6);
        }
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
        const alarm = Array.isArray(p.reasons) ? p.reasons.map(String).find((r: string) => r.startsWith("eval_alarm")) : undefined;
        if (alarm && this.sites.has("jury")) this.after(0.8, () => this.siteStamp("jury", clip(alarm.slice(alarm.indexOf(":") + 1).trim() || "Alarm", 60), "signal", 6));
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
      case "approval.requested": {
        const queued = typeof p.approval_id === "number" ? after.approvals[p.approval_id]?.queued : p.queued === true && p.thread_id == null;
        if (id) this.stamp(id, queued ? "Decision request · in the box" : "Decision request sent", "signal", 4.2);
        // a queued request waits in the decision box for the next batch to its decider
        if (queued && id) this.toPost(this.charAt(id), () => this.post.boxAt(tmp3), 0x7b61ff);
        break;
      }
      case "decision.batch_sent": {
        const n = Array.isArray(p.approval_ids) ? p.approval_ids.length : 0;
        if (!n) break;
        const held = p.held === true || p.draft_id != null;
        const plant = e.customer_id ? this.sites.get(`customer:${e.customer_id}`) : undefined;
        // one envelope carries the whole batch: on to the decider's building, or into the tray to wait for you
        if (held) this.toPost(() => this.post.boxAt(tmp3), () => this.post.trayAt(tmp4), 0x7b61ff);
        else if (plant) this.toPost(() => this.post.boxAt(tmp3), () => plant.centre.clone().setY(2.4), 0x7b61ff, () => this.bump(plant));
        this.stampFixture("post", `${n} request${n === 1 ? "" : "s"} ${held ? "held for you" : "sent as one mail"}`, held ? "signal" : "good", 3.6);
        break;
      }
      case "knowledge.updated": {
        const r = after.rulebook.length > before.rulebook.length ? after.rulebook[after.rulebook.length - 1] : null;
        if (!r) break;
        if (r.kind === "guidance") {
          this.toPost(() => (this.chars.has(id ?? "") ? this.charAt(id)() : this.post.counterAt(tmp4).setY(6)), () => this.post.counterAt(tmp3), 0x1c1b18);
          this.say(this.fixtureTags.get("post"), { text: clip(r.statement, 140), head: "learned from your decision", cls: "", seconds: 5.5, target: { kind: "mail" } });
          break;
        }
        const who = this.personFor(r.person);
        const book = who ? this.books.get(who) : undefined;
        if (!who || !book) break;
        if (r.kind === "added") {
          const v = new THREE.Vector3();
          this.toPost(() => this.people.get(who)?.ch.centre(v) ?? null, () => book.book.group.position.clone().setY(book.book.group.position.y + 0.4), 0xfbfaf3);
          this.say(this.fixtureTags.get(`book:${who}`), { text: clip(r.statement, 140), head: "learned", cls: "", seconds: 5.5, target: null });
        } else if (r.kind === "merged") {
          this.stampFixture(`book:${who}`, `Tidied · ${r.after ?? ""} rules`.trim(), "plain", 3.4);
        }
        break;
      }
      case "document.indexed": {
        // the reader at the data room's table opens one file: what kind it was and how many records it gave
        const reader = this.chars.get(AUDITOR_ID);
        const records = Number(p.records) || 0, unverified = Number(p.unverified) || 0;
        const kind = clip(String(p.doc_type || "document").replace(/_/g, " "), 28);
        if (reader) {
          reader.talk(0.8);
          reader.hop();
          this.stamp(AUDITOR_ID, `${kind} · ${records} record${records === 1 ? "" : "s"}${unverified ? ` · ${unverified} unverified` : ""}`, unverified ? "signal" : "plain", 3.2);
        } else this.siteStamp("archive", `Read ${kind} · ${records}`, unverified ? "signal" : "plain", 3);
        break;
      }
      case "mapping.updated": {
        const site = this.sites.get("archive");
        if (!site) break;
        const ents = p.entities && typeof p.entities === "object" ? Object.keys(p.entities).length : 0;
        this.bump(site);
        this.siteStamp("archive", ents ? `Map redrawn · ${ents} kind${ents === 1 ? "" : "s"} of record` : "Map redrawn", "plain", 3.6);
        break;
      }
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
    // a part about to run out: the plant it would stop says so (the camera stays where the viewer put it)
    if (e.type === "case.opened") {
      const c = after.cases[p.case_id];
      const plant = c?.customerId ? `customer:${c.customerId}` : null;
      if (c && isShortage(c.type) && plant && this.sites.has(plant)) {
        const s = shortages(after, c.customerId!).find((x) => x.c.id === c.id);
        this.siteStamp(plant, s ? `${s.part || "A part"} ${outIn(s.days)}` : "Shortage ahead", "signal", 5);
      }
    }

    // whoever the event is about shows its new line of work
    const touched = id && after.agents[id] ? after.agents[id] : null;
    if (touched && this.chars.has(touched.id)) this.syncTag(touched, after);
    if (e.type.startsWith("approval.") || e.type === "objective.updated") for (const a of Object.values(after.agents)) if (this.chars.has(a.id)) this.syncTag(a, after);
  }

  /* ---------- acts ---------- */

  private makeCrate(size: number): THREE.Group {
    const g = new THREE.Group();
    const box = new THREE.Mesh(new THREE.BoxGeometry(size, size, size), matte(0xf3efe6, 0.8));
    box.position.y = size / 2;
    box.castShadow = true;
    const tape = new THREE.Mesh(new THREE.BoxGeometry(size * 0.24, 0.02, size + 0.02), matte(C.signal, 0.6));
    tape.position.y = size + 0.011;
    const side = new THREE.Mesh(new THREE.BoxGeometry(size * 0.24, size * 0.36, size + 0.02), matte(C.signal, 0.6));
    side.position.y = size * 0.83;
    g.add(box, tape, side);
    return g;
  }

  private hire(a: AgentState, state: WorldState, by: unknown) {
    if (this.chars.has(a.id)) this.removeChar(a.id, "now");
    const ch = this.addChar(a, state);
    if (a.role === "overseer") {
      ch.appear();
      return;
    }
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
    this.syncDesks(state, instant);
    this.placePeople();
    this.syncKnowledge(state, instant);
    this.syncStandIns(state, instant);
    this.syncFixtures(state, instant);

    // open cases: blocks in a ring round the place each one is about, and a count on its label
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
        const pin = this.makePin(place, slot, caseFamily(c.type), c.amount != null, instant, c.title);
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
      for (const c of cov) {
        // the customer's own files: everything in its workspace not filed under one of its suppliers
        const own = (k: "files" | "opened") => Math.max(0, c.totals[k] - c.places.reduce((a, p) => a + p[k], 0));
        const ownUnseen = Math.max(0, c.totals.unseen + c.totals.stale - c.places.reduce((a, p) => a + p.unseen + p.stale, 0));
        this.sites.get(`customer:${c.customer_id}`)?.setStack?.(own("files"), own("opened"), ownUnseen);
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

  private makePin(place: string, slot: number, family: string, valued: boolean, instant: boolean, title = ""): Pin {
    const g = new THREE.Group();
    const head = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial({ color: FAMILY_COLOR[family] ?? FAMILY_COLOR.other, roughness: 0.6 }));
    head.castShadow = head.receiveShadow = true;
    g.add(head);
    this.scene.add(g);
    return { g, head, place, slot, born: instant ? -100 : this.now, leaving: -1, cut: "", height: valued ? 0.75 : 0.45, title, family };
  }

  /** Open cases stand as blocks in a ring just outside the company's floor, from the front outwards:
   *  one block per case, coloured by what it is about, taller when money is at stake. */
  private tickPins() {
    const count = new Map<string, number>();
    for (const p of this.pins.values()) if (p.leaving < 0) count.set(p.place, Math.max(count.get(p.place) ?? 0, p.slot + 1));
    for (const [id, pin] of this.pins) {
      const site = this.sites.get(pin.place);
      if (!site) {
        this.scene.remove(pin.g);
        this.pins.delete(id);
        continue;
      }
      const n = Math.max(count.get(pin.place) ?? 1, pin.slot + 1);
      const rect: Rect = site.rect ?? { x0: site.centre.x - site.radius, x1: site.centre.x + site.radius, z0: site.centre.z - site.radius, z1: site.centre.z + site.radius };
      const cut = `${pin.slot}/${n}/${rect.x0}/${rect.x1}/${rect.z1}`;
      if (cut !== pin.cut) {
        pin.cut = cut;
        // blocks stand in rows along the front edge, leaving the front-left corner free as the door
        const STEP = 1.0, DOOR = 2.4;
        const cap = Math.max(1, Math.floor((rect.x1 - rect.x0 - DOOR - 0.3) / STEP));
        const row = Math.floor(pin.slot / cap), k = pin.slot % cap;
        const inRow = Math.min(cap, n - row * cap);
        const x0 = Math.max(rect.x0 + DOOR, (rect.x0 + rect.x1) / 2 - (inRow * STEP) / 2);
        const geo = new RoundedBoxGeometry(STEP - 0.14, pin.height, 0.7, 2, 0.06);
        geo.translate(0, pin.height / 2, 0);
        pin.head.geometry.dispose();
        pin.head.geometry = geo;
        pin.g.position.set(x0 + k * STEP + STEP / 2, 0, rect.z1 + 0.75 + row * 0.9);
      }
      const hot = this.hoverPin === id;
      pin.g.position.y = hot ? 0.18 : 0;
      if (pin.leaving >= 0) {
        const k = clamp((this.now - pin.leaving) / 0.5, 0, 1);
        pin.g.scale.set(1, Math.max(0.001, 1 - k), 1);
        if (k >= 1) {
          this.scene.remove(pin.g);
          pin.head.geometry.dispose();
          this.pins.delete(id);
        }
      } else if (pin.born > -50) {
        const k = clamp((this.now - pin.born) / 0.7, 0, 1);
        pin.g.scale.set(1, Math.max(0.001, overshoot(k)), 1);
        if (k >= 1) pin.born = -100;
      } else pin.g.scale.set(1, 1, 1);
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
  private stampFixture(key: string, text: string, tone: string, seconds: number) {
    const tag = this.fixtureTags.get(key);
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

  private lastFiling = -10;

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

  /* ---------- the overseer's gaze ---------- */

  /** She looks at one agent at a time, a few seconds each. */
  private tickGaze(t: number) {
    const vera = this.overseerId ? this.chars.get(this.overseerId) : undefined;
    if (!vera || t < this.gaze.next) return;
    const agents = [...this.chars.entries()].filter(([id, ch]) => id !== this.overseerId && !id.startsWith("~") && !id.startsWith("worker-") && ch.root.position.y > -1);
    if (!agents.length) return;
    this.gaze.at = (this.gaze.at + 1) % agents.length;
    vera.face(agents[this.gaze.at][1].root.position, 5);
    this.gaze.next = t + 5;
  }

  /* ---------- the customer's and the suppliers' people ---------- */

  /** The people we know at the customer and its suppliers: drawn like our bots, in their company's colour,
   *  seated at their company's desks. Someone away (from their own out-of-office reply) is greyed out. */

  /* ---------- fixtures: the post office, the rulebooks, the vault, the ships, the jury's lamp ---------- */

  private post!: PostOffice;
  private vault!: Vault;
  private lamp!: Lamp;
  private books = new Map<string, { book: Book; person: string }>();
  private ships = new Map<number, Ship>();
  private fixtureTags = new Map<string, SiteTag>();
  private vaultMoney: MoneyByState | null = null;
  private replaying = false;
  private lastState: WorldState | null = null;

  private buildFixtures() {
    this.post = new PostOffice();
    this.vault = new Vault();
    this.lamp = new Lamp();
    this.scene.add(this.post.group, this.vault.group, this.lamp.group);
    const pa = new THREE.Vector3(), va = new THREE.Vector3();
    const post = this.fixtureTag("post", "Post office", "#e4572e", (o) => o.copy(this.post.labelAt(pa)), () => this.hooks.onOpen?.({ kind: "mail" }));
    post.el.title = "Every outgoing mail is checked here. Drafts that wait for you lie in the tray; decision requests wait in the box for the next batch to their decider.";
    const v = this.fixtureTag("vault", "Vault", "#c9a227", (o) => o.copy(this.vault.labelAt(va)));
    v.el.title = "Money in open and resolved cases, by currency. It counts as recovered only when the supplier's evidence shows it coming back. Currencies are never added together.";
  }

  /** A label like a place's: a name, lines under it, stamps and speech above. */
  private fixtureTag(key: string, name: string, color: string, anchor: (out: THREE.Vector3) => THREE.Vector3, open?: () => void): SiteTag {
    const tagEl = el("div", `tag site fixture fx-${key.split(":")[0]}`, this.layer);
    tagEl.style.setProperty("--site", color);
    const stack = el("div", "tag-stack", tagEl);
    const stamps = el("div", "stamps", stack);
    const bubble = el("div", "bubble", stack);
    const badge = el("div", "site-badge", stack);
    const radar = el("div", "site-radar", stack);
    const nameEl = el("div", "site-name", stack);
    nameEl.textContent = name;
    const sub = el("div", "site-sub fixture-sub", stack);
    if (open) {
      tagEl.classList.add("opens");
      nameEl.addEventListener("click", open);
      sub.addEventListener("click", open);
    }
    const tag: SiteTag = { el: tagEl, anchor, stamps, depthBias: -900, bubble, bubbleUntil: 0, queue: [], sub, badge, radar };
    this.wireBubble(tag);
    this.fixtureTags.set(key, tag);
    return tag;
  }

  private dropFixtureTag(key: string) {
    this.fixtureTags.get(key)?.el.remove();
    this.fixtureTags.delete(key);
  }

  /** Lines under a fixture's name: [text, title] pairs, rewritten only when they change. */
  private fixtureLines(tag: SiteTag, rows: [string, string?, string?][]) {
    const key = JSON.stringify(rows);
    if (tag.sub.dataset.key === key) return;
    tag.sub.dataset.key = key;
    tag.sub.replaceChildren();
    for (const [text, title, cls] of rows) {
      const r = el("div", `fx-row${cls ? ` ${cls}` : ""}`, tag.sub);
      r.textContent = text;
      if (title) r.title = title;
    }
    tag.sub.classList.toggle("on", rows.length > 0);
  }

  /** The person a rule names: by name, or by the name in front of an address (nothing else is shown of it). */
  private personFor(who: string): string | null {
    const w = who.trim().toLowerCase();
    if (!w) return null;
    const words = (x: string) => x.toLowerCase().split(/[^a-zÀ-ɏ]+/).filter(Boolean);
    const local = w.includes("@") ? words(w.slice(0, w.indexOf("@"))) : null;
    for (const [id, p] of this.people) {
      const name = p.row.name.trim().toLowerCase();
      if (!local && name === w) return id;
      if (local) {
        const ws = words(name);
        if (ws.length && ws.every((x) => local.includes(x))) return id;
      }
    }
    return null;
  }

  /** How many rules each person has, from the rulebook's history: added and removed count, a merge sets the number. */
  private rulesByPerson(state: WorldState): Map<string, { n: number; last: string }> {
    const out = new Map<string, { n: number; last: string }>();
    for (const r of state.rulebook) {
      if (r.kind === "guidance") continue;
      const id = this.personFor(r.person);
      if (!id) continue;
      const cur = out.get(id) ?? { n: 0, last: "" };
      if (r.kind === "added") out.set(id, { n: cur.n + 1, last: r.statement || cur.last });
      else if (r.kind === "removed") out.set(id, { n: Math.max(0, cur.n - 1), last: cur.last });
      else if (r.after != null) out.set(id, { n: r.after, last: cur.last });
    }
    return out;
  }

  /** Who a case is about on the supplier side: a subject field that names a supplier we have a place for. */
  private supplierOf(state: WorldState, subject: Record<string, unknown> | null): string | null {
    if (!subject) return null;
    for (const [k, v] of Object.entries(subject)) {
      if (!/supplier/i.test(k)) continue;
      for (const x of Array.isArray(v) ? v : [v]) {
        if (typeof x !== "string" && typeof x !== "number") continue;
        for (const id of [`supplier:${x}`, `supplier:${String(x).toLowerCase()}`]) if (state.places[id] && this.sites.has(id)) return id;
      }
    }
    return null;
  }

  private orderOf(subject: Record<string, unknown> | null): string {
    if (!subject) return "";
    for (const [k, v] of Object.entries(subject)) {
      if (!/order|po_?n/i.test(k)) continue;
      const x = Array.isArray(v) ? v[0] : v;
      if (typeof x === "string" || typeof x === "number") return String(x) + (Array.isArray(v) && v.length > 1 ? ` +${v.length - 1}` : "");
    }
    return "";
  }

  private syncFixtures(state: WorldState, instant: boolean) {
    this.lastState = state;
    const now = instant ? this.now - 10 : this.now;
    // the post office: drafts held for a person, decision requests in the box, lessons from your decisions
    const held = Object.values(state.drafts).filter((d) => d.reviewer === "human").length;
    const boxed = Object.values(state.approvals).filter((a) => a.queued).length;
    const lessons = state.rulebook.filter((r) => r.kind === "guidance").length;
    this.post.setHeld(held, now);
    this.post.setBoxed(boxed, now);
    this.post.book.setCount(lessons, now);
    const pt = this.fixtureTags.get("post");
    if (pt) {
      const d = state.mailDesk;
      this.fixtureLines(pt, [
        [held ? `${held} draft${held === 1 ? "" : "s"} held for you` : "No draft waits for you", "Drafts that passed every check and wait for a person's approval", held ? "hot" : ""],
        [boxed ? `${boxed} decision request${boxed === 1 ? "" : "s"} in the box` : "Decision box empty", "Decision requests wait here and leave together, about once a minute, to their decider"],
        ...(d.passed + d.stopped ? [[`Checked: ${d.passed} passed · ${d.stopped} stopped`, "The pre-send checker's verdicts on outgoing mail"] as [string, string]] : []),
        ...(lessons ? [[`${lessons} lesson${lessons === 1 ? "" : "s"} from your decisions`, "Rules the team took from how you approved, edited or stopped its drafts"] as [string, string]] : []),
      ]);
    }

    // the rulebooks: one on the desk of each person whose replies taught the company a standing instruction,
    // or about whom the company learned from experience (D-064)
    const rules = this.rulesByPerson(state);
    const learnedOf = new Map<string, { n: number; last: string }>();
    for (const x of Object.values(state.experience)) {
      if (x.kind !== "person" || x.count <= 0) continue;
      const pid = this.personFor(x.subject);
      if (!pid) continue;
      learnedOf.set(pid, { n: x.count, last: x.statement });
      if (!rules.has(pid)) rules.set(pid, { n: 0, last: "" });
    }
    for (const [id, b] of this.books)
      if (!id.startsWith("supplier:") && (!rules.has(id) || !this.people.has(id))) {
        this.scene.remove(b.book.group);
        this.books.delete(id);
        this.dropFixtureTag(`book:${id}`);
      }
    for (const [id, r] of rules) {
      const p = this.people.get(id);
      const learned = learnedOf.get(id);
      if (!p || (r.n <= 0 && !learned)) continue;
      let b = this.books.get(id);
      if (!b) {
        const site = this.sites.get(p.row.place);
        b = { book: new Book(site?.color ?? "#2f6fde"), person: id };
        this.books.set(id, b);
        this.scene.add(b.book.group);
        const at = new THREE.Vector3();
        this.fixtureTag(`book:${id}`, "", site?.color ?? "#2f6fde", (o) => o.copy(b!.book.group.position).add(at.set(0, 0.5, 0)));
      }
      b.book.setCount(r.n + (learned?.n ?? 0), now);
      const tag = this.fixtureTags.get(`book:${id}`);
      if (tag) {
        // a small chip at the book: how many rules; who and the latest one on hover
        const nameEl = tag.el.querySelector(".site-name") as HTMLElement;
        // a book and one number: narrow enough for neighbouring desks; the words are in the tooltip
        const text = String(r.n + (learned?.n ?? 0));
        if (nameEl.dataset.n !== text) {
          nameEl.dataset.n = text;
          nameEl.innerHTML = `${iconSvg("memory", 11)}<span>${text}</span>`;
        }
        tag.el.title = [
          r.n ? `${p.row.name}'s standing instructions, from what they wrote; every agent follows them.${r.last ? `\nLatest: ${r.last}` : ""}` : "",
          learned ? `Learned from working with ${p.row.name}: ${learned.n} pattern${learned.n === 1 ? "" : "s"}.${learned.last ? `\n${learned.last}` : ""}` : "",
        ].filter(Boolean).join("\n\n");
        tag.el.classList.add("small", "chip");
      }
    }

    // what we learned about each supplier from working with it: a book at its door
    const supLearned = new Map<string, { n: number; last: string }>();
    for (const x of Object.values(state.experience)) {
      if (x.kind !== "supplier" || x.count <= 0) continue;
      const want = x.subject.toLowerCase();
      const place = Object.values(state.places).find((pl) => pl.kind === "supplier" && (pl.name.toLowerCase() === want || pl.id.slice("supplier:".length).toLowerCase() === want));
      if (place && this.sites.has(place.id)) supLearned.set(place.id, { n: x.count, last: x.statement });
    }
    for (const [key, b] of this.books)
      if (key.startsWith("supplier:") && !supLearned.has(key)) {
        this.scene.remove(b.book.group);
        this.books.delete(key);
        this.dropFixtureTag(`book:${key}`);
      }
    for (const [pid, x] of supLearned) {
      const site = this.sites.get(pid)!;
      let b = this.books.get(pid);
      if (!b) {
        b = { book: new Book(site.color), person: pid };
        // on a lectern at the front of the building, by its gate
        b.book.group.position.copy(site.centre).add(tmp.set(-2.2, 1.0, (site.rect ? (site.rect.z1 - site.rect.z0) / 2 : 3) - 1.2));
        this.books.set(pid, b);
        this.scene.add(b.book.group);
        const at = new THREE.Vector3();
        const bk = b;
        this.fixtureTag(`book:${pid}`, "", site.color, (o) => o.copy(bk.book.group.position).add(at.set(0, 0.5, 0)));
      }
      b.book.setCount(x.n, now);
      const tag = this.fixtureTags.get(`book:${pid}`);
      if (tag) {
        const nameEl = tag.el.querySelector(".site-name") as HTMLElement;
        const text = String(x.n);
        if (nameEl.dataset.n !== text) {
          nameEl.dataset.n = text;
          nameEl.innerHTML = `${iconSvg("memory", 11)}<span>${text}</span>`;
        }
        tag.el.title = `Learned from working with ${state.places[pid]?.name ?? "this supplier"}: ${x.n} pattern${x.n === 1 ? "" : "s"}.${x.last ? `\nLatest: ${x.last}` : ""}`;
        tag.el.classList.add("small", "chip");
      }
    }

    // the ships: late orders whose goods have already left the supplier (D-061)
    const ref = state.lastTs ? Date.parse(state.lastTs) : Date.now();
    const want = new Set<number>();
    const lanes = new Map<string, number>();
    for (const c of Object.values(state.cases)) {
      if (!isOpen(c) || !(c.waitingOn === "watch" || c.status === "watch")) continue;
      const from = this.supplierOf(state, c.subject);
      const customer = c.customerId ? `customer:${c.customerId}` : null;
      const site = from ? this.sites.get(from) : undefined;
      if (!site || !customer || !this.sites.has(customer)) continue;
      want.add(c.id);
      let ship = this.ships.get(c.id);
      if (!ship || ship.leaving >= 0) {
        ship = new Ship(site.color);
        // from the supplier's gate back along its road to the customer's far door
        ship.path = [...site.route].reverse().slice(0, Math.max(2, site.route.length - 2)).map((v) => v.clone());
        ship.born = now;
        this.ships.set(c.id, ship);
        this.scene.add(ship.group);
      }
      const lane = lanes.get(from!) ?? 0;
      lanes.set(from!, lane + 1);
      ship.lane = lane;
      const t0 = c.watchSince ? Date.parse(c.watchSince) : NaN, t1 = c.nextActionAt ? Date.parse(c.nextActionAt) : NaN;
      ship.progress = Number.isFinite(t0) && Number.isFinite(t1) && t1 > t0 ? clamp((ref - t0) / (t1 - t0), 0.04, 0.96) : 0.5;
      const key = `ship:${c.id}`;
      const tag = this.fixtureTags.get(key) ?? this.fixtureTag(key, "On its way", site.color, (o) => ship!.labelAt(o), () => this.hooks.onOpen?.({ kind: "story", caseId: c.id }));
      const order = this.orderOf(c.subject);
      const when = c.nextActionAt ? new Date(c.nextActionAt).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "";
      (tag.el.querySelector(".site-name") as HTMLElement).textContent = order ? `Order ${order}` : "Goods on the way";
      this.fixtureLines(tag, [[when ? `Due in ${when}` : "Arrival not known yet", `Case ${c.id}: ${c.title}. The goods have left the supplier; the case looks again when they are due.`]]);
      tag.el.classList.add("small");
    }
    for (const [id, ship] of this.ships)
      if (!want.has(id) && ship.leaving < 0) {
        ship.leaving = now;
        this.dropFixtureTag(`ship:${id}`);
      }

    // the vault: what the outcomes say, per currency (fed by setVault)
    this.vault.setMoney(this.replaying ? null : this.vaultMoney, now);
    const vt = this.fixtureTags.get("vault");
    if (vt && this.replaying) this.fixtureLines(vt, [["Live figures", "Back to live to see what is at risk, claimed and recovered"]]);
    else if (vt) {
      const m = this.vaultMoney;
      const line = (label: string, k: "at_risk" | "claimed" | "recovered", why: string, cls: string): [string, string, string] => {
        const amounts = Object.entries(m?.[k] ?? {}).filter(([, v]) => v > 0).map(([cur, v]) => money(v, cur));
        const n = m?.cases?.[k];
        return [`${label}${n ? ` · ${n} case${n === 1 ? "" : "s"}` : ""}: ${amounts.length ? amounts.join(" · ") : "nothing yet"}`, why, cls];
      };
      this.fixtureLines(vt, m ? [
        line("At risk", "at_risk", "Open cases with money at stake", "risk"),
        line("Claimed", "claimed", "What we have asked the supplier for", "claimed"),
        line("Recovered", "recovered", "Counts only when the supplier's evidence shows the money coming back", "ok"),
      ] : [["Reading the outcomes", ""]]);
    }

    // the jury's lamp: on while any evaluator raises an alarm
    const alarm = Object.values(state.jury).find((j) => j.alarm);
    this.lamp.on = !!alarm;
    const jt = this.siteTags.get("jury");
    if (jt) {
      const text = alarm ? "Alarm" : "";
      if (jt.badge.textContent !== text) jt.badge.textContent = text;
      jt.badge.classList.toggle("on", !!alarm);
      jt.badge.classList.toggle("risk", !!alarm);
      jt.badge.title = alarm ? `${jurorName(alarm.name)}: ${alarm.alarm}` : "";
      jt.badge.onclick = alarm ? () => this.hooks.onOpen?.({ kind: "jury" }) : null;
    }
  }

  private tickFixtures(t: number) {
    this.post.tick(this.now);
    this.vault.tick(this.now);
    this.lamp.tick(t);
    const jury = this.sites.get("jury");
    if (jury) this.lamp.group.position.set(jury.centre.x + 8.6, BENCH_SKY.y + 1.1, jury.centre.z - 1.6);
    this.lamp.group.visible = !!jury;
    for (const [id, b] of this.books) {
      const p = this.people.get(id);
      // on the desk beside the person while they are at work; it stays there while they are away
      if (!id.startsWith("supplier:") && p && !p.row.away && !p.home) b.book.group.position.set(p.ch.root.position.x + 0.85, p.ch.root.position.y + 0.55, p.ch.root.position.z + 0.15);
      b.book.tick(this.now);
    }
    for (const [id, ship] of this.ships) {
      ship.tick(this.now);
      if (ship.gone) {
        this.scene.remove(ship.group);
        this.ships.delete(id);
      }
    }
  }

  /** A replay shows the moment replayed, so the vault's live figures are hidden until we are back to live. */
  setReplay(on: boolean) {
    if (this.replaying === on) return;
    this.replaying = on;
    if (this.lastState) this.syncFixtures(this.lastState, false);
  }

  /** The outcomes' money for a customer (live only): at risk, claimed and recovered, per currency. */
  setVault(money: MoneyByState | null) {
    this.vaultMoney = money;
    if (this.lastState) this.syncFixtures(this.lastState, false);
  }

  /** Bring everything in line with the state without replaying anything (after a reload of one part of it). */
  refresh(state: WorldState) {
    this.syncWorld(state, false);
  }

  /** An envelope between a figure and a point at the post office. */
  private toPost(from: () => THREE.Vector3 | null, to: () => THREE.Vector3 | null, color: number, done?: () => void) {
    const a = from(), b = to();
    if (!a || !b) return;
    const env = new THREE.Mesh(new THREE.BoxGeometry(0.7, 0.05, 0.48), matte(color, 0.8));
    env.castShadow = true;
    const fa = new THREE.Vector3(), fb = new THREE.Vector3();
    this.flight(env, () => fa.copy(from() ?? a), () => fb.copy(to() ?? b), 1.0, 2.2, () => done?.());
  }

  setPeople(rows: PersonRow[]) {
    this.peopleRows = rows;
    this.placePeople();
  }

  private placePeople() {
    for (const r of this.peopleRows) {
      const p = this.people.get(r.id);
      if (p) p.row = r;
    }
    const byPlace = new Map<string, PersonRow[]>();
    for (const r of this.peopleRows) if (this.sites.get(r.place)?.setPeople) byPlace.set(r.place, [...(byPlace.get(r.place) ?? []), r]);
    for (const list of byPlace.values())
      list.sort((a, b) => Number(!!a.away) - Number(!!b.away) || b.mails_in + b.mails_out - (a.mails_in + a.mails_out) || a.name.localeCompare(b.name));
    const key = JSON.stringify([[...this.sites.keys()], [...byPlace].map(([pl, l]) => [pl, l.map((r) => [r.id, r.away?.until ?? !!r.away, r.role])])]);
    if (key === this.peopleKey) return;
    this.peopleKey = key;
    for (const site of this.sites.values()) if (site.setPeople && !byPlace.has(site.id)) {
      site.setPeople(0);
      site.setClosed?.(null);
    }
    const seen = new Set<string>();
    for (const [place, list] of byPlace) {
      const site = this.sites.get(place)!;
      // with a garden, the away (sorted last) leave their desks empty and go out back; without one they stay greyed at their desks
      // a small company whose people are all away closes its shop until the last of them is back; an away
      // person there has gone home: the desk stands empty and they are not drawn
      const away = list.filter((r) => r.away);
      const awayN = site.setAway || site.setClosed ? away.length : 0;
      const seats = site.setPeople!(list.length, awayN);
      const spots = site.setAway?.(awayN) ?? [];
      if (site.setClosed) {
        const until = away.map((r) => r.away!.until).filter((u): u is string => !!u).sort().pop();
        const dated = away.every((r) => r.away!.until);
        site.setClosed(away.length && away.length === list.length
          ? dated && until ? `until ${new Date(until).toLocaleDateString("en-GB", { day: "numeric", month: "long" })}` : "back date not given"
          : null);
      }
      list.forEach((row, i) => {
        const spot = i >= list.length - awayN ? spots[i - (list.length - awayN)] : undefined;
        seen.add(row.id);
        let p = this.people.get(row.id);
        if (!p) {
          const ch = new Character(`person:${row.id}`, 0.95);
          this.scene.add(ch.root);
          ch.appear(true);
          const tag = el("div", "tag who", this.layer);
          p = { ch, row, tag };
          this.people.set(row.id, p);
        }
        const acc = ROLE_LOOK.find(([re]) => re.test(row.role ?? ""))?.[1] ?? row.id;
        p.ch.setLook(row.role ?? "", acc, `#${shade(site.color, 0.15).getHexString()}`);
        const old = p.ch.bodyMesh.material as THREE.Material;
        const grey = !!row.away && !spot; // in the garden they keep their colour: they are away, not gone
        p.ch.bodyMesh.material = new THREE.MeshStandardMaterial({ color: grey ? 0xd6d5d0 : tint(site.color, 0.62), roughness: 0.8, transparent: grey, opacity: grey ? 0.5 : 1 });
        if (old.userData.person) old.dispose();
        (p.ch.bodyMesh.material as THREE.Material).userData.person = true;
        p.ch.teleport(spot ? spot.p : seats[i]);
        p.leisure = spot ? { kind: spot.kind, y: spot.p.y, next: 0 } : undefined;
        p.home = !!row.away && !spot && !!site.setClosed;
        p.ch.root.visible = !p.home;
        const first = row.name.replace(/^(dr|prof|mr|mrs|ms)\.?\s+/i, "").split(/\s+/)[0];
        p.tag.textContent = row.away ? `${first} · away` : first;
        p.tag.classList.toggle("away", !!row.away);
      });
    }
    for (const [id, p] of [...this.people]) {
      if (seen.has(id)) continue;
      this.scene.remove(p.ch.root);
      p.ch.dispose();
      p.tag.remove();
      this.people.delete(id);
      if (this.cardFor === id) this.openCard(null);
    }
  }

  /** A small card beside a person: who they are, whether they can be reached, what we have exchanged. */
  private openCard(id: string | null) {
    this.card?.remove();
    this.card = null;
    this.cardFor = null;
    const p = id ? this.people.get(id) : undefined;
    for (const [pid, q] of this.people) {
      q.ch.selected = pid === id;
      q.tag.classList.toggle("selected", pid === id);
    }
    if (!p) return;
    const r = p.row;
    const card = el("div", "person-card", this.layer);
    const close = el("button", "x", card);
    close.textContent = "×";
    close.onclick = () => this.openCard(null);
    el("h3", "", card).textContent = r.name;
    const place = this.siteTags.get(r.place)?.el.querySelector(".site-name")?.textContent ?? "";
    el("div", "role", card).textContent = [r.role ?? (r.kind === "supplier" ? "Contact at the supplier" : "Role not known yet"), r.unit, place].filter(Boolean).join(" · ");
    const day = (s: string) => new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
    const status = el("div", `pc-status ${r.away ? "away" : "ok"}`, card);
    status.textContent = r.away ? (r.away.until ? `Away until ${day(r.away.until)}` : "Away, no return date given") : "Reachable";
    const dl = el("dl", "", card);
    const row = (k: string, v: string) => {
      el("dt", "", dl).textContent = k;
      el("dd", "", dl).textContent = v;
    };
    row("Mails", `${r.mails_out} from us · ${r.mails_in} back`);
    row("Cases", r.cases ? `${r.cases} with this person` : "none yet");
    row("Last contact", r.last ? new Date(r.last).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "–");
    el("div", "note", card).textContent = r.away
      ? "From their out-of-office reply: the agents ask someone else until then."
      : r.role ? "Title from the customer's own documents; the rest from the mail the agents exchanged." : "Known from the mail the agents exchanged.";
    this.card = card;
    this.cardFor = id;
  }

  private onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" && this.card) this.openCard(null);
  };

  /* ---------- camera ---------- */

  /** Choose the distance that keeps every place, and the sky, inside the free part of the view. */
  private reframe() {
    const pts: THREE.Vector3[] = [new THREE.Vector3(VERA.at.x, VERA.at.y + VERA.size * 2.6, VERA.at.z)];
    let minX = -8, maxX = 8, minZ = -9, maxZ = 6;
    for (const s of this.sites.values()) {
      if (s.leaving >= 0) continue;
      const r = s.radius;
      const b = s.rect ?? { x0: s.centre.x - r, x1: s.centre.x + r, z0: s.centre.z - r * 0.8, z1: s.centre.z + r };
      minX = Math.min(minX, b.x0); maxX = Math.max(maxX, b.x1);
      minZ = Math.min(minZ, b.z0); maxZ = Math.max(maxZ, b.z1);
      for (const [x, z] of [[b.x0, b.z1], [b.x1, b.z1], [b.x0, b.z0], [b.x1, b.z0]]) pts.push(new THREE.Vector3(x, 0, z));
      pts.push(s.labelAt.clone().setY(s.labelAt.y + 1.2));
      if (s.kind === "jury") pts.push(new THREE.Vector3(s.centre.x, BENCH_SKY.y + 4.5, s.centre.z)); // the judges' hats on the bench
    }
    // the overseer's office: a room of our building that is not a place of its own
    minX = Math.min(minX, SUITE_RECT.x0); maxX = Math.max(maxX, SUITE_RECT.x1);
    minZ = Math.min(minZ, SUITE_RECT.z0); maxZ = Math.max(maxZ, SUITE_RECT.z1);
    for (const [x, z] of [[SUITE_RECT.x0, SUITE_RECT.z1], [SUITE_RECT.x0, SUITE_RECT.z0]]) pts.push(new THREE.Vector3(x, 0, z));
    pts.push(...this.zoneLabels);
    const target = new THREE.Vector3((minX + maxX) / 2, 2.2, (minZ + maxZ) / 2 + 0.5);
    const cam = this.camera.clone();
    cam.clearViewOffset();
    cam.aspect = this.size.w / this.size.h;
    cam.updateProjectionMatrix();
    const free = clamp((this.size.w - this.insetTo) / this.size.w, 0.2, 1);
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
    const fit = () => {
      let lo = 16, hi = 170;
      for (let i = 0; i < 16; i++) {
        const mid = (lo + hi) / 2;
        if (fits(mid)) hi = mid;
        else lo = mid;
      }
      return hi;
    };
    // the world is wider than it is deep: once the width fits, slide the view so the picture sits in the middle
    // of the screen from top to bottom, then come closer if that leaves room
    let hi = fit();
    const elev = Math.PI / 2 - Math.acos(clamp(this.camDir.y, -1, 1));
    for (let pass = 0; pass < 3; pass++) {
      fits(hi);
      let top = -Infinity, bottom = Infinity;
      for (const p of pts) {
        tmp.copy(p).project(cam);
        top = Math.max(top, tmp.y);
        bottom = Math.min(bottom, tmp.y);
      }
      const shift = (top + bottom) / 2 - (0.86 - 0.93) / 2;
      if (Math.abs(shift) < 0.02) break;
      target.z -= (shift * hi * Math.tan(THREE.MathUtils.degToRad(cam.fov / 2))) / Math.max(0.3, Math.sin(elev));
      hi = fit();
    }
    this.goal.target.copy(target);
    this.goal.dist = hi;
  }

  recenter() {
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
    const bodies = [...this.chars.values(), ...[...this.people.values()].filter((p) => !p.home).map((p) => p.ch)].map((c) => c.bodyMesh);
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
    for (const [pid, p] of this.people) {
      const on = id === `person:${pid}`;
      p.ch.hovered = on;
      p.tag.classList.toggle("hover", on);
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
    const id = this.pick(ev); // also aims the ray
    this.setHover(id);
    const hit = id ? undefined : this.ray.intersectObjects([...this.pins.values()].filter((p) => p.leaving < 0 && p.g.visible).map((p) => p.head), false)[0];
    const caseId = hit ? (hit.object.userData.caseId as number) : null;
    this.hoverPin = caseId;
    const pin = caseId != null ? this.pins.get(caseId) : undefined;
    this.tip.classList.toggle("on", !!pin);
    if (pin) {
      const r = this.renderer.domElement.getBoundingClientRect();
      this.tip.textContent = `${FAMILY_NAME[pin.family] ?? "Case"} · ${pin.title || "an open case"}`;
      this.tip.style.transform = `translate3d(${(ev.clientX - r.left + 14).toFixed(0)}px, ${(ev.clientY - r.top + 12).toFixed(0)}px, 0)`;
      this.renderer.domElement.style.cursor = "pointer";
    }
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
    if (id?.startsWith("person:")) {
      const pid = id.slice("person:".length);
      this.people.get(pid)?.ch.hop();
      return this.openCard(this.cardFor === pid ? null : pid);
    }
    if (this.card) this.openCard(null);
    if (id?.startsWith("~juror:")) {
      // a juror is not an agent: its bench's panel says what it judges and how well
      this.chars.get(id)?.hop();
      this.hooks.onOpen?.({ kind: "jury" });
    } else if (id?.startsWith("worker-") || id?.startsWith("~")) this.chars.get(id)?.hop(); // not agents: nothing to open
    else if (id) {
      this.chars.get(id)?.hop();
      this.hooks.onSelect(id);
    } else this.hooks.onSelect(null);
  };
  private onLeave = () => {
    this.setHover(null);
    this.hoverPin = null;
    this.tip.classList.remove("on");
  };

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
    for (const p of this.people.values()) {
      p.ch.update(real, t, 1);
      const l = p.leisure;
      if (!l) continue;
      // swimmers bob in the water; the ones on the lawn hop now and then, as if catching the ball
      if (l.kind === "pool") p.ch.root.position.y = l.y + 0.06 * Math.sin(t * 1.8 + p.ch.root.position.x);
      else if (l.kind === "lawn" && t > l.next) {
        p.ch.hop();
        l.next = t + 1.2 + Math.random() * 1.6;
      }
    }
    this.tickGaze(t);
    if (this.leavingChars.length) {
      for (const ch of this.leavingChars) ch.update(dt, t, this.speed);
      this.leavingChars = this.leavingChars.filter((ch) => {
        if (!ch.gone) return true;
        this.scene.remove(ch.root);
        ch.dispose();
        return false;
      });
    }

    this.tickPins();
    this.tickFixtures(t);
    for (const s of this.sites.values()) {
      s.tick?.(this.now);
      if (s.leaving >= 0) {
        const k = clamp((this.now - s.leaving) / 0.6, 0, 1);
        s.group.scale.setScalar(Math.max(0.001, 1 - easeOut(k)));
        if (s.road) setRoad(s.road, Math.max(0.001, 1 - k));
        if (k >= 1) this.dropSite(s);
      } else if (s.born > -50) {
        const age = this.now - s.born;
        const k = clamp((age - 0.5) / 0.75, 0, 1);
        s.group.scale.set(1, Math.max(0.001, overshoot(k)), 1);
        s.group.position.y = (1 - easeOut(clamp(age / 0.5, 0, 1))) * -0.01;
        s.group.visible = age > 0.5;
        if (s.road) setRoad(s.road, Math.max(0.001, easeOut(clamp(age / 0.7, 0, 1))));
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
    this.hemi.intensity = (1.75 - dim * 0.5) * (1 - sd * 0.62);
    this.key.intensity = (1.55 - dim * 0.5) * (1 - sd * 0.7);
    if (this.story) this.tickStory(t);

    // camera
    const inset = this.inset.step(this.insetTo, real);
    if (Math.abs(inset - this.lastInset) > 0.5) {
      this.lastInset = inset;
      // the HUD covers the left edge (dock and panels): move the picture right by half of it
      if (inset > 1) this.camera.setViewOffset(this.size.w, this.size.h, -inset / 2, 0, this.size.w, this.size.h);
      else this.camera.clearViewOffset();
    }
    if (this.auto) {
      const k = 1 - Math.exp(-real * (this.story ? 1.8 : 2.6));
      const goal = this.story ? this.storyGoal : this.goal;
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
    for (const tag of this.fixtureTags.values()) put(tag);
    for (const [id, p] of this.people) {
      const show = !p.home && (p.ch.hovered || p.ch.selected || !!p.row.away);
      p.tag.style.visibility = show ? "" : "hidden";
      if (!show && this.cardFor !== id) continue;
      p.ch.top(tmp).project(this.camera);
      const x = (tmp.x * 0.5 + 0.5) * w, y = (-tmp.y * 0.5 + 0.5) * h;
      if (show) p.tag.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
      if (this.cardFor === id && this.card) this.card.style.transform = `translate3d(${(x + 18).toFixed(1)}px, ${(y - 10).toFixed(1)}px, 0)`;
    }
    this.declutter();
  }

  /** Agents standing together: the one in front (or the one you look at) keeps its full label where it is; a label
   *  behind it gives up its live lines and rises above the ones it would cover, so every name and job stays legible. */
  private declutter() {
    const list = [...this.tags.entries()].filter(([, t]) => t.el.style.visibility !== "hidden");
    const rank = ([id, t]: [string, AgentTag]) =>
      (id === this.selected ? 1e6 : 0) + (id === this.hovered ? 5e5 : 0) + ((t.bubbleUntil ?? 0) > this.now ? 1e4 : 0) + (t.sy ?? 0);
    list.sort((a, b) => rank(b) - rank(a));
    const kept: { t: Tag; x: number; top: number; bottom: number; w: number }[] = [];
    // fixtures do not move: agents' labels rise above them; of two book chips that touch, the bigger book shows
    const chips: { x: number; y: number; w: number; n: number; t: SiteTag }[] = [];
    for (const t of this.fixtureTags.values()) {
      if (t.el.style.visibility === "hidden") continue;
      const stack = t.el.firstElementChild as HTMLElement | null;
      const fw = stack?.offsetWidth ?? 80, fh = stack?.offsetHeight ?? 30;
      if (t.el.classList.contains("chip")) {
        chips.push({ x: t.sx ?? 0, y: t.sy ?? 0, w: fw, n: Number((t.el.querySelector(".site-name") as HTMLElement | null)?.dataset.n ?? 0), t });
        continue;
      }
      // the label's body sits above its anchor; its sub-lines hang below the name
      kept.push({ t, x: t.sx ?? 0, top: (t.sy ?? 0) - fh, bottom: (t.sy ?? 0) + 4, w: fw });
    }
    chips.sort((a, b) => b.n - a.n);
    const shown: typeof chips = [];
    for (const c of chips) {
      const clash = shown.some((k) => Math.abs(k.x - c.x) < (k.w + c.w) / 2 + 3 && Math.abs(k.y - c.y) < 20);
      c.t.el.classList.toggle("crowded", clash);
      if (!clash) shown.push(c);
    }
    for (const [, t] of list) {
      const x = t.sx ?? 0, y = t.sy ?? 0;
      const near = kept.filter((k) => Math.abs(k.x - x) < 170 && Math.abs(k.bottom - y) < 90);
      t.el.classList.toggle("compact", near.length > 0);
      const stack = t.el.firstElementChild as HTMLElement | null;
      const w = stack?.offsetWidth ?? 120, h = stack?.offsetHeight ?? 40;
      // rise until the label's bottom clears the top of every kept label it overlaps sideways
      // whole pixels and a bounded number of passes: a rounding error must never keep it rising forever
      let lift = 0;
      for (let pass = 0, moved = true; moved && pass < 12; pass++) {
        moved = false;
        for (const k of kept) {
          if (Math.abs(k.x - x) >= (k.w + w) / 2 + 4) continue;
          const bottom = y - 4 - lift, top = bottom - h;
          if (bottom > k.top - 2.5 && top < k.bottom) {
            lift = Math.ceil(y - 4 - (k.top - 3));
            moved = true;
          }
        }
      }
      lift = Math.min(Math.max(0, Math.round(lift)), 160);
      if (t.lift !== lift) {
        t.lift = lift;
        t.el.style.setProperty("--lift", `${lift}px`);
        t.el.classList.toggle("lifted", lift > 0);
      }
      kept.push({ t, x, top: y - 4 - lift - h, bottom: y - 4 - lift, w });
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
    window.removeEventListener("keydown", this.onKey);
    for (const p of this.people.values()) p.ch.dispose();
    this.controls.dispose();
    this.scene.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
    });
    this.renderer.dispose();
    dom.remove();
    this.layer.remove();
    this.host.querySelectorAll(".case-tip, .case-legend").forEach((e) => e.remove());
  }
}
