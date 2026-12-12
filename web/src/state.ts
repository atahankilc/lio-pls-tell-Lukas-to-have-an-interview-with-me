/* The world as a pure function of the event stream.

   `reduce(state, event)` never mutates its input, so the same code runs live, folds
   history after a reload, and replays the company's past at any speed. */
import type { AgentPublic, ApprovalRow, CaseRow, Coverage, EvaluatorRow, KnowledgeCoverage, MailDraft, Objective, PlaceRow, WorldEvent } from "./api";

export interface AgentState {
  id: string;
  name: string;
  title: string;
  role: string;
  tier: string;
  model: string | null;
  managerId: string | null;
  accessory: string | null;
  color: string | null;
  version: number;
  location: string;
  activity: string;
  thinking: boolean;
  tool: string | null;
  hiredBy: string;
  costUsd: number;
  turns: number;
  traceUrl: string | null;
  /** What the agent was hired for (customer, supplier), from the backend's scope. */
  scope?: Record<string, unknown>;
}

export interface PlaceState {
  id: string;
  kind: string; // hq | archive | customer | supplier | sky | road | other
  name: string;
  order: number; // discovery order, drives where it is built
}

export interface CaseState {
  id: number;
  title: string;
  type: string;
  status: string;
  amount: number | null;
  currency: string | null;
  ownerId: string | null;
  customerId: string | null;
  subject: Record<string, unknown> | null; // what the case is about, as the agent recorded it
  deadlineAt: string | null; // when it bites; for a shortage, the day the part runs out
  /** Who the case waits on (supplier, customer, decision, data, watch), from case.updated. */
  waitingOn: string | null;
  /** When the case looks again; for a watched order, the day the goods should arrive. */
  nextActionAt: string | null;
  /** When the case started to wait on "watch": the goods had left the supplier (D-061). */
  watchSince: string | null;
  /** What the owner will do next, in its own words, at nextActionAt. */
  nextAction: string | null;
  /** When the case started to wait on whoever it waits on now. */
  waitingSince: string | null;
}

export interface ApprovalState {
  id: number;
  caseId: number | null;
  approver: string;
  question: string;
  agentId: string | null;
  dueAt: string | null;
  recommended: string | null;
  /** Waits in the decision box for the next batch to its decider (D-059). */
  queued: boolean;
}

export interface DraftState {
  id: number;
  authorId: string | null;
  reviewer: string; // agent id or "human"
  subject: string;
  toName: string;
  party: string;
  threadId: number | null;
}

export type FeedTone = "plain" | "ceo" | "money" | "human" | "mail" | "quiet";

export interface FeedItem {
  id: number;
  ts: string;
  agentId: string | null;
  verb: string; // short stamp, e.g. HIRED
  text: string;
  tone: FeedTone;
}

export interface ObjectiveState {
  id: number;
  customerId: string | null;
  title: string;
  why: string | null;
  owner: string | null;
  status: string;
  progress: string | null;
  nextStep: string | null;
  waitingFor: string | null;
  caseIds: number[];
  updatedAt: string | null;
}

export const OBJECTIVE_ORDER = ["waiting", "active", "proposed", "done", "dropped"];
export const isLiveObjective = (st: string) => st === "active" || st === "waiting" || st === "proposed";

/** The objective an agent is working towards: the live objective it owns, waiting ones first. */
export function objectiveOf(s: WorldState, agentId: string): ObjectiveState | null {
  const mine = Object.values(s.objectives).filter((o) => o.owner === agentId && isLiveObjective(o.status));
  mine.sort((a, b) => OBJECTIVE_ORDER.indexOf(a.status) - OBJECTIVE_ORDER.indexOf(b.status) || a.id - b.id);
  return mine[0] ?? null;
}

/** Intake: every file of a customer is read once at ingestion (D-030). Fed by document.indexed. */
export interface IntakeState {
  indexed: number;
  failed: number;
  pending: number;
  records: number;
  unverified: number;
  cost: number;
  last: { path: string; docType: string; via: string; at: string } | null;
  clerk: { name: string; title: string };
}

/** One evaluator in the jury room (D-033): code checks are always trusted, judges only once calibrated. */
export interface JurorState {
  name: string;
  kind: "code" | "judge";
  /** The pre-send mail checker: it also works the mail desk. */
  mailDesk: boolean;
  version: string;
  calibrated: boolean | null; // null: never calibrated
  tpr: number | null; // share of bad items it catches
  tnr: number | null; // share of good items it passes
  used: boolean;
  /** Set when the pre-send checker's pass rate moved enough to wake the overseer; the text says why. */
  alarm: string | null;
}

/** A rule learned from a decider's reply (D-056), a merge of one person's rules, or a lesson from a draft decision. */
export interface RuleEvent {
  kind: "added" | "removed" | "merged" | "guidance";
  person: string; // a name or an address, as the event says it; "" for guidance
  statement: string;
  after: number | null; // for a merge: how many rules the person has after it
  at: string;
}

/** What the company learned from working with one counterpart (D-064): a supplier or a person. */
export interface Experience {
  subject: string; // the counterpart's name
  kind: "supplier" | "person";
  count: number; // patterns learned so far
  statement: string; // the latest pattern in words
  at: string;
}

/** The detectors' last run, from detector.ran. */
export interface AuditState {
  runs: number;
  findings: number;
  newCases: number;
  gone: number;
  at: string | null;
}

export interface WorldState {
  agents: Record<string, AgentState>;
  places: Record<string, PlaceState>;
  cases: Record<number, CaseState>;
  approvals: Record<number, ApprovalState>;
  objectives: Record<number, ObjectiveState>;
  /** One desk per agent who ever worked in the office, in hiring order; a fired agent leaves it empty. */
  desks: { id: string; vacant: boolean }[];
  dataDrops: number; // workspace syncs that brought changes
  files: Record<string, number>; // customer id -> files in its workspace
  docsRead: Record<string, true>; // distinct documents and tables an agent has read
  notes: number; // memories and knowledge-base entries
  coverage: Record<string, Coverage>; // customer id -> what the workspace says we have read (live view only)
  intake: Record<string, IntakeState>; // customer id -> ingestion progress
  places_meta: Record<string, { country?: string }>;
  drafts: Record<number, DraftState>; // outgoing mail waiting for its reviewer
  threadOwner: Record<string, string>; // mail thread id -> the agent who writes on it
  spent: Record<string, number> | null; // per provider, from budget.updated
  limit: Record<string, number> | null;
  spentByKind: Record<string, number> | null; // agents, intake, detection, workers, mail checks, evals
  turnSpend: number; // sum of turn costs, used until a budget event arrives
  jury: Record<string, JurorState>; // evaluator name -> juror (live view: seeded from /api/evals/status)
  audit: AuditState;
  mailDesk: { passed: number; stopped: number };
  /** What the company learned from the people who decide, in order (knowledge.updated). */
  rulebook: RuleEvent[];
  /** Patterns learned from experience, by counterpart ("supplier:<name>" or "person:<name>"). */
  experience: Record<string, Experience>;
  feed: FeedItem[];
  lastId: number;
  lastTs: string | null; // time of the last event folded: "now" for a replay
  running: boolean | null;
  epoch: number; // bumps when the world behind the stream was wiped and restarted
  placeCount: number;
}

const FEED_MAX = 60;

export function emptyState(): WorldState {
  return {
    agents: {},
    places: {
      hq: { id: "hq", kind: "hq", name: "Headquarters", order: 0 },
      jury: { id: "jury", kind: "jury", name: "Jury room", order: 1 },
    },
    cases: {},
    approvals: {},
    objectives: {},
    desks: [],
    dataDrops: 0,
    files: {},
    docsRead: {},
    notes: 0,
    coverage: {},
    intake: {},
    places_meta: {},
    drafts: {},
    threadOwner: {},
    spent: null,
    limit: null,
    spentByKind: null,
    turnSpend: 0,
    jury: {},
    audit: { runs: 0, findings: 0, newCases: 0, gone: 0, at: null },
    mailDesk: { passed: 0, stopped: 0 },
    rulebook: [],
    experience: {},
    feed: [],
    lastId: 0,
    lastTs: null,
    running: null,
    epoch: 0,
    placeCount: 2,
  };
}

export function placeKind(id: string): string {
  if (id === "hq" || id === "archive" || id === "jury" || id === "sky" || id === "road") return id;
  const i = id.indexOf(":");
  const prefix = i > 0 ? id.slice(0, i) : "";
  return prefix === "customer" || prefix === "supplier" ? prefix : "other";
}

/** "supplier:blue-harbor" -> "Blue Harbor", for a place nobody has named yet. */
export function placeFallbackName(id: string): string {
  const key = id.includes(":") ? id.slice(id.indexOf(":") + 1) : id;
  return key.replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) || id;
}

const BUILT = new Set(["hq", "archive", "jury", "customer", "supplier", "other"]);

/** Places that stand from the start and are not counted among suppliers. */
export const FIXED_KINDS = new Set(["hq", "archive", "jury", "customer"]);

/** The overseer works from the balcony above the office (D-037); everyone else where they say they are. */
const homeOf = (role: string, location: string) => (role === "overseer" ? "sky" : location);

function addDesk(s: WorldState, a: AgentState): WorldState {
  if (a.location === "sky") return s; // the boss works from above
  const i = s.desks.findIndex((d) => d.id === a.id);
  if (i >= 0) {
    if (!s.desks[i].vacant) return s;
    const desks = s.desks.slice();
    desks[i] = { id: a.id, vacant: false };
    return { ...s, desks };
  }
  return { ...s, desks: [...s.desks, { id: a.id, vacant: false }] };
}

/** Which building a case is about: a place named in its subject, else its customer, else the office. */
export function placeOfCase(s: WorldState, c: CaseState): string {
  if (c.subject)
    for (const v of Object.values(c.subject))
      if (typeof v === "string" || typeof v === "number") {
        for (const kind of ["supplier", "customer"])
          for (const key of [`${kind}:${v}`, `${kind}:${String(v).toLowerCase()}`]) if (s.places[key]) return key;
      }
  if (c.customerId && s.places[`customer:${c.customerId}`]) return `customer:${c.customerId}`;
  const customers = Object.values(s.places).filter((p) => p.kind === "customer");
  return customers.length === 1 ? customers[0].id : "hq";
}

/** The family a case belongs to, for its colour: money, supply, quality, contract or other. */
export function caseFamily(type: string): "money" | "supply" | "quality" | "contract" | "other" {
  const t = type.toLowerCase();
  if (/quality|inspect|defect|reject|fail|lot/.test(t)) return "quality";
  if (/deliver|late|receipt|short|stock|supply|ship|release|shortage/.test(t)) return "supply";
  if (/contract|renewal|terms|notice|agreement/.test(t)) return "contract";
  if (/price|invoice|pay|cost|claim|credit|variance/.test(t)) return "money";
  return "other";
}

function withPlace(s: WorldState, id: unknown, name?: string, kind?: string): WorldState {
  if (typeof id !== "string" || !id) return s;
  const k = kind && BUILT.has(kind) ? kind : placeKind(id);
  if (!BUILT.has(k)) return s; // sky and road are not buildings
  const known = s.places[id];
  if (known) {
    if (!name || known.name === name) return s;
    return { ...s, places: { ...s.places, [id]: { ...known, name } } };
  }
  const place: PlaceState = { id, kind: k, name: name || placeFallbackName(id), order: s.placeCount };
  return { ...s, places: { ...s.places, [id]: place }, placeCount: s.placeCount + 1 };
}

export function agentFromPublic(a: AgentPublic, hiredBy = "system"): AgentState {
  return {
    id: a.id,
    name: a.name || a.id,
    title: a.title || "",
    role: a.role || "",
    tier: a.tier || "mid",
    model: a.model ?? null,
    managerId: a.manager_id ?? null,
    accessory: a.appearance?.accessory || null,
    color: a.appearance?.color || null,
    version: a.version ?? 1,
    location: homeOf(a.role || "", a.location || "hq"),
    activity: a.activity || "",
    thinking: false,
    tool: null,
    hiredBy: a.created_by || hiredBy,
    costUsd: 0,
    turns: 0,
    traceUrl: null,
    scope: a.scope ?? undefined,
  };
}

function patchAgent(s: WorldState, id: string | null, patch: Partial<AgentState>): WorldState {
  if (!id) return s;
  const a = s.agents[id];
  if (!a) return s;
  return { ...s, agents: { ...s.agents, [id]: { ...a, ...patch } } };
}

export function nameOf(s: WorldState, id: string | null | undefined): string {
  if (!id) return "Someone";
  if (id === "human") return "You";
  if (id === "system") return "The system";
  return s.agents[id]?.name || id;
}

/** Whoever writes on a mail thread: the event's agent when it is one of ours, else the thread's owner. */
export function mailAgent(s: WorldState, id: string | null, thread: unknown): string | null {
  if (id && s.agents[id]) return id;
  const owner = thread != null ? s.threadOwner[String(thread)] : undefined;
  return owner && s.agents[owner] ? owner : null;
}

function ownThread(s: WorldState, thread: unknown, id: string | null): WorldState {
  if (thread == null || !id || id === "human" || id === "system") return s;
  const k = String(thread);
  if (s.threadOwner[k] === id) return s;
  return { ...s, threadOwner: { ...s.threadOwner, [k]: id } };
}

function feed(s: WorldState, e: WorldEvent, verb: string, text: string, tone: FeedTone = "plain"): WorldState {
  const item: FeedItem = { id: e.id, ts: e.ts, agentId: e.agent_id, verb, text, tone };
  const next = s.feed.length >= FEED_MAX ? s.feed.slice(s.feed.length - FEED_MAX + 1) : s.feed.slice();
  next.push(item);
  return { ...s, feed: next };
}

export function money(amount: number | null | undefined, currency: string | null | undefined): string {
  if (amount == null) return "";
  const n = Math.round(amount).toLocaleString("en-US");
  return currency ? `${currency} ${n}` : n;
}

export function tierWord(t: string): string {
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}

const TIER_RANK: Record<string, number> = { junior: 0, mid: 1, senior: 2 };
export function tierRank(t: string): number {
  return TIER_RANK[t] ?? 1;
}

const clip = (v: unknown, n: number) => {
  const t = typeof v === "string" ? v.trim() : "";
  return t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t;
};

/** A world restart: everything learned is gone, the fixed places stay. */
function wiped(s: WorldState): WorldState {
  const places: Record<string, PlaceState> = {};
  let n = 0;
  for (const p of Object.values(s.places).sort((a, b) => a.order - b.order))
    if (p.kind !== "supplier" && p.kind !== "other") places[p.id] = { ...p, order: n++ };
  return {
    ...emptyState(),
    places,
    placeCount: n,
    lastId: s.lastId,
    running: s.running,
    epoch: s.epoch + 1,
    jury: s.jury, // the evaluators belong to the code, not to the world that was wiped
  };
}

export function reduce(s: WorldState, e: WorldEvent): WorldState {
  if (e.id <= s.lastId) return s;
  const p = e.payload || {};
  const id = e.agent_id;
  s = { ...s, lastId: e.id, lastTs: e.ts || s.lastTs };

  switch (e.type) {
    case "agent.hired": {
      const pub = p.agent as AgentPublic | undefined;
      if (!pub?.id) return s;
      // A hire for someone we believe is at work means the world we knew was replaced.
      if (s.agents[pub.id]) s = wiped(s);
      const a = agentFromPublic(pub, p.by);
      a.hiredBy = p.by || "system";
      s = withPlace(s, a.location);
      s = { ...s, agents: { ...s.agents, [a.id]: a } };
      s = addDesk(s, a);
      const who = p.by && p.by !== "system" ? `${nameOf(s, p.by)} hired ${a.name}` : `${a.name} joined`;
      return feed(s, e, "Hired", `${who}, ${a.title || a.role}. ${clip(p.reason, 120)}`.trim(), "ceo");
    }
    case "agent.fired": {
      if (!id || !s.agents[id]) return s;
      const a = s.agents[id];
      const agents = { ...s.agents };
      delete agents[id];
      const approvals = Object.fromEntries(Object.entries(s.approvals).filter(([, v]) => v.agentId !== id));
      const drafts = Object.fromEntries(Object.entries(s.drafts).filter(([, v]) => v.authorId !== id));
      const desks = s.desks.map((d) => (d.id === id ? { ...d, vacant: true } : d));
      s = { ...s, agents, approvals, drafts, desks };
      return feed(s, e, "Let go", `${nameOf(s, p.by)} let ${a.name} go. ${clip(p.reason, 120)}`.trim(), "ceo");
    }
    case "agent.updated": {
      if (!id || !s.agents[id]) return s;
      const ch = (p.changes || {}) as Record<string, [unknown, unknown]>;
      const a = s.agents[id];
      const patch: Partial<AgentState> = { version: typeof p.version === "number" ? p.version : a.version + 1 };
      const str = (k: string) => (Array.isArray(ch[k]) && typeof ch[k][1] === "string" ? (ch[k][1] as string) : undefined);
      if (str("tier")) patch.tier = str("tier");
      if (str("name")) patch.name = str("name");
      if (str("title")) patch.title = str("title");
      if (str("role")) patch.role = str("role");
      if (Array.isArray(ch.model)) patch.model = (ch.model[1] as string | null) ?? null;
      if (Array.isArray(ch.scope) && ch.scope[1] && typeof ch.scope[1] === "object") patch.scope = ch.scope[1] as Record<string, unknown>;
      if (Array.isArray(ch.manager_id)) patch.managerId = (ch.manager_id[1] as string | null) ?? null;
      if (Array.isArray(ch.appearance) && ch.appearance[1] && typeof ch.appearance[1] === "object") {
        const ap = ch.appearance[1] as { accessory?: string; color?: string };
        patch.accessory = ap.accessory || null;
        patch.color = ap.color || null;
      }
      s = patchAgent(s, id, patch);
      let what: string;
      if (patch.tier && patch.tier !== a.tier) {
        const up = tierRank(patch.tier) > tierRank(a.tier);
        what = `${nameOf(s, p.by)} moved ${a.name} ${up ? "up" : "down"} to ${patch.tier}`;
      } else {
        const fields = Object.keys(ch).map((k) => k.replace(/_/g, " "));
        what = `${nameOf(s, p.by)} changed ${a.name}'s ${fields.join(", ") || "setup"}`;
      }
      return feed(s, e, patch.tier && patch.tier !== a.tier ? "Tier" : "Retuned", `${what}. ${clip(p.reason, 120)}`.trim(), "ceo");
    }
    case "agent.moved": {
      s = withPlace(s, p.to);
      const role = id ? s.agents[id]?.role ?? "" : "";
      return patchAgent(s, id, { location: homeOf(role, typeof p.to === "string" ? p.to : "hq") });
    }
    case "agent.activity": {
      const patch: Partial<AgentState> = { activity: typeof p.activity === "string" ? p.activity : "" };
      return patchAgent(s, id, patch);
    }
    case "agent.turn_started":
      return patchAgent(s, id, { thinking: true });
    case "agent.turn_finished": {
      const cost = typeof p.cost_usd === "number" ? p.cost_usd : 0;
      const a = id ? s.agents[id] : undefined;
      s = { ...s, turnSpend: s.turnSpend + cost };
      if (!a) return s;
      return patchAgent(s, id, {
        thinking: false,
        tool: null,
        costUsd: a.costUsd + cost,
        turns: a.turns + 1,
        traceUrl: typeof p.trace_url === "string" && p.trace_url ? p.trace_url : a.traceUrl,
      });
    }
    case "tool.called":
      return patchAgent(s, id, { tool: typeof p.tool === "string" ? p.tool : null });
    case "tool.finished":
      return patchAgent(s, id, { tool: null });
    case "message.sent": {
      if (p.from === "system" || p.kind === "wake") return s;
      const human = p.from === "human" || p.to === "human";
      return feed(s, e, "Said", `${nameOf(s, p.from)} to ${nameOf(s, p.to).replace(/^You$/, "you")}: ${clip(p.preview, 140)}`, human ? "human" : "quiet");
    }
    case "email.sent": {
      s = withPlace(s, p.party);
      s = ownThread(s, p.thread_id, id);
      const who = mailAgent(s, id, p.thread_id);
      const to = p.to_name || s.places[p.party]?.name || "someone";
      return feed(s, e, "Mail out", `${who ? nameOf(s, who) : "Someone"} wrote to ${to}: ${clip(p.subject, 100)}`, "mail");
    }
    case "email.received": {
      s = withPlace(s, p.party);
      s = ownThread(s, p.thread_id, id);
      const who = mailAgent(s, id, p.thread_id);
      const from = p.from_name || s.places[p.party]?.name || "Someone";
      return feed(s, e, "Mail in", `${from} replied${who ? ` to ${nameOf(s, who)}` : ""}: ${clip(p.subject, 100)}`, "mail");
    }
    case "email.draft_created": {
      if (typeof p.draft_id !== "number") return s;
      s = withPlace(s, p.party);
      s = ownThread(s, p.thread_id, id);
      const d: DraftState = {
        id: p.draft_id,
        authorId: id,
        reviewer: typeof p.reviewer === "string" && p.reviewer ? p.reviewer : "human",
        subject: p.subject || "",
        toName: p.to_name || "",
        party: p.party || "",
        threadId: typeof p.thread_id === "number" ? p.thread_id : null,
      };
      s = { ...s, drafts: { ...s.drafts, [d.id]: d } };
      const rev = d.reviewer === "human" ? "you" : nameOf(s, d.reviewer);
      return feed(s, e, "Draft", `${nameOf(s, id)} drafted mail to ${d.toName || "someone"} for ${rev} to review: ${clip(d.subject, 80)}`, d.reviewer === "human" ? "human" : "mail");
    }
    case "email.draft_decided": {
      const drafts = { ...s.drafts };
      const d = drafts[p.draft_id];
      delete drafts[p.draft_id];
      s = { ...s, drafts };
      const by = p.by === "human" ? "You" : nameOf(s, p.by);
      const ok = p.status === "approved";
      const what = d?.subject ? `: ${clip(d.subject, 80)}` : "";
      return feed(s, e, ok ? "Approved" : "Rejected", `${by} ${ok ? "approved" : "rejected"} ${nameOf(s, d?.authorId ?? id)}'s draft${what}`, ok ? "mail" : "human");
    }
    case "experiment.completed": {
      const c = p.candidate;
      const cand = typeof c === "string" ? c : c && typeof c === "object" ? Object.entries(c).map(([k, v]) => `${k} ${typeof v === "string" ? clip(v, 30) : JSON.stringify(v)}`).join(", ") : "a change";
      return feed(s, e, "Experiment", `${nameOf(s, id)} tested ${clip(cand, 80)} on ${nameOf(s, p.subject_agent)}`, "ceo");
    }
    case "place.discovered": {
      const known = !!s.places[p.place];
      s = withPlace(s, p.place, typeof p.name === "string" ? p.name : undefined, p.kind);
      if (typeof p.country === "string" && p.country && typeof p.place === "string")
        s = { ...s, places_meta: { ...s.places_meta, [p.place]: { country: p.country } } };
      if (known || !s.places[p.place]) return s;
      return feed(s, e, "Found", `${nameOf(s, id)} found ${s.places[p.place].name}`, "quiet");
    }
    case "case.opened": {
      if (typeof p.case_id !== "number") return s;
      const c: CaseState = {
        id: p.case_id,
        title: p.title || `Case ${p.case_id}`,
        type: p.case_type || "",
        status: "open",
        amount: typeof p.value_amount === "number" ? p.value_amount : null,
        currency: p.value_currency || null,
        ownerId: typeof p.owner === "string" ? p.owner : id,
        customerId: e.customer_id ?? null,
        subject: p.subject && typeof p.subject === "object" ? p.subject : null,
        deadlineAt: typeof p.deadline_at === "string" ? p.deadline_at : null,
        waitingOn: null,
        nextActionAt: null,
        watchSince: null,
        nextAction: null,
        waitingSince: null,
      };
      s = { ...s, cases: { ...s.cases, [c.id]: c } };
      const worth = c.amount != null ? ` (${money(c.amount, c.currency)})` : "";
      return feed(s, e, "Case", `${nameOf(s, id)} opened: ${clip(c.title, 110)}${worth}`, "money");
    }
    case "case.updated": {
      const c = s.cases[p.case_id];
      const status = typeof p.status === "string" ? p.status : c?.status || "open";
      const owner = typeof p.owner === "string" && p.owner ? p.owner : null;
      const deadline = typeof p.deadline_at === "string" ? p.deadline_at : p.deadline_at === null ? null : undefined;
      const waitingOn = typeof p.waiting_on === "string" ? p.waiting_on || null : p.waiting_on === null ? null : undefined;
      const nextAt = typeof p.next_action_at === "string" ? p.next_action_at : p.next_action_at === null ? null : undefined;
      const base: CaseState = c ?? { id: p.case_id, title: `Case ${p.case_id}`, type: "", status, amount: null, currency: null, ownerId: owner ?? id, customerId: e.customer_id ?? null, subject: null, deadlineAt: null, waitingOn: null, nextActionAt: null, watchSince: null, nextAction: null, waitingSince: null };
      const won = waitingOn === undefined ? base.waitingOn : waitingOn;
      const watched = won === "watch" || status === "watch";
      const next: CaseState = {
        ...base,
        status,
        ownerId: owner ?? base.ownerId,
        deadlineAt: deadline === undefined ? base.deadlineAt : deadline,
        waitingOn: won,
        nextActionAt: nextAt === undefined ? base.nextActionAt : nextAt,
        watchSince: watched ? base.watchSince ?? e.ts : null,
        nextAction: typeof p.next_action === "string" ? p.next_action || null : p.next_action === null ? null : base.nextAction,
        // the clock restarts when the case starts waiting on someone else
        waitingSince: won ? (won === base.waitingOn ? base.waitingSince ?? e.ts : e.ts) : null,
      };
      if (typeof p.case_id !== "number") return s;
      s = { ...s, cases: { ...s.cases, [next.id]: next } };
      if (owner && !p.status && c && c.ownerId !== owner)
        return feed(s, e, "Handed over", `${clip(next.title, 80)} now belongs to ${nameOf(s, owner)}`, "ceo");
      return feed(s, e, status.replace(/_/g, " "), `${clip(next.title, 80)}. ${clip(p.summary, 120)}`.trim(), "money");
    }
    case "approval.requested": {
      if (typeof p.approval_id !== "number") return s;
      const a: ApprovalState = {
        id: p.approval_id,
        caseId: typeof p.case_id === "number" ? p.case_id : null,
        approver: p.approver || "a person at the customer",
        question: p.question || "",
        agentId: id,
        dueAt: typeof p.due_at === "string" ? p.due_at : null,
        recommended: typeof p.recommended === "string" ? p.recommended : null,
        queued: p.queued === true && (p.thread_id === null || p.thread_id === undefined),
      };
      s = { ...s, approvals: { ...s.approvals, [a.id]: a } };
      return feed(s, e, "Asks", `${nameOf(s, id)} asks ${a.approver}: ${clip(a.question, 130)}`, "human");
    }
    case "approval.decided": {
      const approvals = { ...s.approvals };
      const a = approvals[p.approval_id];
      delete approvals[p.approval_id];
      s = { ...s, approvals };
      const who = a?.approver || "A person";
      return feed(s, e, String(p.status || "decided"), `${who}: ${clip(p.answer, 130) || p.status}`, "human");
    }
    case "memory.added":
      s = { ...s, notes: s.notes + 1 };
      return feed(s, e, "Learned", `${nameOf(s, id)} ${p.scope === "company" ? "added to the knowledge base" : "noted"}: ${clip(p.preview, 120)}`, "quiet");
    case "review.completed": {
      const subj = nameOf(s, p.subject_agent);
      return feed(s, e, "Review", `${nameOf(s, id)} reviewed ${subj}: ${clip(p.verdict, 40)}. ${clip(p.decision, 150)}`.trim(), "ceo");
    }
    case "eval.created":
      return feed(s, e, "New eval", `${nameOf(s, p.by || id)} added a check, ${p.name}: ${clip(p.description, 110)}`, "ceo");
    case "objective.updated": {
      const oid = Number(p.id);
      if (!Number.isFinite(oid)) return s;
      const prev = s.objectives[oid];
      const str = (v: unknown, keep: string | null) => (typeof v === "string" ? v || null : v === null ? null : keep);
      const o: ObjectiveState = {
        id: oid,
        customerId: prev?.customerId ?? e.customer_id ?? null,
        title: typeof p.title === "string" && p.title ? p.title : prev?.title || `Objective ${oid}`,
        why: prev?.why ?? null,
        owner: str(p.owner, prev?.owner ?? null),
        status: typeof p.status === "string" ? p.status : prev?.status || "active",
        progress: str(p.progress, prev?.progress ?? null),
        nextStep: str(p.next_step, prev?.nextStep ?? null),
        waitingFor: str(p.waiting_for, prev?.waitingFor ?? null),
        caseIds: Array.isArray(p.case_ids) ? p.case_ids.map(Number) : prev?.caseIds ?? [],
        updatedAt: e.ts,
      };
      s = { ...s, objectives: { ...s.objectives, [oid]: o } };
      const verb = !prev ? "New objective" : prev.status !== o.status ? `Objective ${o.status}` : "Objective moved";
      const tail = o.status === "waiting" && o.waitingFor ? ` · waiting for ${o.waitingFor}` : o.progress ? ` · ${o.progress}` : "";
      return feed(s, e, prev ? "Objective" : "Goal", clip(`${verb}: ${o.title}${tail}`, 160), "ceo");
    }
    case "eval.scored":
      // scores arrive after every turn; they show on the agent in the world, not in the feed
      return s;
    case "eval.calibrated": {
      const name = String(p.judge ?? "");
      if (!name) return s;
      const prev = s.jury[name];
      const j: JurorState = {
        name, kind: "judge", mailDesk: prev?.mailDesk ?? false, version: String(p.version ?? prev?.version ?? ""),
        calibrated: !!p.calibrated, tpr: num(p.tpr), tnr: num(p.tnr), used: !!p.calibrated, alarm: prev?.alarm ?? null,
      };
      s = { ...s, jury: { ...s.jury, [name]: j } };
      return feed(s, e, "Calibrated", `${jurorName(name)} ${j.version}: ${j.calibrated ? "now trusted" : "still in training"}, ${rates(j)}`, "ceo");
    }
    case "detector.ran": {
      const audit: AuditState = {
        runs: s.audit.runs + 1, findings: Number(p.findings) || 0, newCases: Number(p.new_cases) || 0,
        gone: Number(p.gone) || 0, at: e.ts,
      };
      s = { ...s, audit };
      if (!audit.newCases && !audit.gone) return s;
      const parts = [`${audit.findings} finding${audit.findings === 1 ? "" : "s"}`];
      if (audit.newCases) parts.push(`${audit.newCases} new case${audit.newCases === 1 ? "" : "s"}`);
      if (audit.gone) parts.push(`${audit.gone} no longer in the data`);
      return feed(s, e, "Audit", `The checks ran over the data: ${parts.join(", ")}`, "money");
    }
    case "mail.checked": {
      const pass = p.verdict === "pass";
      if (p.stage !== "checker" && pass) return s; // the code rules pass every mail; only the checker's verdict is news
      s = { ...s, mailDesk: { passed: s.mailDesk.passed + (pass ? 1 : 0), stopped: s.mailDesk.stopped + (pass ? 0 : 1) } };
      if (pass) return s;
      const what = String(p.intent || "mail").replace(/_/g, " ");
      return feed(s, e, "Stopped", `The mail desk sent ${nameOf(s, id)}'s ${what} back: ${clip(p.reasons, 120)}`, "quiet");
    }
    case "overseer.woke": {
      const reasons = Array.isArray(p.reasons) ? p.reasons.map(String) : [];
      return feed(s, e, "Overseer", `${nameOf(s, id)} looked at the company: ${clip(reasons.join("; "), 140)}`, "ceo");
    }
    case "overseer.note":
      return feed(s, e, "Note", `${nameOf(s, id)} to you: ${clip(p.text, 150)}`, "human");
    case "budget.updated":
      return {
        ...s,
        spent: p.spent_usd && typeof p.spent_usd === "object" ? p.spent_usd : s.spent,
        limit: p.limit_usd && typeof p.limit_usd === "object" ? p.limit_usd : s.limit,
        spentByKind: p.by_kind && typeof p.by_kind === "object" ? p.by_kind : s.spentByKind,
      };
    case "company.resumed":
      return feed({ ...s, running: true }, e, "Clock", "The company is at work", "quiet");
    case "company.paused":
      return feed({ ...s, running: false }, e, "Clock", "The company is paused", "quiet");
    case "workspace.synced": {
      const n = (p.added || 0) + (p.changed || 0) + (p.removed || 0);
      if (n === 0) return s;
      s = withPlace(s, "archive");
      s = { ...s, dataDrops: s.dataDrops + 1 };
      return feed(s, e, "Synced", `New customer data arrived: ${n} file${n === 1 ? "" : "s"} changed`, "quiet");
    }
    case "decision.batch_sent": {
      // the batch left the decision box: to its decider, or into the tray when it is held for the founder
      const ids: unknown[] = Array.isArray(p.approval_ids) ? p.approval_ids : [];
      if (!ids.length) return s;
      const approvals = { ...s.approvals };
      for (const x of ids) if (typeof x === "number" && approvals[x]) approvals[x] = { ...approvals[x], queued: false };
      return { ...s, approvals };
    }
    case "learning.digested":
    case "knowledge.updated": {
      const what = String(p.what ?? "");
      if (e.type === "learning.digested" || what === "experience") {
        const subject = typeof p.subject === "string" ? p.subject.trim() : "";
        if (!subject) return s;
        const kind = p.subject_kind === "person" ? "person" : "supplier";
        const key = `${kind}:${subject.toLowerCase()}`;
        const prev = s.experience[key];
        const patterns: unknown[] = Array.isArray(p.patterns) ? p.patterns : [];
        const first = patterns.length ? patterns[0] : null;
        const firstText = typeof first === "string" ? first : first && typeof first === "object" ? String((first as Record<string, unknown>).statement ?? "") : "";
        const count = typeof p.count === "number" ? p.count : patterns.length || prev?.count || 0;
        const statement = typeof p.statement === "string" && p.statement ? p.statement : firstText || prev?.statement || "";
        return { ...s, experience: { ...s.experience, [key]: { subject, kind, count, statement, at: e.ts } } };
      }
      let r: RuleEvent | null = null;
      if (what === "standing_instruction" && typeof p.person === "string")
        r = { kind: p.op === "removed" ? "removed" : "added", person: p.person, statement: String(p.statement ?? ""), after: null, at: e.ts };
      else if (what === "standing_instructions_merged" && typeof p.person === "string")
        r = { kind: "merged", person: p.person, statement: "", after: typeof p.after === "number" ? p.after : null, at: e.ts };
      else if (what === "guidance") r = { kind: "guidance", person: "", statement: String(p.statement ?? ""), after: null, at: e.ts };
      return r ? { ...s, rulebook: [...s.rulebook, r] } : s;
    }
    case "document.indexed": {
      const cid = e.customer_id ?? "";
      const cur = s.intake[cid] ?? { indexed: 0, failed: 0, pending: 0, records: 0, unverified: 0, cost: 0, last: null,
        clerk: { name: "Intake", title: "Document Controller" } };
      const unverified = Number(p.unverified) || 0;
      const next: IntakeState = {
        ...cur,
        indexed: cur.indexed + 1,
        pending: Math.max(0, cur.pending - 1),
        records: cur.records + Math.max(0, (Number(p.records) || 0) - unverified),
        unverified: cur.unverified + unverified,
        cost: cur.cost + (Number(p.cost_usd) || 0),
        last: { path: String(p.path ?? ""), docType: String(p.doc_type ?? ""), via: String(p.via ?? ""), at: e.ts },
      };
      const key = `doc:${cid}:${p.path ?? ""}`;
      s = withPlace({ ...s, intake: { ...s.intake, [cid]: next } }, "archive");
      return s.docsRead[key] ? s : { ...s, docsRead: { ...s.docsRead, [key]: true } };
    }
    case "document.read":
    case "table.loaded": {
      const key = `${e.type === "table.loaded" ? "table" : "doc"}:${e.customer_id ?? ""}:${p.path ?? p.table ?? p.name ?? ""}`;
      s = withPlace(s, "archive");
      if (s.docsRead[key]) return s;
      return { ...s, docsRead: { ...s.docsRead, [key]: true } };
    }
    default:
      return s;
  }
}

const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** "finding_supported" -> "Finding supported". */
/** What a figure does, in one plain line under its name: from its role and what it was hired for. */
export function doesOf(a: AgentState, s: WorldState): string {
  const sc = a.scope ?? {};
  const place = (id: unknown) => (typeof id === "string" ? s.places[id]?.name : undefined);
  const customer = place(`customer:${sc.customer}`);
  const supplier = place(`supplier:${sc.supplier}`) ?? (typeof sc.supplier === "string" ? sc.supplier.toUpperCase() : undefined);
  switch (a.role) {
    case "overseer":
      return "Watches the whole team and reassigns work that stalls";
    case "account_lead":
      return `Finds ${customer ?? "the customer"}'s supply risks and opens cases`;
    case "case_owner":
      return supplier ? `Works every case with ${supplier}` : "Works one supplier's cases";
    case "worker":
      return "Reads one thing for an agent, then reports back";
    case "auditor":
      return "Checks the data for problems on every sync";
    case "mail desk":
      return "Reads every mail before it leaves";
    default:
      return a.title;
  }
}

export function jurorName(name: string): string {
  const t = name.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

const pct = (v: number | null) => (v == null ? "?" : `${Math.round(v * 100)}%`);

/** "catches bad 89% · passes good 47%" in plain words. */
export function rates(j: JurorState): string {
  return `catches bad ${pct(j.tpr)} · passes good ${pct(j.tnr)}`;
}

export function fold(s: WorldState, events: WorldEvent[]): WorldState {
  for (const e of events) s = reduce(s, e);
  return s;
}

/* Seeding from the GET endpoints: they are the truth for what exists right now,
   which matters when the event history was truncated or wiped. */

export function seedPlaces(s: WorldState, rows: PlaceRow[]): WorldState {
  for (const r of rows) s = withPlace(s, r.id, r.name, r.kind);
  return s;
}

export function seedAgents(s: WorldState, rows: AgentPublic[]): WorldState {
  const agents: Record<string, AgentState> = {};
  for (const r of rows) {
    const known = s.agents[r.id];
    const a = agentFromPublic(r);
    if (known) Object.assign(a, { thinking: known.thinking, tool: known.tool, hiredBy: known.hiredBy, costUsd: known.costUsd, turns: known.turns, traceUrl: known.traceUrl });
    agents[a.id] = a;
    s = withPlace(s, a.location);
    s = addDesk(s, a);
  }
  return { ...s, agents };
}

export function seedCases(s: WorldState, rows: CaseRow[]): WorldState {
  const cases = { ...s.cases };
  for (const r of rows)
    cases[r.id] = {
      id: r.id, title: r.title, type: r.type, status: r.status, amount: r.value_amount, currency: r.value_currency, ownerId: r.owner_agent_id,
      customerId: r.customer_id ?? null, subject: r.subject && typeof r.subject === "object" ? r.subject : null,
      deadlineAt: r.deadline_at ?? null,
      // the list does not say who a case waits on: keep what the events said
      waitingOn: s.cases[r.id]?.waitingOn ?? null,
      nextActionAt: s.cases[r.id]?.nextActionAt ?? null,
      watchSince: s.cases[r.id]?.watchSince ?? null,
      nextAction: s.cases[r.id]?.nextAction ?? null,
      waitingSince: s.cases[r.id]?.waitingSince ?? null,
    };
  return { ...s, cases };
}

export function seedDrafts(s: WorldState, rows: MailDraft[]): WorldState {
  const drafts: Record<number, DraftState> = {};
  let threadOwner = s.threadOwner;
  for (const r of rows) {
    if (r.thread_id != null && r.agent_id && !threadOwner[String(r.thread_id)]) threadOwner = { ...threadOwner, [String(r.thread_id)]: r.agent_id };
    if (r.status === "pending")
      drafts[r.id] = { id: r.id, authorId: r.agent_id, reviewer: r.reviewer || "human", subject: r.subject, toName: r.to_name, party: "", threadId: r.thread_id };
  }
  return { ...s, drafts, threadOwner };
}

export function seedIntake(s: WorldState, cid: string, c: KnowledgeCoverage): WorldState {
  const types = Object.values(c.by_type ?? {});
  const sum = (k: "records" | "unverified") => types.reduce((a, t) => a + (t[k] || 0), 0);
  const last = s.intake[cid]?.last ?? null;
  const intake: IntakeState = {
    indexed: c.indexed, failed: c.failed, pending: c.pending, records: sum("records"), unverified: sum("unverified"),
    cost: c.cost_usd, last, clerk: c.clerk ?? s.intake[cid]?.clerk ?? { name: "Intake", title: "Document Controller" },
  };
  const seeded = { ...s, intake: { ...s.intake, [cid]: intake } };
  return intake.indexed + intake.pending > 0 ? withPlace(seeded, "archive") : seeded;
}

export function seedCoverage(s: WorldState, c: Coverage): WorldState {
  return { ...s, coverage: { ...s.coverage, [c.customer_id]: c } };
}

export function seedFiles(s: WorldState, counts: Record<string, number>): WorldState {
  return { ...s, files: { ...s.files, ...counts } };
}

export function seedObjectives(s: WorldState, rows: Objective[]): WorldState {
  const objectives: Record<number, ObjectiveState> = {};
  for (const r of rows)
    objectives[r.id] = {
      id: r.id, customerId: r.customer_id, title: r.title, why: r.why, owner: r.owner, status: r.status,
      progress: r.progress, nextStep: r.next_step, waitingFor: r.waiting_for, caseIds: r.case_ids ?? [], updatedAt: r.updated_at,
    };
  return { ...s, objectives };
}

export function seedThreads(s: WorldState, rows: { id: number; owner_agent_id: string | null }[]): WorldState {
  let threadOwner = s.threadOwner;
  for (const r of rows) if (r.owner_agent_id) threadOwner = { ...threadOwner, [String(r.id)]: r.owner_agent_id };
  return { ...s, threadOwner };
}

/** The jury from GET /api/evals/status: active evaluators only, their latest calibration. */
export function seedJury(s: WorldState, rows: EvaluatorRow[]): WorldState {
  const jury: Record<string, JurorState> = {};
  for (const r of rows) {
    if (!r.active) continue;
    const judge = r.kind !== "code";
    const c = r.calibration;
    jury[r.name] = {
      name: r.name, kind: judge ? "judge" : "code", mailDesk: /mail checker/.test(r.kind), version: String(r.version),
      calibrated: judge ? (c ? c.calibrated : null) : true, tpr: c?.tpr ?? null, tnr: c?.tnr ?? null, used: r.used,
      alarm: typeof r.alarm === "string" && r.alarm ? r.alarm : null,
    };
  }
  return { ...s, jury };
}

export function seedApprovals(s: WorldState, rows: ApprovalRow[]): WorldState {
  const approvals: Record<number, ApprovalState> = {};
  for (const r of rows)
    if (r.status === "pending")
      approvals[r.id] = { id: r.id, caseId: r.case_id, approver: r.approver, question: r.question, agentId: r.requested_by,
                         dueAt: r.due_at ?? null, recommended: r.recommended ?? null,
                         // the list says whether it still waits for its batch when it can; else trust the events
                         queued: r.queued_at !== undefined ? r.queued_at !== null : s.approvals[r.id]?.queued ?? false };
  return { ...s, approvals };
}

/* Shortage Radar (D-043): open cases that say a part runs out, with the day it does. */

/** A case about stock running short: told apart by its type's words, like caseFamily, never by a key. */
export const isShortage = (type: string) => /stock|shortage|run.?out/i.test(type);

export interface Shortage {
  c: CaseState;
  days: number; // calendar days from "now" to the day it runs out; negative when past
  part: string;
  supplier: string;
}

export function shortages(s: WorldState, customerId?: string): Shortage[] {
  const last = s.lastTs ? Date.parse(s.lastTs) : NaN;
  const at = Number.isFinite(last) ? last : Date.now();
  const out: Shortage[] = [];
  for (const c of Object.values(s.cases)) {
    if (!isOpen(c) || !isShortage(c.type) || !c.deadlineAt) continue;
    if (customerId && c.customerId !== customerId) continue;
    const t = Date.parse(c.deadlineAt);
    if (!Number.isFinite(t)) continue;
    const subj = c.subject ?? {};
    out.push({ c, days: Math.floor(t / 864e5) - Math.floor(at / 864e5), // calendar days (UTC)
       part: String(subj.part ?? ""), supplier: String(subj.supplier ?? "") });
  }
  return out.sort((a, b) => a.days - b.days || (b.c.amount ?? 0) - (a.c.amount ?? 0));
}

/** The case's date is the day the part runs out, or the day it falls below safety stock (D-043): "short" covers both. */
export function outIn(days: number): string {
  if (days < 0) return "short already";
  if (days === 0) return "short today";
  return `short in ${days} day${days === 1 ? "" : "s"}`;
}

/* Derived numbers for the HUD. */

const CLOSED = new Set(["resolved", "dropped", "closed", "done"]);
export const isOpenStatus = (status: string) => !CLOSED.has(status);
export const isOpen = (c: CaseState) => isOpenStatus(c.status);

/** Money at stake in open cases, one total per currency (never summed across). */
export function atStake(s: WorldState): { currency: string; amount: number }[] {
  const by: Record<string, number> = {};
  for (const c of Object.values(s.cases))
    if (isOpen(c) && c.amount != null) by[c.currency || ""] = (by[c.currency || ""] || 0) + c.amount;
  return Object.entries(by)
    .map(([currency, amount]) => ({ currency, amount }))
    .sort((a, b) => b.amount - a.amount);
}

export function spend(s: WorldState): { spent: number; limit: number | null } {
  const sum = (r: Record<string, number> | null) =>
    r ? Object.values(r).reduce((a, b) => a + (typeof b === "number" ? b : 0), 0) : 0;
  const budget = sum(s.spent);
  return { spent: Math.max(budget, s.turnSpend), limit: s.limit ? sum(s.limit) : null };
}

export type ToolFamily = "data" | "doc" | "mail" | "memory" | "talk" | "case" | "manage" | "search" | "tool";

/** A tool's family from its name alone, so tools nobody told us about still get an icon. */
export function toolFamily(name: string): ToolFamily {
  const n = name.toLowerCase();
  if (/mail|inbox|letter/.test(n)) return "mail";
  if (/sql|query|table|duck|csv|sheet|data/.test(n)) return "data";
  if (/doc|file|pdf|read|contract|page|sync|workspace/.test(n)) return "doc";
  if (/remember|recall|forget|memory|kb_|knowledge/.test(n)) return "memory";
  if (/message|colleague|chat|ask/.test(n)) return "talk";
  if (/case|approval/.test(n)) return "case";
  if (/team|perform|review|hire|fire|eval|experiment|agent|tune|score|budget/.test(n)) return "manage";
  if (/search|web|scout|find|lookup/.test(n)) return "search";
  return "tool";
}
