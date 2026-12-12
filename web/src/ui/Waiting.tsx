/* What the open cases wait for: on whom, since when, until when the owner looks again, and why.
   Everything comes from the cases' own updates (waiting_on, next_action, next_action_at), the decisions
   asked and the people we know to be away. Nothing is guessed. */
import type { MailThread, PersonRow } from "../api";
import type { WorldTarget } from "../scene/World";
import { isOpen, type CaseState, type WorldState } from "../state";

const WHO: Record<string, string> = {
  supplier: "the supplier",
  customer: "the customer",
  decision: "a decision",
  data: "new data",
  watch: "the goods to arrive",
  approval: "a decision",
};

export interface Wait {
  c: CaseState;
  on: string; // supplier | customer | decision | data | watch | ...
  who: string; // in words: a person, a supplier, "new data"
  since: number | null;
  until: number | null;
  why: string;
  away: string | null; // the person we wait on is away, and until when
}

const nameOfPlace = (s: WorldState, id: string) => s.places[id]?.name ?? null;

/** The supplier a case is about, by name: the first subject field about a supplier that names a place we know. */
function supplierName(s: WorldState, c: CaseState): string | null {
  for (const [k, v] of Object.entries(c.subject ?? {})) {
    if (!/supplier/i.test(k)) continue;
    for (const x of Array.isArray(v) ? v : [v]) {
      const n = nameOfPlace(s, `supplier:${x}`) ?? nameOfPlace(s, `supplier:${String(x).toLowerCase()}`);
      if (n) return n;
    }
  }
  return null;
}

const awayText = (p: PersonRow) => `${p.name} away${p.away?.until ? ` until ${day(Date.parse(p.away.until))}` : ""}`;

export function waits(s: WorldState, people: PersonRow[], threads: MailThread[] = []): Wait[] {
  const byName = new Map(people.map((p) => [p.name.trim().toLowerCase(), p]));
  const out: Wait[] = [];
  for (const c of Object.values(s.cases)) {
    if (!isOpen(c)) continue;
    const on = c.waitingOn || (c.status.startsWith("waiting_") ? c.status.slice("waiting_".length) : "");
    if (!on) continue;
    let who = WHO[on] ?? on.replace(/_/g, " ");
    let away: string | null = null;
    if (on === "decision" || on === "approval") {
      const asked = Object.values(s.approvals).filter((a) => a.caseId === c.id).sort((a, b) => b.id - a.id)[0];
      if (asked?.approver) {
        who = `${asked.approver} to decide`;
        const p = byName.get(asked.approver.trim().toLowerCase());
        if (p?.away) away = awayText(p);
      }
    } else if (on === "supplier" || on === "watch") {
      const n = supplierName(s, c);
      if (n) who = on === "watch" ? `goods from ${n}` : n;
      // someone at that supplier is away: it may be why they are slow
      const there = people.filter((p) => p.kind === "supplier" && p.away && s.places[p.place]?.name === n);
      if (there.length) away = there.map(awayText).join(", ");
    } else if (on === "customer" && c.customerId) {
      who = nameOfPlace(s, `customer:${c.customerId}`) ?? who;
      // the people this case writes to at the customer, and anyone its next step names
      const named = new Set<PersonRow>();
      for (const t of threads)
        if (t.case_id === c.id && t.counterpart_name) {
          const p = byName.get(t.counterpart_name.trim().toLowerCase());
          if (p) named.add(p);
        }
      const words = (c.nextAction ?? "").toLowerCase();
      for (const p of people) if (p.kind === "customer" && p.name && words.includes(p.name.trim().toLowerCase())) named.add(p);
      const gone = [...named].filter((p) => p.away);
      if (named.size === 1) who = `${[...named][0].name} at ${who}`;
      if (gone.length) away = gone.map(awayText).join(", ");
    }
    out.push({
      c,
      on,
      who,
      since: c.waitingSince ? Date.parse(c.waitingSince) : null,
      until: c.nextActionAt ? Date.parse(c.nextActionAt) : null,
      why: c.nextAction ?? "",
      away,
    });
  }
  // soonest first; those with no date at the end
  return out.sort((a, b) => (a.until ?? Infinity) - (b.until ?? Infinity));
}

function day(t: number) {
  const d = new Date(t);
  const today = new Date();
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === today.toDateString()) return time;
  return `${d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" })} ${time}`;
}

function span(ms: number) {
  const m = Math.round(Math.abs(ms) / 60000);
  if (m < 60) return `${m} min`;
  const h = Math.round(m / 60);
  if (h < 48) return `${h} h`;
  return `${Math.round(h / 24)} days`;
}

export function WaitingStrip({ state, people, threads, now, onOpen }: { state: WorldState; people: PersonRow[]; threads: MailThread[]; now: number; onOpen: (t: WorldTarget) => void }) {
  const list = waits(state, people, threads);
  if (!list.length) return <div className="wait-empty">No open case is waiting on anyone right now.</div>;
  return (
    <ol
      className="waits"
      onWheel={(e) => {
        const el = e.currentTarget;
        el.scrollLeft += Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
      }}
    >
      {list.map((w) => {
        const late = w.until != null && w.until < now - 2 * 60_000; // a look a minute late is not news
        const k = w.since != null && w.until != null && w.until > w.since ? Math.max(0, Math.min(1, (now - w.since) / (w.until - w.since))) : null;
        return (
          <li key={w.c.id} className={`wait on-${w.on}${late ? " late" : ""}`}>
            <button className="wait-title" onClick={() => onOpen({ kind: "story", caseId: w.c.id })} title={w.c.title}>
              <b>#{w.c.id}</b> {w.c.title}
            </button>
            <div className="wait-who">
              Waiting on <strong>{w.who}</strong>
              {w.away && (
                <span className="wait-away" title={w.away}>
                  {w.away}
                </span>
              )}
            </div>
            {w.why && (
              <p className="wait-why" title={w.why}>
                {w.why}
              </p>
            )}
            <div className="wait-time">
              <span>{w.since != null ? `since ${day(w.since)}` : "since ?"}</span>
              <i className="wait-bar" aria-hidden="true">
                {k != null && <i style={{ width: `${(late ? 1 : k) * 100}%` }} />}
              </i>
              <span>{w.until != null ? (late ? `next look was due ${span(now - w.until)} ago` : `next look ${day(w.until)} · in ${span(w.until - now)}`) : "no date set"}</span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
