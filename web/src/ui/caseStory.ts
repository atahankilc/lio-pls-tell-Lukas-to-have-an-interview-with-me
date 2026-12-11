/* A case's story: the steps the backend records for it, grouped into beats a person can follow.
   A beat is a run of steps of the same sort, at the same place, by the same people: an hour of
   colleagues writing to each other is one beat with a count, a mail and its reply are two. */
import type { CaseTimeline, TimelineStep } from "../api";

export type BeatKind = "evidence" | "discovered" | "work" | "talk" | "review" | "email_out" | "email_in" | "approval" | "objective" | "status";

export interface Beat {
  index: number;
  kind: BeatKind;
  place: string;
  actors: string[]; // agent ids (or "human"), first actor first
  targets: string[];
  steps: TimelineStep[];
  start: string;
  end: string;
  title: string;
}

export const BEAT_LABEL: Record<BeatKind, string> = {
  evidence: "Evidence",
  discovered: "Discovered",
  work: "Work",
  talk: "Team talk",
  review: "Review",
  email_out: "Mail out",
  email_in: "Reply in",
  approval: "Approval",
  objective: "Objective",
  status: "Outcome",
};

/** One colour per kind, shared by the 3D path and the strip. */
export const BEAT_COLOR: Record<BeatKind, string> = {
  evidence: "#7fc8a9",
  discovered: "#e9b213",
  work: "#5fb3a0",
  talk: "#f5f0e2",
  review: "#6f8fe0",
  email_out: "#d9d3c2",
  email_in: "#46c08a",
  approval: "#f0532d",
  objective: "#b784f7",
  status: "#46c08a",
};

function kindOf(s: TimelineStep): BeatKind {
  switch (s.kind) {
    case "message":
    case "handoff":
    case "update":
      return "talk";
    case "draft":
    case "review":
      return "review";
    case "evidence":
    case "discovered":
    case "work":
    case "email_out":
    case "email_in":
    case "approval":
    case "objective":
    case "status":
      return s.kind;
    default:
      return "talk";
  }
}

const join = (names: string[]) => (names.length <= 1 ? names[0] || "" : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`);

function titleOf(b: Omit<Beat, "title">, name: (id: string) => string): string {
  const steps = b.steps;
  if (steps.length === 1) return steps[0].title || BEAT_LABEL[b.kind];
  const who = join(b.actors.map(name));
  if (b.kind === "talk") {
    const n = (k: string) => steps.filter((s) => s.kind === k).length;
    const parts = [n("message") && `${n("message")} message${n("message") === 1 ? "" : "s"}`, n("handoff") && `${n("handoff")} handoff${n("handoff") === 1 ? "" : "s"}`, n("update") && `${n("update")} case edit${n("update") === 1 ? "" : "s"}`].filter(Boolean);
    const people = join([...new Set([...b.actors, ...b.targets])].filter((x) => x !== "system").map(name));
    return `${people} coordinate: ${parts.join(", ")}`;
  }
  if (b.kind === "work" || b.kind === "evidence") return `${who}: ${steps.length} working turns`;
  if (b.kind === "review") return `${who}: ${steps.length} drafts and reviews`;
  return `${steps[0].title} (+${steps.length - 1})`;
}

/** Group a timeline into beats. `casePlace` stands in for steps that happen nowhere in particular. */
export function beatsOf(t: CaseTimeline, casePlace: string, name: (id: string) => string): Beat[] {
  const beats: Beat[] = [];
  for (const s of t.steps) {
    if (s.actor === "system") continue; // notices to agents repeat what the review or the mail already says
    const kind = kindOf(s);
    const place = kind === "talk" || kind === "review" ? "hq" : s.place || casePlace;
    const actor = s.actor || (kind === "email_in" ? "" : "human");
    const last = beats[beats.length - 1];
    // a reply, a discovery or an outcome always stands on its own
    const alone = kind === "email_in" || kind === "discovered" || kind === "status" || kind === "email_out" || kind === "approval";
    const same = last && !alone && last.kind === kind && last.place === place && (kind === "talk" || kind === "review" || last.actors[0] === actor);
    if (same) {
      last.steps.push(s);
      if (actor && !last.actors.includes(actor)) last.actors.push(actor);
      if (s.target && !last.targets.includes(s.target)) last.targets.push(s.target);
      last.end = s.ts;
      continue;
    }
    beats.push({ index: beats.length, kind, place, actors: actor ? [actor] : [], targets: s.target ? [s.target] : [], steps: [s], start: s.ts, end: s.ts, title: "" });
  }
  // second pass: small side steps (case edits, re-reading the mail thread) join the beat before them,
  // and runs of the same sort at the same place join up
  const out: Beat[] = [];
  for (const b of beats) {
    const last = out[out.length - 1];
    const minor = (b.kind === "talk" && b.steps.every((x) => x.kind === "update")) || (b.kind === "work" && b.place === "archive" && b.steps.every((x) => !x.refs?.sources?.length));
    const joins = last && (minor || (last.kind === b.kind && last.place === b.place && (b.kind === "work" || b.kind === "talk" || b.kind === "review")));
    if (joins && last.kind !== "email_in" && last.kind !== "discovered" && last.kind !== "status") {
      last.steps.push(...b.steps);
      for (const x of b.actors) if (!last.actors.includes(x)) last.actors.push(x);
      for (const x of b.targets) if (!last.targets.includes(x)) last.targets.push(x);
      last.end = b.end;
      continue;
    }
    out.push({ ...b, index: out.length });
  }
  for (const b of out) b.title = titleOf(b, name);
  return out;
}

/** "4 min later", "2 h later", "next day". */
export function gap(from: string, to: string): string {
  const ms = Date.parse(to) - Date.parse(from);
  if (!Number.isFinite(ms) || ms < 0) return "";
  const m = ms / 60000;
  if (m < 1) return "moments later";
  if (m < 60) return `${Math.round(m)} min later`;
  const h = m / 60;
  if (h < 24) return `${h < 10 ? h.toFixed(1).replace(/\.0$/, "") : Math.round(h)} h later`;
  const d = Math.round(h / 24);
  return d === 1 ? "next day" : `${d} days later`;
}
