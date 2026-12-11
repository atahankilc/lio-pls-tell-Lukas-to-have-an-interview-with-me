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
  customer_id: string;
  type: string;
  title: string;
  status: string;
  owner_agent_id: string | null;
  summary: string;
  value_amount: number | null;
  value_currency: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalRow {
  id: number;
  case_id: number | null;
  requested_by: string;
  approver: string;
  question: string;
  status: string;
  answer: string;
  created_at: string;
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

export interface RuntimeStatus {
  running: boolean;
  llm_ready?: boolean;
  last_error?: string;
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(API_URL + path, { signal });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(API_URL + path, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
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
  resume: () => post<RuntimeStatus>("/api/runtime/resume"),
  pause: () => post<RuntimeStatus>("/api/runtime/pause"),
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
