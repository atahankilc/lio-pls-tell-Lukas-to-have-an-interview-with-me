/* The backend contract (docs/architecture.md): types and the few calls the world needs. */

const fromQuery = new URLSearchParams(location.search).get("api");
export const API_URL = (fromQuery || import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");

export type Tier = "senior" | "mid" | "junior";

export interface AgentPublic {
  id: string;
  name: string;
  title: string;
  role: string;
  tier: Tier | string;
  model?: string | null;
  effort?: string | null;
  status?: string;
  location?: string;
  activity?: string;
  manager_id?: string | null;
  scope?: Record<string, unknown>;
  appearance?: { accessory?: string; color?: string } | null;
  version?: number;
  created_by?: string;
  created_at?: string;
}

export interface WorldEvent {
  id: number;
  ts: string;
  type: string;
  agent_id: string | null;
  customer_id: string | null;
  payload: Record<string, any>;
}

export interface CaseRow {
  id: number;
  subject?: Record<string, unknown>;
  evidence?: { source?: string; quote?: string; [k: string]: unknown }[];
  customer_id: string;
  type: string;
  title: string;
  status: string;
  owner_agent_id: string | null;
  summary: string;
  value_amount: number | null;
  value_currency: string | null;
  /** When it bites: for a shortage, the day the part runs out (D-043). */
  deadline_at?: string | null;
  created_at: string;
  updated_at: string;
}

/** One evaluator and its latest calibration, from GET /api/evals/status. */
/** One source of labels in a calibration: how the judge did on the items that source labelled. */
export interface LabelerRates {
  tpr: number | null;
  tnr: number | null;
  tpr_low?: number | null;
  tnr_low?: number | null;
  n_fail: number;
  n_pass: number;
}

export interface EvaluatorRow {
  name: string;
  kind: string; // "code", "judge", "judge (pre-send mail checker)"
  version: number | string;
  active: boolean;
  used: boolean;
  calibration: ({ calibrated: boolean; tpr: number | null; tnr: number | null; n_fail: number; n_pass: number; at: string;
    tpr_low?: number | null; tnr_low?: number | null; split?: string; by_labeler?: Record<string, LabelerRates> }) | null;
  alarm?: string | null;
  pass_rates?: Record<string, { judge_pass_rate: number | null; threads_answered_rate: number | null }>;
}

/** GET /api/evals/status in full: every evaluator, the bar a judge must clear, and the gold sets behind it. */
export interface EvalStatus {
  evaluators: EvaluatorRow[];
  bar: { tpr: number; tnr: number; min_per_label: number };
  gold?: Record<string, { items: number; unlabelled: number; by_label: Record<string, number> }>;
  reported_split?: string;
  labels_note?: string;
}

/** GET /api/management/evaluators: what each evaluator checks, and how it scored lately. */
export interface EvaluatorInfo {
  name: string;
  kind: string;
  description: string;
  applies_to: string;
  active: boolean;
  version: number;
  prompt: string;
  created_at: string;
  recent: { mean: number; n: number; version: number; used: boolean } | null;
}

/** The outcome funnel of one customer, from GET /api/evals/outcomes. */
export interface Funnel {
  customer_id: string;
  cases: number;
  reached: Record<string, number>;
  median_hours_from_previous_step: Record<string, number | null>;
  /** Amount at stake of resolved cases: not money won (D-060). */
  money_resolved: Record<string, number>;
  resolved_by?: Record<string, number>;
  /** D-060: at risk (open, no claim yet), claimed (our notice went out), recovered (the supplier's evidence). */
  money?: {
    at_risk: Record<string, number>;
    claimed: Record<string, number>;
    recovered: Record<string, number>;
    cases: { at_risk: number; claimed: number; recovered: number };
  };
  /** Where the cases stand (D-060). */
  by_state?: {
    open: number;
    waiting: { customer: number; supplier: number; data: number };
    watch: number;
    closed: { supplier: number; enforced: number; decision: number; no_action: number; dropped: number };
  };
  dropped: number;
  open: number;
}

export interface ApprovalRow {
  id: number;
  case_id: number | null;
  requested_by: string;
  approver: string;
  question: string;
  status: string;
  answer: string;
  recommended?: string | null;
  due_at?: string | null;
  created_at: string;
  /** Set while it waits in the decision box for its batch; absent when the server does not say. */
  queued_at?: string | null;
}

export interface KnowledgeCoverage {
  indexed: number;
  failed: number;
  pending: number;
  cost_usd: number;
  clerk?: { name: string; title: string };
  by_type: Record<string, { documents: number; failed: number; records: number; unverified: number; cost: number }>;
}

export interface PlaceRow {
  id: string;
  kind: string;
  name: string;
}

export interface AgentDetail extends AgentPublic {
  system_prompt: string;
  tools: string[];
  duties: { instruction: string; every_minutes: number }[];
  versions: { version: number; reason: string; changed_by: string; created_at: string; snapshot: Record<string, any> }[];
  memories: { id: number; subject: string; kind: string; content: string; source: string; created_at: string }[];
  recent_events: WorldEvent[];
  cases: CaseRow[];
}

export interface MessageRow {
  id: number;
  thread_id: string;
  from_id: string;
  to_id: string;
  kind: string;
  body: string;
  created_at: string;
}

export interface MailThread {
  id: number;
  customer_id: string;
  counterpart_name: string;
  counterpart_address: string;
  kind: string;
  party_key: string;
  party: string;
  owner_agent_id: string | null;
  case_id: number | null;
  subject: string;
  status: string;
  created_at: string;
  updated_at: string;
  messages: number;
  unread: number;
  last_direction: string;
  last_at: string;
  last_preview: string;
}

export interface MailMessage {
  id: number;
  thread_id: number;
  direction: string; // in | out
  from: string;
  to: string;
  subject: string;
  text: string;
  at: string;
  agent_id: string | null;
  dry_run?: boolean;
}

export interface MailDraft {
  id: number;
  op: string;
  status: string; // pending | approved | rejected
  agent_id: string;
  customer_id: string;
  thread_id: number | null;
  to: string;
  to_name: string;
  to_kind: string;
  party_key: string;
  case_id: number | null;
  subject: string;
  body: string;
  text: string;
  message_id: number | null;
  decided_by: string | null;
  note: string;
  reviewer: string | null;
  created_at: string;
  decided_at: string | null;
}

export interface ScoreStat {
  mean: number | null;
  n: number;
}

export interface Performance {
  agent_id: string;
  current_version: number;
  turns: number;
  cost_usd: number;
  cost_per_turn_usd: number;
  input_tokens: number;
  output_tokens: number;
  tool_calls: number;
  tool_errors: number;
  tool_error_rate: number;
  latency_median_s?: number;
  scores: Record<string, ScoreStat>;
  mail?: {
    autonomy: string;
    source?: string;
    reviewer?: string | null;
    as_author?: { drafts: number; pending: number; approved: number; rejected: number; approval_rate: number | null; emails_sent: number; recent_rejections?: { draft_id: number; subject: string; note: string }[] };
    as_reviewer?: Record<string, number | null>;
  };
  since_last_review?: {
    reviewed_at: string;
    verdict: string;
    decision: string;
    scores?: Record<string, { then?: ScoreStat; now?: ScoreStat; delta: number | null }>;
  } | null;
  langfuse?: { enabled: boolean; last_error: string };
}

export interface ChangeAttempt {
  attempt_id: number;
  agent_id: string;
  kind: string;
  at: string;
  by: string;
  versions: number[];
  changes: Record<string, [unknown, unknown]>;
  problem: string;
  reason: string;
  predicted: { effect?: string; metric?: string | null; direction?: string | null };
  observed: {
    turns?: number;
    cost_per_turn_usd?: { before: number | null; after: number | null };
    tool_error_rate?: { before: number | null; after: number | null };
    scores?: Record<string, { before: ScoreStat | null; after: ScoreStat | null }>;
  };
}

export interface TurnRow {
  id: number;
  agent_id: string;
  agent_version: number;
  trigger: string;
  status: string;
  model: string;
  tier: string;
  case_id: number | null;
  summary: string;
  error: string;
  tool_calls: number;
  tool_errors: number;
  cost_usd: number;
  trace_url: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface RuntimeStatus {
  running: boolean;
  llm_ready?: boolean;
  last_error?: string;
}

export interface Objective {
  id: number;
  customer_id: string | null;
  title: string;
  why: string | null;
  owner: string | null;
  status: string; // proposed | active | waiting | done | dropped
  progress: string | null;
  next_step: string | null;
  waiting_for: string | null;
  case_ids: number[] | null;
  created_by: string | null;
  updated_at: string | null;
}

export interface CoverageCounts {
  files: number;
  bytes: number;
  read: number;
  loaded: number;
  opened: number;
  unseen: number;
  stale: number;
  understood: number;
}

export interface Coverage {
  customer_id: string;
  totals: CoverageCounts;
  folders: (CoverageCounts & { kind: "folder"; id: string })[];
  places: (CoverageCounts & { kind: "place"; id: string; name: string })[];
  tables: { name: string; rows: number; place: string | null }[];
  last_sync: string | null;
  last_drop: { at: string; added: number; changed: number; removed: number } | null;
  knowledge: { kb_entries: number; agent_memories: number; agents_with_memories: number };
}

export interface TimelineStep {
  ts: string;
  kind: string;
  actor: string | null;
  actor_name: string | null;
  target: string | null;
  target_name: string | null;
  place: string | null;
  title: string | null;
  detail: string | null;
  refs: {
    turn_id?: string | null;
    trace_url?: string | null;
    message_id?: number | null;
    thread_id?: number | null;
    draft_id?: number | null;
    approval_id?: number | null;
    objective_id?: number | null;
    sources?: string[] | null;
  } | null;
}

export interface CaseTimeline {
  case: { id: number; title: string; type: string; status: string; owner: string | null; value_amount: number | null; value_currency: string | null; summary: string | null; created_at: string; updated_at: string };
  participants: string[];
  places: string[];
  steps: TimelineStep[];
}

export type FlowLane = "data" | "team" | "checks" | "customer" | "supplier";

export interface FlowChip {
  label: string;
  tone: "ok" | "bad" | "warn" | "info";
  why?: string;
}

export interface FlowItem {
  ts?: string | null;
  title: string;
  text?: string;
  sub?: string;
  concluded?: string;
  status?: string;
  sources?: string[];
  url?: string | null;
  recommended?: boolean;
}

/** One act in a case's flow, in the lane of whoever acted (GET /api/runtime/cases/{id}/flow). */
export interface FlowNode {
  id: string;
  ts: string | null;
  end_ts?: string | null;
  kind: "indexed" | "detected" | "redetected" | "opened" | "assigned" | "work" | "worker" | "note" | "check" | "review" | "mail_out" | "mail_in" | "ask" | "decision" | "closed";
  lane: FlowLane;
  actor: string | null;
  actor_name: string;
  to_lane: FlowLane | null;
  to_name: string | null;
  to_actor: string | null;
  title: string;
  text: string;
  body: string;
  items: FlowItem[];
  chips: FlowChip[];
  refs: { trace_url?: string; thread_id?: number; approval_id?: number; draft_id?: number; message_id?: number };
}

export interface FlowOpenItem {
  kind: "decision" | "reply" | "our_move" | "draft";
  title: string;
  text: string;
  since: string | null;
  due?: string | null;
  approval_id?: number;
  thread_id?: number;
  draft_id?: number;
}

/* ---------- human in the loop (D-054) ---------- */

export interface NeedsYouBase {
  key: string;
  id: number;
  case_id: number | null;
  case_title: string;
  created_at: string;
  due_at: string | null;
  author: { id: string | null; name: string; title: string };
}
export interface TrustRecord {
  approved: number;
  edited: number;
  rejected: number;
  reviewed: number;
}
export type TrustScope = "case" | "supplier" | "person" | "agent" | "customer";
export interface TrustOption {
  scope: TrustScope;
  key: string;
  label: string;
  record?: TrustRecord;
}
export interface AutonomyGrant {
  id: number;
  customer_id: string | null;
  scope: TrustScope;
  key: string;
  label: string;
  granted_by: string;
  reason: string;
  created_at: string;
}
export interface NeedsYouDraft extends NeedsYouBase {
  kind: "draft";
  customer_id: string | null;
  trust: TrustOption[];
  to_name: string;
  to: string;
  to_kind: string;
  intent: string;
  op: string;
  subject: string;
  body: string;
  text: string;
  thread_id: number | null;
  checks: { name: string; ok: boolean; note: string }[];
  why: string;
}
export interface DecisionOption {
  key: string;
  action: string;
  effect: string;
  resolution?: string;
}
export interface NeedsYouDecision extends NeedsYouBase {
  kind: "decision";
  customer_id?: string | null;
  trust?: TrustOption[];
  channel: "app" | "mail";
  decider: string;
  basis: string;
  topic: string;
  options: DecisionOption[];
  recommended: string;
  why_now: string;
  after_reply: string;
  evidence: { source: string; quote: string }[];
  thread_id: number | null;
  queued: boolean;
}
export interface NeedsYouStuck extends NeedsYouBase {
  kind: "stuck";
  wakes: number;
  next_action: string;
  summary: string;
}
export type NeedsYouItem = NeedsYouDraft | NeedsYouDecision | NeedsYouStuck;
export interface NeedsYouSummary {
  total: number;
  items: NeedsYouItem[];
  cases: { case_id: number; title: string; draft: number; decision: number; stuck: number }[];
}
export interface ReviewStats {
  approved: number;
  edited: number;
  rejected: number;
  auto_sent: number;
  reviewed: number;
  unchanged_rate: number | null;
}
export interface AutonomyPolicy {
  intent: string;
  tier: number;
  hold: boolean;
  set_by: string;
  to: string[];
  stats: ReviewStats;
}
export interface Lesson {
  id: number;
  customer_id: string;
  rule: string;
  source: string;
  recorded_at: string | null;
}
export type EditReason = "wrong_facts" | "wrong_person" | "commits_too_much" | "tone" | "not_needed" | "polish" | "other";

export interface CaseFlow {
  case: {
    id: number; customer_id: string; title: string; type: string; type_label: string; status: string; stage: string;
    owner: string | null; owner_name: string; value_amount: number | null; value_currency: string | null;
    summary: string; subject: Record<string, unknown>; evidence: { source: string; quote: string }[];
    next_action: string; next_action_at: string | null; waiting_on: string; wait_reason: string;
    deadline_at: string | null; resolution: string; closing_proof: Record<string, unknown>;
    created_at: string; closed_at: string | null; updated_at: string;
    found_by: { id: string; name: string; kind: "detector" | "agent" | "other" };
  };
  objectives: { id: number; title: string; status: string }[];
  open_items: FlowOpenItem[];
  needs_you: NeedsYouItem[];
  actors: { id: string; name: string; lane: FlowLane; count: number; received: number; title: string }[];
  nodes: FlowNode[];
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(API_URL + path, { signal });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

async function post<T>(path: string, body?: unknown, method = "POST"): Promise<T> {
  const r = await fetch(API_URL + path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    let detail = "";
    try {
      detail = (await r.json())?.detail ?? "";
    } catch {
      /* not json */
    }
    throw new Error(typeof detail === "string" && detail ? detail : `${path}: ${r.status}`);
  }
  return r.json();
}

/** One of the customer's or a supplier's people, as the backend knows them. */
export interface PersonRow {
  id: string;
  name: string;
  kind: string; // customer | supplier
  place: string; // the place id they belong to
  role: string | null; // their title, from the customer's own documents
  unit: string | null;
  mails_in: number;
  mails_out: number;
  cases: number;
  last: string | null;
  away: { until: string | null; since: string } | null;
}

export const api = {
  agents: () => get<AgentPublic[]>("/api/agents"),
  world: () => get<{ customers: { id: string; name: string }[]; places: PlaceRow[] }>("/api/world"),
  cases: () => get<CaseRow[]>("/api/cases"),
  approvals: () => get<ApprovalRow[]>("/api/approvals?status=pending"),
  events: (after: number, limit = 2000) => get<WorldEvent[]>(`/api/events?after=${after}&limit=${limit}`),
  agent: (id: string, signal?: AbortSignal) => get<AgentDetail>(`/api/agents/${encodeURIComponent(id)}`, signal),
  messages: (id: string, signal?: AbortSignal) =>
    get<MessageRow[]>(`/api/agents/${encodeURIComponent(id)}/messages?with_id=human`, signal),
  chat: (id: string, body: string, thread_id?: string) =>
    post<MessageRow>(`/api/agents/${encodeURIComponent(id)}/chat`, { body, thread_id }),
  runtimeStatus: () => get<RuntimeStatus>("/api/runtime/status"),
  people: () => get<PersonRow[]>("/api/runtime/people"),
  resume: () => post<RuntimeStatus>("/api/runtime/resume"),
  pause: () => post<RuntimeStatus>("/api/runtime/pause"),
  workspaceFiles: (customerId: string) => get<{ count: number }>(`/api/workspace/${encodeURIComponent(customerId)}/files`),
  knowledgeCoverage: (customerId: string) =>
    get<KnowledgeCoverage>(`/api/knowledge/${encodeURIComponent(customerId)}/coverage`),
  coverage: (customerId: string) => get<Coverage>(`/api/workspace/${encodeURIComponent(customerId)}/coverage`),
  evalStatus: (signal?: AbortSignal) => get<EvalStatus>("/api/evals/status", signal),
  evaluators: (signal?: AbortSignal) => get<EvaluatorInfo[]>("/api/management/evaluators", signal),
  outcomes: (customerId: string) => get<{ now: Funnel }>(`/api/evals/outcomes?customer_id=${encodeURIComponent(customerId)}`),
  caseFlow: (id: number, signal?: AbortSignal) => get<CaseFlow>(`/api/runtime/cases/${id}/flow`, signal),
  caseTimeline: (id: number) => get<CaseTimeline>(`/api/runtime/cases/${id}/timeline`),
  objectives: (includeClosed = true) => get<Objective[]>(`/api/runtime/objectives?include_closed=${includeClosed}`),
  mailThreads: () => get<MailThread[]>("/api/mail/threads"),
  mailThread: (id: number) => get<MailThread & { messages: MailMessage[] }>(`/api/mail/threads/${id}`),
  mailDrafts: (status = "") => get<MailDraft[]>(`/api/mail/drafts?status=${encodeURIComponent(status)}`),
  mailDraft: (id: number) => get<MailDraft>(`/api/mail/drafts/${id}`),
  decideDraft: (id: number, status: "approved" | "rejected", note: string, edit?: { subject?: string; body?: string; reason?: EditReason | "" }) =>
    post<MailDraft>(`/api/mail/drafts/${id}/decide`, { status, note, by: "human", ...(edit ?? {}) }),
  needsYou: (signal?: AbortSignal) => get<NeedsYouSummary>("/api/runtime/needs-you", signal),
  decideOption: (approvalId: number, option: string, answer: string) =>
    post<{ ok: boolean; option: string }>(`/api/runtime/approvals/${approvalId}/decide`, { option, answer }),
  forwardDecision: (approvalId: number) => post<{ thread_id: number }>(`/api/runtime/approvals/${approvalId}/forward`),
  hintCase: (caseId: number, text: string) => post<{ message_id: number }>(`/api/runtime/cases/${caseId}/hint`, { text }),
  autonomy: (signal?: AbortSignal) => get<AutonomyPolicy[]>("/api/runtime/autonomy", signal),
  setAutonomy: (intent: string, hold: boolean) => post<{ intent: string; hold: boolean }>(`/api/runtime/autonomy/${encodeURIComponent(intent)}`, { hold }, "PUT"),
  grants: (signal?: AbortSignal, caseId?: number) =>
    get<AutonomyGrant[]>(`/api/runtime/autonomy/grants${caseId != null ? `?case_id=${caseId}` : ""}`, signal),
  grant: (g: { scope: TrustScope; key: string; customer_id?: string | null; label?: string; reason?: string }) =>
    post<AutonomyGrant & { releasing?: number[] }>("/api/runtime/autonomy/grants", g),
  revokeGrant: (id: number) => post<{ ok: boolean }>(`/api/runtime/autonomy/grants/${id}`, undefined, "DELETE"),
  lessons: (signal?: AbortSignal) => get<Lesson[]>("/api/runtime/lessons", signal),
  dropLesson: (id: number) => post<{ ok: boolean }>(`/api/runtime/lessons/${id}`, undefined, "DELETE"),
  performance: (agentId: string, signal?: AbortSignal) =>
    get<Performance>(`/api/management/performance?agent_id=${encodeURIComponent(agentId)}`, signal),
  changes: (agentId: string, signal?: AbortSignal) =>
    get<{ attempts: ChangeAttempt[] }>(`/api/management/changes?agent_id=${encodeURIComponent(agentId)}&limit=10`, signal),
  turns: (agentId: string, signal?: AbortSignal) =>
    get<TurnRow[]>(`/api/runtime/turns?agent_id=${encodeURIComponent(agentId)}&limit=12`, signal),
  decide: (approvalId: number, status: "approved" | "rejected", answer: string) =>
    post<unknown>(`/api/runtime/approvals/${approvalId}/decide`, { status, answer }),
};

/** Every event after `after`, in pages. */
export async function allEvents(after = 0, onPage?: (n: number) => void): Promise<WorldEvent[]> {
  const out: WorldEvent[] = [];
  const LIMIT = 2000;
  for (;;) {
    const page = await api.events(after, LIMIT);
    out.push(...page);
    onPage?.(out.length);
    if (page.length < LIMIT) return out;
    after = page[page.length - 1].id;
  }
}
