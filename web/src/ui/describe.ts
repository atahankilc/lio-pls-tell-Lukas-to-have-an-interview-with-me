/* One plain line per event, for the inspector's history. */
import type { WorldEvent } from "../api";
import { money, nameOf, placeFallbackName, type WorldState } from "../state";

const clip = (v: unknown, n: number) => {
  const t = typeof v === "string" ? v.trim() : "";
  return t.length > n ? t.slice(0, n - 1).trimEnd() + "…" : t;
};

export function placeName(s: WorldState, id: string): string {
  if (id === "sky") return "Above the world";
  if (id === "road") return "On the road";
  return s.places[id]?.name || placeFallbackName(id);
}

export function describeEvent(e: WorldEvent, s: WorldState): string | null {
  const p = e.payload || {};
  switch (e.type) {
    case "agent.hired": return `Hired by ${nameOf(s, p.by)}. ${clip(p.reason, 120)}`;
    case "agent.updated": return `Changed by ${nameOf(s, p.by)} (v${p.version}). ${clip(p.reason, 120)}`;
    case "agent.fired": return `Let go by ${nameOf(s, p.by)}. ${clip(p.reason, 120)}`;
    case "agent.moved": return `Went to ${placeName(s, String(p.to))}`;
    case "agent.activity": return p.activity ? clip(p.activity, 120) : null;
    case "agent.turn_started": return null;
    case "agent.turn_finished": {
      const cost = typeof p.cost_usd === "number" ? `$${p.cost_usd.toFixed(4)}` : "";
      return `Finished a turn${cost ? ` for ${cost}` : ""}${p.summary ? `: ${clip(p.summary, 110)}` : ""}${p.error ? ` (error: ${clip(p.error, 80)})` : ""}`;
    }
    case "tool.called": return `Used ${p.tool}`;
    case "tool.finished": return p.ok === false ? `${p.tool} failed: ${clip(p.result_preview, 90)}` : null;
    case "message.sent": return `To ${nameOf(s, p.to).replace(/^You$/, "you")}: ${clip(p.preview, 120)}`;
    case "email.sent": return `Wrote to ${p.to_name || placeName(s, String(p.party))}: ${clip(p.subject, 90)}`;
    case "email.received": return `Mail from ${p.from_name || placeName(s, String(p.party))}: ${clip(p.subject, 90)}`;
    case "place.discovered": return `Found ${p.name || placeName(s, String(p.place))}`;
    case "case.opened": return `Opened a case: ${clip(p.title, 90)}${typeof p.value_amount === "number" ? ` (${money(p.value_amount, p.value_currency)})` : ""}`;
    case "objective.updated": return `Objective ${p.status || "updated"}: ${clip(p.title, 80)}${p.waiting_for ? `, waiting for ${clip(p.waiting_for, 60)}` : ""}`;
    case "case.updated": return `Case ${String(p.status || "updated").replace(/_/g, " ")}. ${clip(p.summary, 100)}`;
    case "approval.requested": return `Asked ${p.approver}: ${clip(p.question, 110)}`;
    case "approval.decided": return `Answer: ${p.status}. ${clip(p.answer, 100)}`;
    case "memory.added": return `Noted: ${clip(p.preview, 110)}`;
    case "review.completed": return `Reviewed ${nameOf(s, p.subject_agent)}: ${clip(p.verdict, 30)}. ${clip(p.decision, 120)}`;
    case "eval.created": return `Added a check, ${p.name}: ${clip(p.description, 100)}`;
    case "eval.scored": return `Scored ${nameOf(s, p.subject_agent)} on ${p.name}: ${p.value}`;
    case "document.read": return `Read ${clip(p.path, 80)}`;
    default: return null;
  }
}

export function clock(ts: string): string {
  const d = new Date(ts);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function usd(n: number): string {
  if (n === 0) return "$0.00";
  return n < 1 ? `$${n.toFixed(n < 0.1 ? 3 : 2)}` : `$${n.toFixed(2)}`;
}
