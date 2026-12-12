/* One plain sentence per event, for the narrator line. No model call: the sentence is built
   from the event and the state around it. Outcomes (money found, replies, decisions, objectives
   moving) outrank activity; activity says which objective it serves when the agent owns one. */
import type { WorldEvent } from "../api";
import type { WorldTarget } from "../scene/World";
import { money, nameOf, objectiveOf, type WorldState } from "../state";

export interface Line {
  id: number;
  text: string;
  /** 1 activity, 2 talk, 3 mail and progress, 4 decisions, 5 outcomes a person should notice */
  weight: number;
  tone: "plain" | "money" | "signal" | "good" | "ceo";
  target: WorldTarget | null;
}

const clip = (v: unknown, n: number) => {
  const t = typeof v === "string" ? v.replace(/\s+/g, " ").trim() : "";
  return t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t;
};

const lower = (t: string) => (t ? t[0].toLowerCase() + t.slice(1) : t);

/** "for: <objective>" when the agent owns a live objective. */
function forWhat(s: WorldState, agentId: string | null): string {
  if (!agentId) return "";
  const o = objectiveOf(s, agentId);
  return o ? `, for: ${lower(clip(o.title, 70))}` : "";
}

function fileName(path: unknown): string {
  const t = typeof path === "string" ? path : "";
  const base = t.split("/").pop() || t;
  return clip(base.replace(/\.[a-z0-9]{2,4}$/i, "").replace(/[_-]+/g, " "), 48);
}

export function narrate(e: WorldEvent, s: WorldState): Line | null {
  const p = e.payload || {};
  const id = e.agent_id;
  const who = (x: unknown) => nameOf(s, typeof x === "string" ? x : null);
  const agent = id ? { kind: "agent" as const, id } : null;
  const line = (text: string, weight: number, tone: Line["tone"] = "plain", target: WorldTarget | null = agent): Line => ({ id: e.id, text, weight, tone, target });
  // mail opens the case it belongs to; without one, its writer
  const mail: WorldTarget | null = typeof p.case_id === "number" ? { kind: "story", caseId: p.case_id } : agent;

  switch (e.type) {
    case "case.opened": {
      const worth = typeof p.value_amount === "number" ? ` (${money(p.value_amount, p.value_currency)})` : "";
      return line(`${who(p.owner || id)} found: ${clip(p.title, 110)}${worth}`, 5, "money", { kind: "cases", caseId: p.case_id });
    }
    case "case.updated": {
      const st = String(p.status || "");
      const c = s.cases[p.case_id];
      const title = c ? clip(c.title, 80) : `case ${p.case_id}`;
      if (!st && typeof p.owner === "string" && c && p.by === "overseer") return line(`${who(p.by)} handed ${title} to ${who(p.owner)}`, 3, "ceo", { kind: "cases", caseId: p.case_id });
      if (/resolv|done|closed/.test(st)) return line(`${who(id)} closed ${title}`, 5, "good", { kind: "cases", caseId: p.case_id });
      if (/drop/.test(st)) return line(`${who(id)} dropped ${title}: ${clip(p.summary, 80)}`, 4, "plain", { kind: "cases", caseId: p.case_id });
      return line(`${title}: ${st.replace(/_/g, " ")}`, 2, "plain", { kind: "cases", caseId: p.case_id });
    }
    case "email.received":
      return line(`${clip(p.from_name, 40) || "A reply"} answered ${who(id) === "someone" ? "us" : who(id)}: “${clip(p.preview || p.subject, 110)}”`, 5, "good", mail);
    case "email.sent":
      return line(`${who(id)} wrote to ${clip(p.to_name, 40) || "the other side"}: ${clip(p.subject, 80)}`, 3, "plain", mail);
    case "email.draft_created":
      if (!p.reviewer || p.reviewer === "human")
        return line(`${who(id)} wrote to ${clip(p.to_name, 40)}; the mail waits for your review`, 5, "signal", mail);
      return line(`${who(id)} drafted a mail to ${clip(p.to_name, 40)}; ${who(p.reviewer)} reviews it`, 3, "ceo", mail);
    case "email.draft_decided":
      return line(`${p.by === "human" ? "You" : who(p.by)} ${p.status === "approved" ? "approved" : "sent back"} ${who(id)}'s mail`, 4, p.status === "approved" ? "good" : "signal", mail);
    case "objective.updated": {
      const owner = who(p.owner);
      if (p.status === "waiting" && p.waiting_for) return line(`${owner} is waiting for ${clip(p.waiting_for, 110)}`, 5, "signal", { kind: "agent", id: p.owner });
      if (p.status === "done") return line(`Done: ${clip(p.title, 110)}`, 5, "good", null);
      if (p.status === "dropped") return line(`Dropped: ${clip(p.title, 110)}`, 4, "plain", null);
      return line(`${owner} on “${clip(p.title, 70)}”: ${clip(p.progress || p.next_step, 90)}`, 4, "plain", { kind: "agent", id: p.owner });
    }
    case "agent.hired": {
      const a = p.agent?.id ? s.agents[p.agent.id] : undefined;
      if (!a) return null;
      const by = p.by && p.by !== "system" ? `${who(p.by)} hired` : "Joined:";
      return line(`${by} ${a.name}, ${lower(a.title || a.role)}`, 5, "ceo", { kind: "agent", id: a.id });
    }
    case "agent.fired":
      return line(`${who(p.by)} let ${who(id)} go: ${clip(p.reason, 90)}`, 5, "ceo", null);
    case "agent.updated":
      return line(`${who(p.by)} changed how ${who(id)} works: ${clip(p.reason, 90)}`, 3, "ceo");
    case "approval.requested":
      return line(`${who(id)} asked ${clip(p.approver, 40) || "the customer"} to decide: ${clip(p.question, 100)}`, 5, "signal");
    case "detector.ran":
      return p.new_cases
        ? line(`The checks found ${p.findings} issue${p.findings === 1 ? "" : "s"} in the data and opened ${p.new_cases} new case${p.new_cases === 1 ? "" : "s"}`, 5, "plain", null)
        : null;
    case "mail.checked":
      return p.verdict === "pass" ? null
        : line(`The mail desk sent ${who(id)}'s ${String(p.intent || "mail").replace(/_/g, " ")} back: ${clip(p.reasons, 90)}`, 3, "signal");
    case "eval.calibrated":
      return line(`${clip(String(p.judge || "A judge").replace(/_/g, " "), 40)} ${p.version}: ${p.calibrated ? "now trusted" : "still in training"}`, 4, p.calibrated ? "good" : "plain", null);
    case "overseer.woke": {
      const r = Array.isArray(p.reasons) ? p.reasons.map((x: unknown) => String(x).split(":")[0]).join(", ") : "";
      return line(`${who(id)} is looking at the company${r ? `: ${r}` : ""}`, 3, "ceo");
    }
    case "overseer.note":
      return line(`${who(id)} to you: “${clip(p.text, 110)}”`, 5, "signal");
    case "mapping.updated":
      return line("The customer's tables were mapped onto the common data model", 3, "plain", null);
    case "worker.started":
      return line(`${who(id)} sent a worker: ${clip(p.objective, 100)}`, 3, "plain");
    case "workspace.synced": {
      const n = (p.added || 0) + (p.changed || 0) + (p.removed || 0);
      return n ? line(`New data arrived from the customer: ${n} file${n === 1 ? "" : "s"}`, 4, "plain", null) : null;
    }
    case "place.discovered": {
      const name = s.places[p.place]?.name || clip(p.name, 40);
      return line(`${who(id) === "someone" ? "We" : who(id)} started on ${name}${p.country ? ` (${p.country})` : ""}`, 4, "plain");
    }
    case "review.completed":
      return line(`${who(id)} reviewed ${who(p.subject_agent)}: ${clip(p.verdict, 100)}`, 3, "ceo", { kind: "agent", id: p.subject_agent });
    case "memory.added":
      return p.scope === "company" ? line(`${who(id)} added to what the company knows: ${clip(p.preview, 90)}`, 2) : null;
    case "message.sent": {
      if (p.kind === "wake" || p.from === "system") return null;
      if (p.to === "human") return line(`${who(p.from)} to you: “${clip(p.preview, 110)}”`, 4, "signal", { kind: "agent", id: p.from });
      if (p.from === "human") return null;
      return line(`${who(p.from)} to ${who(p.to)}: “${clip(p.preview, 100)}”`, 2, "plain", { kind: "agent", id: p.from });
    }
    case "document.read":
      return line(`${who(id)} reads ${fileName(p.path)}${forWhat(s, id)}`, 1);
    case "table.loaded":
      return line(`${who(id)} loads the ${clip(p.table || p.name, 40)} table${forWhat(s, id)}`, 1);
    case "agent.activity":
      return p.activity ? line(`${who(id)}: ${lower(clip(p.activity, 70))}${forWhat(s, id)}`, 1) : null;
    default:
      return null;
  }
}

/** What to say when nothing is happening. */
export function standing(s: WorldState): string {
  const objectives = Object.values(s.objectives).filter((o) => o.status === "active" || o.status === "waiting" || o.status === "proposed");
  const waiting = objectives.filter((o) => o.status === "waiting");
  const open = Object.values(s.cases).filter((c) => !/resolv|done|closed|drop/.test(c.status)).length;
  const parts: string[] = [];
  if (objectives.length) parts.push(`${objectives.length} objective${objectives.length === 1 ? "" : "s"} under way`);
  if (waiting.length) parts.push(`${waiting.length} waiting on someone outside`);
  if (open) parts.push(`${open} open case${open === 1 ? "" : "s"}`);
  if (s.running === false) parts.unshift("The company is paused");
  return parts.join(" · ") || "Quiet for now.";
}
