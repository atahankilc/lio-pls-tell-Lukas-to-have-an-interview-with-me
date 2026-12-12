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

/** Tick marks for a span: every 1, 3 or 6 hours within a day or two, then days, then weeks. */
function ticks(a: number, b: number): { t: number; text: string }[] {
  const H = 3_600_000, D = 24 * H, len = b - a;
  const step = len <= 8 * H ? H : len <= 30 * H ? 3 * H : len <= 3 * D ? 6 * H : len <= 16 * D ? D : 7 * D;
  const d = new Date(a);
  if (step < D) {
    d.setMinutes(0, 0, 0);
    const k = step / H;
    d.setHours(Math.ceil((d.getHours() + (d.getTime() < a ? 1 : 0)) / k) * k);
  } else d.setHours(24, 0, 0, 0);
  const out: { t: number; text: string }[] = [];
  for (; d.getTime() < b && out.length < 40; d.setTime(d.getTime() + step)) {
    const midnight = d.getHours() === 0;
    out.push({
      t: d.getTime(),
      text: step < D && !midnight ? `${String(d.getHours()).padStart(2, "0")}:00` : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }),
    });
  }
  return out;
}

/** Each waiting case as a bar on the clock: from when it started waiting to now (solid), then on to the owner's
 *  next look (light). A next look already past is marked late. Longest waiting first. */
export function WaitingStrip({ state, people, threads, now, onOpen }: { state: WorldState; people: PersonRow[]; threads: MailThread[]; now: number; onOpen: (t: WorldTarget) => void }) {
  const list = waits(state, people, threads).sort((a, b) => (a.since ?? now) - (b.since ?? now));
  if (!list.length) return <div className="wait-empty">No open case is waiting on anyone right now.</div>;
  // the window is about the past: from the oldest wait to now, and a little of what comes next. A next look
  // further out than that points off the right edge with its date, so one far date does not squash the rest.
  const lo = Math.min(now, ...list.map((w) => w.since ?? now));
  const past = Math.max(2 * 3_600_000, now - lo);
  const a = lo - past * 0.03, b = now + Math.max(3 * 3_600_000, past * 0.3);
  const pct = (t: number) => `${(((t - a) / (b - a)) * 100).toFixed(3)}%`;
  return (
    <div className="gantt">
      <div className="gantt-head">
        <div className="gantt-label">
          {list.length} case{list.length === 1 ? "" : "s"} waiting · longest first
        </div>
        <div className="gantt-axis">
          {ticks(a, b).map((x) => (
            <span key={x.t} style={{ left: pct(x.t) }}>
              {x.text}
            </span>
          ))}
          <span className="gantt-now-tag" style={{ left: pct(now) }}>
            Now
          </span>
        </div>
      </div>
      <ol className="gantt-rows">
        {list.map((w) => {
          const late = w.until != null && w.until < now - 2 * 60_000; // a look a minute late is not news
          const since = w.since ?? now;
          const tip = [
            `#${w.c.id} ${w.c.title}`,
            `Waiting on ${w.who}${w.away ? ` (${w.away})` : ""}`,
            w.since != null ? `Since ${day(w.since)}: ${span(now - w.since)}` : "Since: not known",
            w.until != null ? (late ? `Next look was due ${day(w.until)}, ${span(now - w.until)} ago` : `Next look ${day(w.until)}, in ${span(w.until - now)}`) : "No next look set",
            w.why ? `Why: ${w.why}` : "",
          ]
            .filter(Boolean)
            .join("\n");
          return (
            <li key={w.c.id} className={`gantt-row on-${w.on}${late ? " late" : ""}`}>
              <button className="gantt-label" onClick={() => onOpen({ kind: "story", caseId: w.c.id })} title={tip}>
                <span className="g-title">
                  <b>#{w.c.id}</b> {w.c.title}
                </span>
                <span className="g-who">
                  {w.who}
                  {w.away && <em>{w.away}</em>}
                </span>
              </button>
              <div className="gantt-lane" title={tip}>
                <i className="g-wait" style={{ left: pct(since), width: `calc(${pct(now)} - ${pct(since)})` }}>
                  <span>{w.since != null ? span(now - since) : "?"}</span>
                </i>
                {w.until != null && !late && <i className="g-next" style={{ left: pct(now), width: `calc(${pct(Math.min(w.until, b))} - ${pct(now)})` }} />}
                {w.until != null && w.until <= b && (
                  <i className={`g-look${late ? " late" : ""}`} style={{ left: pct(w.until) }}>
                    <span>{late ? `due ${span(now - w.until)} ago` : `next look ${day(w.until)}`}</span>
                  </i>
                )}
                {w.until != null && w.until > b && <span className="g-far">next look {day(w.until)} →</span>}
                {w.why && <span className="g-why">{w.why}</span>}
              </div>
            </li>
          );
        })}
      </ol>
      <i className="gantt-now" style={{ left: `calc(var(--g-label) + (100% - var(--g-label)) * ${(now - a) / (b - a)})` }} aria-hidden="true" />
    </div>
  );
}
