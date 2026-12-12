/* The Cases view: one of the two main screens (the other is the map). No 3D here: the list of cases on
   the left, the case you pick in the middle (where it stands, what it is about, and everything that
   happened as one timeline, newest at the bottom), and on the right whatever waits for you on it.
   A case that waits for you says so in the list too. The list comes from the live world state; a case
   comes from GET /api/runtime/cases/{id}/flow. Nothing is invented. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactElement } from "react";
import { api, type CaseFlow, type FlowChip, type FlowNode, type FlowOpenItem, type NeedsYouItem, type NeedsYouSummary } from "../api";
import { isOpen, isShortage, money, nameOf, type CaseState, type WorldState } from "../state";
import { gap } from "./caseStory";
import { Icon } from "./Icon";
import { useLive } from "./Panels";
import { FlowChart } from "./FlowChart";
import { CaseTrust, NEEDS_YOU_EVENTS, TurnCard, itemKind, itemTitle } from "./YourTurn";
import "./cases.css";

/* ---------------- words ---------------- */

const STATUS: Record<string, string> = {
  open: "Being worked",
  waiting_supplier: "Waiting on a supplier",
  waiting_customer: "Waiting on the customer",
  waiting_approval: "Waiting on a decision",
  waiting_decision: "Waiting on a decision",
  waiting_data: "Waiting on data",
  watch: "Watching the delivery",
  resolved: "Resolved",
  dropped: "Dropped",
  closed: "Closed",
  done: "Done",
};
const WAITING_ON: Record<string, string> = {
  supplier: "Waiting on a supplier",
  customer: "Waiting on the customer",
  decision: "Waiting on a decision",
  data: "Waiting on data",
  watch: "Watching the delivery",
};
const words = (s: string | null | undefined) => (s || "").replace(/_/g, " ");
const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const closedStatus = (st: string) => st === "resolved" || st === "dropped" || st === "closed" || st === "done";
const slug = (k: string) => k.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80);

function hm(ts: string | null | undefined): string {
  if (!ts) return "";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}
function day(ts: string | null | undefined): string {
  if (!ts) return "";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
}
const when = (ts: string | null | undefined) => (ts ? `${day(ts)}, ${hm(ts)}` : "");
/** "3 h", "2 days": how long from `from` to `to` (or now). */
function age(from: string | null | undefined, to?: string | null): string {
  if (!from) return "";
  const ms = (to ? Date.parse(to) : Date.now()) - Date.parse(from);
  if (!Number.isFinite(ms) || ms < 0) return "";
  const h = ms / 3_600_000;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
}
/** Days until a moment: negative when it has passed. */
const daysTo = (ts: string | null | undefined) => (ts ? Math.floor(Date.parse(ts) / 864e5) - Math.floor(Date.now() / 864e5) : null);

function statusOf(c: CaseState): string {
  if (closedStatus(c.status)) return STATUS[c.status] ?? sentence(words(c.status));
  return (c.waitingOn && WAITING_ON[c.waitingOn]) || STATUS[c.status] || sentence(words(c.status));
}
function toneOf(c: CaseState): string {
  if (closedStatus(c.status)) return c.status === "dropped" ? "dropped" : "closed";
  if (c.waitingOn === "customer" || c.waitingOn === "decision" || c.status === "waiting_approval" || c.status === "waiting_customer") return "you";
  if (c.waitingOn || c.status.startsWith("waiting")) return "waiting";
  return "working";
}

/** When a case bites, in words: a shortage runs out, anything else falls due. */
function dueWords(d: number, shortage: boolean): string {
  if (shortage) return d < 0 ? "short already" : d === 0 ? "short today" : `short in ${d} d`;
  return d < 0 ? `overdue ${-d} d` : d === 0 ? "due today" : `due in ${d} d`;
}

type YourMove = { draft: number; decision: number; stuck: number };
function moveLine(m: YourMove): string {
  const parts = [];
  if (m.decision) parts.push(m.decision > 1 ? `${m.decision} decisions` : "Decide");
  if (m.draft) parts.push(m.draft > 1 ? `Approve ${m.draft} mails` : "Approve a mail");
  if (m.stuck) parts.push("Give a hint");
  return parts.join(" · ");
}

/* ---------------- the view ---------------- */

type Filter = "you" | "open" | "closed" | "all";

export function CasesView({
  state,
  caseId,
  onSelect,
  needsYou,
  onAgent,
}: {
  state: WorldState;
  caseId: number | null;
  onSelect: (id: number | null) => void;
  needsYou: NeedsYouSummary | null;
  onAgent: (id: string) => void;
}) {
  const moves = useMemo(() => new Map((needsYou?.cases ?? []).map((c) => [c.case_id, c as YourMove])), [needsYou]);
  const all = Object.values(state.cases);
  const counts = {
    you: all.filter((c) => moves.has(c.id)).length,
    open: all.filter(isOpen).length,
    closed: all.filter((c) => !isOpen(c)).length,
    all: all.length,
  };
  const [filter, setFilter] = useState<Filter>(() => (needsYou?.cases.length ? "you" : "open"));
  const [query, setQuery] = useState("");
  // the first time we know what waits for you, start there
  const settled = useRef(false);
  useEffect(() => {
    if (settled.current || !needsYou) return;
    settled.current = true;
    if (needsYou.cases.length && !caseId) setFilter("you");
  }, [needsYou, caseId]);

  const list = useMemo(() => {
    const q = query.trim().toLowerCase();
    const match = (c: CaseState) =>
      !q ||
      String(c.id) === q.replace(/^#/, "") ||
      c.title.toLowerCase().includes(q) ||
      words(c.type).includes(q) ||
      nameOf(state, c.ownerId).toLowerCase().includes(q) ||
      Object.values(c.subject ?? {}).some((v) => String(v).toLowerCase().includes(q));
    const keep = (c: CaseState) => (filter === "you" ? moves.has(c.id) : filter === "open" ? isOpen(c) : filter === "closed" ? !isOpen(c) : true);
    const due = (c: CaseState) => (c.deadlineAt ? Date.parse(c.deadlineAt) : Infinity);
    return all
      .filter((c) => keep(c) && match(c))
      .sort(
        (a, b) =>
          Number(moves.has(b.id)) - Number(moves.has(a.id)) ||
          Number(isOpen(b)) - Number(isOpen(a)) ||
          (isOpen(a) ? due(a) - due(b) : 0) ||
          (b.amount ?? 0) - (a.amount ?? 0) ||
          b.id - a.id,
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.cases, filter, query, moves]);

  // with nothing picked, the top of the list opens: the screen is never empty while there are cases
  useEffect(() => {
    if (caseId == null && list.length) onSelect(list[0].id);
  }, [caseId, list, onSelect]);

  // keyboard: up and down walk the list
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const i = list.findIndex((c) => c.id === caseId);
      const next = list[Math.min(list.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)))];
      if (next) onSelect(next.id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [list, caseId, onSelect]);

  const FILTERS: [Filter, string][] = [
    ["you", "Your move"],
    ["open", "Open"],
    ["closed", "Closed"],
    ["all", "All"],
  ];

  return (
    <div className="cases-view">
      <aside className="cv-list" aria-label="Cases">
        <header className="cv-list-head">
          <h1>Cases</h1>
          <label className="cv-search">
            <Icon name="search" size={15} />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search title, part, supplier, owner, #id" aria-label="Search cases" />
          </label>
          <div className="cv-filters" role="tablist" aria-label="Which cases">
            {FILTERS.map(([k, label]) => (
              <button key={k} role="tab" aria-selected={filter === k} className={`${filter === k ? "on" : ""}${k === "you" ? " you" : ""}`} onClick={() => setFilter(k)}>
                {label}
                <b>{counts[k]}</b>
              </button>
            ))}
          </div>
        </header>
        <ol className="cv-rows">
          {list.length === 0 && (
            <li className="cv-none">{query ? "No case matches the search." : filter === "you" ? "Nothing waits for you. Every case is with the team or the other side." : "No cases here yet."}</li>
          )}
          {list.map((c) => (
            <CaseRowItem key={c.id} c={c} s={state} move={moves.get(c.id)} on={c.id === caseId} onClick={() => onSelect(c.id)} />
          ))}
        </ol>
      </aside>

      {caseId != null ? (
        <CaseDetail key={caseId} caseId={caseId} state={state} onAgent={onAgent} />
      ) : (
        <section className="cv-empty">
          <Icon name="case" size={28} />
          <h2>Pick a case</h2>
          <p>{counts.you ? `${counts.you} case${counts.you === 1 ? "" : "s"} wait${counts.you === 1 ? "s" : ""} for you. They are at the top of the list.` : "Each case shows where it stands, what it is about and everything that happened, in order."}</p>
        </section>
      )}
    </div>
  );
}

function CaseRowItem({ c, s, move, on, onClick }: { c: CaseState; s: WorldState; move?: YourMove; on: boolean; onClick: () => void }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (on) ref.current?.scrollIntoView({ block: "nearest" });
  }, [on]);
  const tone = toneOf(c);
  // a date long past on a case that is not a shortage is the order's own date, not a deadline
  const dd = isOpen(c) ? daysTo(c.deadlineAt) : null;
  const d = dd != null && (isShortage(c.type) || dd >= -30) ? dd : null;
  const subj = c.subject ?? {};
  const what = [subj.part, subj.supplier].filter((v) => v != null && v !== "").map(String).join(" · ");
  return (
    <li ref={ref}>
      <button className={`cv-row${on ? " on" : ""}${move ? " move" : ""}`} onClick={onClick} aria-current={on}>
        <span className="cv-row-top">
          <span className="cv-id">#{c.id}</span>
          <span className="cv-type">{words(c.type)}</span>
          {c.amount != null && <span className="cv-amt">{money(c.amount, c.currency)}</span>}
        </span>
        <span className="cv-title">{c.title}</span>
        <span className="cv-row-foot">
          <span className={`cv-st t-${tone}`}>
            <i aria-hidden="true" />
            {statusOf(c)}
          </span>
          {d != null && <span className={`cv-due${d <= 7 ? " soon" : ""}`}>{dueWords(d, isShortage(c.type))}</span>}
          {what && <span className="cv-what">{what}</span>}
          {!what && c.ownerId && <span className="cv-what">{nameOf(s, c.ownerId)}</span>}
        </span>
        {move && (
          <span className="cv-yours">
            <Icon name={move.decision ? "decide" : move.draft ? "mail" : "alert"} size={13} />
            Your move: {moveLine(move)}
          </span>
        )}
      </button>
    </li>
  );
}

/* ---------------- one case ---------------- */

type Kind = FlowNode["kind"];
const KIND_GROUP: Record<Kind, "mail" | "decision" | "work" | "check" | "milestone"> = {
  mail_out: "mail",
  mail_in: "mail",
  ask: "decision",
  decision: "decision",
  work: "work",
  worker: "work",
  note: "work",
  assigned: "work",
  check: "check",
  review: "check",
  detected: "milestone",
  redetected: "milestone",
  opened: "milestone",
  closed: "milestone",
  indexed: "milestone",
};
const KIND_ICON: Record<Kind, string> = {
  mail_out: "send",
  mail_in: "inbox",
  ask: "decide",
  decision: "check",
  work: "search",
  worker: "search",
  note: "talk",
  assigned: "person",
  check: "stop",
  review: "check",
  detected: "alert",
  redetected: "alert",
  opened: "folder",
  closed: "check",
  indexed: "doc",
};
const KIND_TONE: Record<Kind, string> = {
  mail_out: "mail",
  mail_in: "reply",
  ask: "decide",
  decision: "decide",
  work: "ours",
  worker: "ours",
  note: "plain",
  assigned: "plain",
  check: "bad",
  review: "plain",
  detected: "bad",
  redetected: "bad",
  opened: "plain",
  closed: "good",
  indexed: "plain",
};
type Shown = "all" | "mail" | "decision" | "work" | "check";
const SHOWN: [Shown, string][] = [
  ["all", "Everything"],
  ["mail", "Mail"],
  ["decision", "Decisions"],
  ["work", "Team work"],
  ["check", "Checks"],
];

/** "Subject: X\n\nbody" as the backend writes mail bodies. */
function mailParts(n: FlowNode): { subject: string; text: string } {
  const m = /^Subject: (.*)\n\n?([\s\S]*)$/.exec(n.body || "");
  return m ? { subject: m[1], text: m[2] } : { subject: "", text: n.text };
}

function subjectLines(subject: Record<string, unknown>, places: WorldState["places"]): [string, string][] {
  const named = (v: unknown) => {
    const t = String(v);
    const p = places[`supplier:${slug(t)}`];
    return p?.name ? `${p.name} (${t})` : t;
  };
  return Object.entries(subject)
    .filter(([k, v]) => k !== "customer_id" && k !== "customer" && v != null && v !== "" && !(Array.isArray(v) && !v.length))
    .map(([k, v]) => [words(k.replace(/_ids?$/, "")), Array.isArray(v) ? v.map(named).join(", ") : typeof v === "object" ? JSON.stringify(v) : named(v)]);
}

function CaseDetail({ caseId, state, onAgent }: { caseId: number; state: WorldState; onAgent: (id: string) => void }) {
  const [flow, setFlow] = useState<CaseFlow | null>(null);
  const [failed, setFailed] = useState(false);
  const [shown, setShown] = useState<Shown>("all");
  // how the story is drawn: the chart of who did what to whom (the default), or a list to read down
  const [mode, setMode] = useState<"chart" | "list">(() => (localStorage.getItem("cases.mode") === "list" ? "list" : "chart"));
  useEffect(() => localStorage.setItem("cases.mode", mode), [mode]);
  const [openNode, setOpenNode] = useState<string | null>(null);
  const [showEvidence, setShowEvidence] = useState(false);
  const main = useRef<HTMLDivElement>(null);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.caseFlow(caseId, signal).then(
        (f) => !signal.aborted && (setFlow(f), setFailed(false)),
        () => !signal.aborted && setFailed(true),
      );
    },
    [caseId],
  );
  useLive(load, (t) => t.startsWith("case.") || t.startsWith("email.") || t.startsWith("approval.") || t === "mail.checked" || t.startsWith("worker.") || NEEDS_YOU_EVENTS(t));

  const c = flow?.case;
  const nodes = useMemo(() => (flow?.nodes ?? []).filter((n) => shown === "all" || KIND_GROUP[n.kind] === shown || KIND_GROUP[n.kind] === "milestone"), [flow, shown]);
  const counts = useMemo(() => {
    const m: Record<string, number> = { all: flow?.nodes.length ?? 0 };
    for (const n of flow?.nodes ?? []) m[KIND_GROUP[n.kind]] = (m[KIND_GROUP[n.kind]] ?? 0) + 1;
    return m;
  }, [flow]);

  const jump = (id: string) => {
    setShown("all");
    setOpenNode(id);
    if (mode === "chart") setSide("step");
    requestAnimationFrame(() => {
      const el = main.current?.querySelector(mode === "chart" ? `[data-card="${id}"]` : `[data-node="${id}"]`);
      el?.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
    });
  };
  const picked = mode === "chart" && openNode ? flow?.nodes.find((n) => n.id === openNode) : undefined;
  const customerName = useMemo(() => {
    const id = Object.keys(state.places).find((p) => p.startsWith("customer:"));
    return (id && state.places[id]?.name) || "Customer";
  }, [state.places]);
  const nodeFor = (o: FlowOpenItem): FlowNode | undefined => {
    const ns = flow?.nodes ?? [];
    if (o.approval_id != null) return ns.find((n) => n.kind === "ask" && n.refs.approval_id === o.approval_id);
    if (o.thread_id != null) return [...ns].reverse().find((n) => n.refs.thread_id === o.thread_id);
    if (o.draft_id != null) return ns.find((n) => n.refs.draft_id === o.draft_id);
    return undefined;
  };

  const needs = flow?.needs_you ?? [];
  const closed = c ? closedStatus(c.status) : false;
  const live = c ? state.cases[c.id] : undefined;

  // the column on the right: your move first when there is one, the case's summary, or the act picked in the chart
  const [side, setSide] = useState<"move" | "case" | "step">("case");
  const sideSet = useRef(false);
  useEffect(() => {
    if (!flow || sideSet.current) return;
    sideSet.current = true;
    if ((flow.needs_you ?? []).length) setSide("move");
  }, [flow]);
  useEffect(() => {
    if (side === "move" && flow && !needs.length) setSide("case");
  }, [side, flow, needs.length]);
  const pick = (id: string | null) => {
    setOpenNode(id);
    if (mode === "chart") setSide(id ? "step" : needs.length ? "move" : "case");
  };
  const stateWords = c ? (closed ? sentence(words(c.resolution)) || STATUS[c.status] : (live && statusOf(live)) || STATUS[c.status] || sentence(words(c.status))) : "";
  const tone = live ? toneOf(live) : closed ? "closed" : "working";

  return (
    <div className="cv-case">
      <div className={`cv-main${mode === "chart" ? " fill" : ""}`} ref={main}>
        {!flow && <p className="cv-loading">{failed ? "Could not load this case from the backend." : "Loading the case…"}</p>}
        {flow && c && (
          <>
            <header className="cv-head">
              <p className="cv-kicker">
                <span>Case {c.id}</span>
                <span>{c.type_label || words(c.type)}</span>
                {c.owner && (
                  <button className="cv-owner" onClick={() => onAgent(c.owner!)} title="Show the owner on the map">
                    <Icon name="person" size={13} />
                    {c.owner_name || nameOf(state, c.owner)}
                  </button>
                )}
              </p>
              <h2>{c.title}</h2>
              <p className="cv-strip">
                <span className={`cv-st t-${tone}`}>
                  <i aria-hidden="true" />
                  {stateWords}
                  {!closed && live?.waitingSince && <small> · {age(live.waitingSince)}</small>}
                </span>
                {c.value_amount != null && <b>{money(c.value_amount, c.value_currency || "")}</b>}
                {c.deadline_at && <span>{closed ? "deadline was" : "bites"} {day(c.deadline_at)}</span>}
                {!closed && c.next_action_at && <span>next look {when(c.next_action_at)}</span>}
                {needs.length > 0 && (
                  <button className="cv-strip-move" onClick={() => setSide("move")}>
                    Your move · {needs.length}
                  </button>
                )}
              </p>
            </header>

            <section className={`cv-timeline${mode === "chart" ? " chart" : ""}`} aria-label="What happened">
              <header className="cv-tl-head">
                <h3>What happened</h3>
                <div className="cv-mode" role="tablist" aria-label="Draw it as">
                  <button role="tab" aria-selected={mode === "chart"} className={mode === "chart" ? "on" : ""} onClick={() => setMode("chart")} title="Who did what, to whom, and when">
                    Flow chart
                  </button>
                  <button role="tab" aria-selected={mode === "list"} className={mode === "list" ? "on" : ""} onClick={() => setMode("list")} title="The same, as a list to read down">
                    List
                  </button>
                </div>
                {mode === "list" && (
                  <button className="hud-link cv-latest" onClick={() => main.current?.scrollTo({ top: main.current.scrollHeight, behavior: "smooth" })}>
                    Latest ↓
                  </button>
                )}
                {mode === "list" && (
                  <div className="cv-tl-filters" role="tablist" aria-label="Show">
                    {SHOWN.filter(([k]) => k === "all" || counts[k]).map(([k, label]) => (
                      <button key={k} role="tab" aria-selected={shown === k} className={shown === k ? "on" : ""} onClick={() => setShown(k)}>
                        {label}
                        <small>{counts[k] ?? 0}</small>
                      </button>
                    ))}
                  </div>
                )}
              </header>
              {mode === "chart" ? (
                <FlowChart flow={flow} customerName={customerName} selected={openNode ?? undefined} onPick={(n) => pick(openNode === n.id ? null : n.id)} isOpen={!closed} waitingOn={c.waiting_on} />
              ) : (
                <Timeline nodes={nodes} openNode={openNode} setOpenNode={setOpenNode} closed={closed} waitingOn={c.waiting_on} />
              )}
            </section>
          </>
        )}
      </div>

      {flow && c && (
        <aside className="cv-side" aria-label="About the case">
          <div className="cv-side-tabs" role="tablist">
            {needs.length > 0 && (
              <button role="tab" aria-selected={side === "move"} className={`move${side === "move" ? " on" : ""}`} onClick={() => setSide("move")}>
                <span className="pulse" aria-hidden="true" />
                Your move
                <b>{needs.length}</b>
              </button>
            )}
            <button role="tab" aria-selected={side === "case"} className={side === "case" ? "on" : ""} onClick={() => setSide("case")}>
              The case
            </button>
            {picked && (
              <button role="tab" aria-selected={side === "step"} className={side === "step" ? "on" : ""} onClick={() => setSide("step")}>
                Picked step
              </button>
            )}
          </div>
          <div className="cv-side-body">
            {side === "move" && needs.length > 0 ? (
              <YourMove
                items={needs}
                flowNodes={flow.nodes}
                onShow={jump}
                onDone={() => api.caseFlow(caseId).then(setFlow, () => {})} // show the outcome at once, not on the next event
              />
            ) : side === "step" && picked ? (
              <Picked n={picked} onClose={() => pick(null)} />
            ) : (
              <section className="cv-sum" aria-label="Where the case stands">
                <p className="cv-sum-label">{closed ? "Outcome" : "Where it stands"}</p>
                <p className={`cv-sum-state${closed ? " closed" : ""}`}>
                  {stateWords}
                  {!closed && live?.waitingSince && <small> for {age(live.waitingSince)}</small>}
                  {closed && c.closed_at && <small> · {age(c.created_at, c.closed_at)} after it opened</small>}
                </p>
                {(closed ? c.summary : c.wait_reason || c.summary) && <p className="cv-sum-text">{closed ? c.summary : c.wait_reason || c.summary}</p>}
                {!closed && c.next_action && (
                  <p className="cv-now-next">
                    <b>Next{c.next_action_at ? `, ${when(c.next_action_at)}` : ""}</b> {c.next_action}
                  </p>
                )}
                {!closed && flow.open_items.length > 0 && (
                  <>
                    <h4 className="cv-sum-h">Still open</h4>
                    <ul className="cv-open">
                      {flow.open_items.map((o, i) => {
                        const n = nodeFor(o);
                        return (
                          <li key={i}>
                            <button onClick={() => n && jump(n.id)} disabled={!n} title={o.text}>
                              <i className={`oi-${o.kind}`} aria-hidden="true" />
                              {o.title}
                              {o.since && <small> · {age(o.since)}</small>}
                              {o.due && <small className="due"> · due {when(o.due)}</small>}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  </>
                )}

                <h4 className="cv-sum-h">Facts</h4>
                <dl className="cv-sum-facts">
                  {c.value_amount != null && (
                    <div>
                      <dt>At stake</dt>
                      <dd className="big">{money(c.value_amount, c.value_currency || "")}</dd>
                    </div>
                  )}
                  {c.deadline_at && (
                    <div>
                      <dt>{closed ? "Deadline was" : "Bites"}</dt>
                      <dd>{day(c.deadline_at)}</dd>
                    </div>
                  )}
                  <div>
                    <dt>Opened</dt>
                    <dd>
                      {when(c.created_at)} <small>· {age(c.created_at)} ago</small>
                    </dd>
                  </div>
                  <div>
                    <dt>Found by</dt>
                    <dd>{c.found_by.name}</dd>
                  </div>
                  {subjectLines(c.subject, state.places).map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v}</dd>
                    </div>
                  ))}
                </dl>
                {flow.objectives.length > 0 && (
                  <p className="cv-objs">
                    Part of{" "}
                    {flow.objectives.map((o, i) => (
                      <span key={o.id}>
                        {i > 0 && ", "}
                        <b>{o.title}</b> <small>({words(o.status)})</small>
                      </span>
                    ))}
                  </p>
                )}
                <div className="cv-sum-actions">
                  {c.evidence.length > 0 && (
                    <button className="btn" onClick={() => setShowEvidence((v) => !v)} aria-expanded={showEvidence}>
                      <Icon name="doc" />
                      {showEvidence ? "Hide the evidence" : `${c.evidence.length} evidence quote${c.evidence.length === 1 ? "" : "s"}`}
                    </button>
                  )}
                  {!closed && <CaseTrust caseId={c.id} customerId={c.customer_id} />}
                </div>
                {showEvidence && (
                  <ul className="cv-evidence">
                    {c.evidence.map((e, i) => (
                      <li key={i}>
                        <blockquote>{e.quote}</blockquote>
                        <small>{e.source}</small>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}

/* ---------------- the timeline ---------------- */

function Timeline({ nodes, openNode, setOpenNode, closed, waitingOn }: { nodes: FlowNode[]; openNode: string | null; setOpenNode: (id: string | null) => void; closed: boolean; waitingOn: string }) {
  if (!nodes.length) return <p className="cv-loading">Nothing of this kind on the case yet.</p>;
  const out: ReactElement[] = [];
  let prev: FlowNode | undefined;
  for (const n of nodes) {
    if (!prev || day(prev.ts) !== day(n.ts)) out.push(<li key={`d${n.id}`} className="cv-day">{day(n.ts) || "Undated"}</li>);
    else if (prev.ts && n.ts && Date.parse(n.ts) - Date.parse(prev.ts) > 45 * 60_000) out.push(<li key={`g${n.id}`} className="cv-gap">{gap(prev.ts, n.ts)}</li>);
    out.push(<Entry key={n.id} n={n} open={openNode === n.id} onToggle={() => setOpenNode(openNode === n.id ? null : n.id)} />);
    prev = n;
  }
  if (!closed)
    out.push(
      <li key="now" className="cv-tl-now">
        <span className="cv-dot t-now" aria-hidden="true" />
        <span>Still open{waitingOn ? `, waiting on ${words(waitingOn)}` : ""}</span>
      </li>,
    );
  return <ol className="cv-tl">{out}</ol>;
}

function Chips({ chips, only }: { chips: FlowChip[]; only?: (c: FlowChip) => boolean }) {
  const list = only ? chips.filter(only) : chips;
  if (!list.length) return null;
  return (
    <span className="cv-chips">
      {list.map((x, i) => (
        <span key={i} className={`cv-chip t-${x.tone}`} title={x.why || undefined}>
          {x.label}
        </span>
      ))}
    </span>
  );
}

/** One act on the timeline: who did what, in one or two lines; the rest opens below. */
function Entry({ n, open, onToggle }: { n: FlowNode; open: boolean; onToggle: () => void }) {
  const tone = KIND_TONE[n.kind];
  const m = n.kind === "mail_out" || n.kind === "mail_in" ? mailParts(n) : null;
  let head: ReactElement;
  let line: string = n.text;
  switch (n.kind) {
    case "mail_out":
      head = (
        <>
          <b>{n.actor_name}</b> wrote to <b>{n.to_name}</b>
        </>
      );
      line = m?.subject || m?.text || "";
      break;
    case "mail_in":
      head = (
        <>
          <b>{n.actor_name}</b> replied
        </>
      );
      line = m?.subject || m?.text || "";
      break;
    case "ask":
      head = (
        <>
          <b>{n.actor_name}</b> asked <b>{n.to_name}</b> to decide
        </>
      );
      break;
    case "decision": {
      const letter = /^Chose (\S+)/.exec(n.title)?.[1];
      head = (
        <>
          <b>{n.actor_name}</b> {letter ? `chose option ${letter}` : n.title.toLowerCase()}
        </>
      );
      break;
    }
    case "check":
      head = (
        <>
          <b>{n.actor_name}</b> stopped a mail
        </>
      );
      break;
    case "review":
      head = (
        <>
          Draft review: <b>{n.chips[0]?.label ?? "reviewed"}</b>
        </>
      );
      line = [n.title, n.text].filter(Boolean).join(" · ");
      break;
    case "work":
      head = (
        <>
          <b>{n.actor_name}</b> worked on it{n.items.length > 1 ? ` · ${n.items.length} turns` : ""}
        </>
      );
      line = n.text || n.title;
      break;
    case "worker":
      head = (
        <>
          Helper check for <b>{n.to_name}</b>
        </>
      );
      break;
    case "detected":
    case "redetected":
      head = (
        <>
          {n.kind === "detected" ? "Problem found" : "Finding changed"} by <b>{n.actor_name}</b>
        </>
      );
      line = [n.title.replace(/^Found: /, ""), n.text].filter(Boolean).join(" · ");
      break;
    case "opened":
      head = <>Case opened</>;
      line = [n.text, n.title].filter(Boolean).join(" · ");
      break;
    case "closed":
      head = (
        <>
          Closed: <b>{n.title.replace(/^Closed: /, "")}</b>
        </>
      );
      break;
    case "indexed":
      head = (
        <>
          <b>{n.actor_name}</b> read {n.items.length} file{n.items.length === 1 ? "" : "s"}
        </>
      );
      line = n.items
        .slice(0, 3)
        .map((x) => x.title)
        .join(", ");
      break;
    case "assigned":
      head = (
        <>
          Handed {n.text.replace(/^Before: /, "") ? `from ${n.text.replace(/^Before: /, "")} ` : ""}to <b>{n.to_name}</b>
        </>
      );
      line = "";
      break;
    case "note":
    default:
      head = (
        <>
          <b>{n.actor_name}</b> to <b>{n.to_name || "a colleague"}</b>
        </>
      );
  }
  return (
    <li className={`cv-entry k-${n.kind}${open ? " open" : ""}`} data-node={n.id}>
      <time>{hm(n.ts)}</time>
      <span className={`cv-dot t-${tone}`} aria-hidden="true">
        <Icon name={KIND_ICON[n.kind]} size={13} />
      </span>
      <div className="cv-entry-body">
        <button className="cv-entry-btn" onClick={onToggle} aria-expanded={open}>
          <span className="cv-entry-head">{head}</span>
          {line && <span className={`cv-entry-line${open ? "" : " clamp"}`}>{line}</span>}
          {n.kind === "ask" && n.items.length > 0 && !open && (
            <span className="cv-opts">
              {n.items.map((o, i) => (
                <span key={i} className={o.recommended ? "rec" : ""} title={o.title}>
                  {o.title.split(".")[0]}
                </span>
              ))}
            </span>
          )}
          <Chips chips={n.chips} only={n.kind === "review" ? (x) => x !== n.chips[0] : n.kind === "decision" ? (x) => x.label !== "decided" : undefined} />
        </button>
        {open && <Detail n={n} mail={m} />}
      </div>
    </li>
  );
}

/** The act picked in the chart, in full, under it. */
function Picked({ n, onClose }: { n: FlowNode; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }), [n.id]);
  const m = n.kind === "mail_out" || n.kind === "mail_in" ? mailParts(n) : null;
  return (
    <div className="cv-picked" ref={ref}>
      <header className="cv-picked-head">
        <div>
          <p>{words(n.kind)}</p>
          <h4>{m?.subject || n.title}</h4>
        </div>
        <button className="iconbtn" onClick={onClose} aria-label="Close">
          <Icon name="close" size={16} />
        </button>
      </header>
      <Detail n={n} mail={m} />
    </div>
  );
}

function Detail({ n, mail }: { n: FlowNode; mail: { subject: string; text: string } | null }) {
  return (
    <div className="cv-detail">
      <p className="cv-detail-meta">
        {n.actor_name}
        {n.to_name && ` → ${n.to_name}`} · {when(n.ts)}
        {n.end_ts && ` to ${hm(n.end_ts)}`}
      </p>
      {n.chips.some((x) => x.why) && (
        <ul className="cv-why">
          {n.chips
            .filter((x) => x.why)
            .map((x, i) => (
              <li key={i}>
                <b>{x.label}</b> {x.why}
              </li>
            ))}
        </ul>
      )}
      {n.kind === "ask" && n.items.length > 0 && (
        <ol className="cv-options">
          {n.items.map((o, i) => (
            <li key={i} className={o.recommended ? "rec" : ""}>
              <b>{o.title}</b>
              {o.recommended && <span className="cv-chip t-info">recommended</span>}
              {o.text && <p>{o.text}</p>}
            </li>
          ))}
        </ol>
      )}
      {mail ? <p className="cv-letter">{mail.text}</p> : n.body ? <p className="cv-letter">{n.body}</p> : null}
      {n.kind === "work" &&
        n.items.map((t, i) => (
          <article key={i} className="cv-turn">
            <p className="cv-detail-meta">
              {when(t.ts)} · {t.title}
              {t.status && ` · status → ${words(t.status)}`}
              {t.url && (
                <a href={t.url} target="_blank" rel="noreferrer">
                  <Icon name="link" size={12} /> trace
                </a>
              )}
            </p>
            {t.text && (
              <>
                <h4>What it did and why</h4>
                <p>{t.text}</p>
              </>
            )}
            {t.concluded && (
              <>
                <h4>What it wrote on the case</h4>
                <p>{t.concluded}</p>
              </>
            )}
            {t.sources && t.sources.length > 0 && (
              <details>
                <summary>{t.sources.length} sources read</summary>
                <ul className="cv-src">
                  {t.sources.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </details>
            )}
          </article>
        ))}
      {n.kind !== "work" && n.kind !== "ask" && n.items.length > 0 && (
        <dl className="cv-dl">
          {n.items.map((x, i) => (
            <div key={i}>
              <dt>{x.title}</dt>
              <dd>
                {x.text}
                {x.sub && <small> {x.sub}</small>}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {n.refs.trace_url && n.kind !== "work" && (
        <a className="btn" href={n.refs.trace_url} target="_blank" rel="noreferrer">
          <Icon name="link" /> Langfuse trace
        </a>
      )}
    </div>
  );
}

/* ---------------- your move, on the right ---------------- */

function YourMove({ items, flowNodes, onShow, onDone }: { items: NeedsYouItem[]; flowNodes: FlowNode[]; onShow: (nodeId: string) => void; onDone: () => void }) {
  const [key, setKey] = useState(items[0].key);
  const [done, setDone] = useState("");
  const item = items.find((i) => i.key === key) ?? items[0];
  const nodeOf = (i: NeedsYouItem) =>
    i.kind === "draft" ? flowNodes.find((x) => x.refs.draft_id === i.id) : i.kind === "decision" ? flowNodes.find((x) => x.kind === "ask" && x.refs.approval_id === i.id) : undefined;
  const node = nodeOf(item);
  return (
    <div className="cv-move">
      {items.length > 1 && (
        <div className="cv-move-tabs" role="tablist">
          {items.map((i) => (
            <button key={i.key} role="tab" aria-selected={i.key === item.key} className={i.key === item.key ? "on" : ""} onClick={() => (setKey(i.key), setDone(""))} title={itemTitle(i)}>
              <b>{itemKind(i)}</b>
              <span>{itemTitle(i)}</span>
            </button>
          ))}
        </div>
      )}
      {done && <p className="cv-move-done">{done}</p>}
      <div className="cv-move-card">
        {node && (
          <button className="hud-link cv-move-where" onClick={() => onShow(node.id)}>
            Show it in the flow chart
          </button>
        )}
        <TurnCard
          key={item.key}
          item={item}
          onDone={(msg) => {
            setDone(msg);
            const next = items.find((i) => i.key !== item.key);
            if (next) setKey(next.key);
            onDone();
          }}
        />
      </div>
    </div>
  );
}
