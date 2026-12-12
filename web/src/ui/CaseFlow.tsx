/* One case as a sequence chart, from the first file read to the outcome (or what it still waits for).
   Time runs left to right; every actor has a row (names stay pinned on the left). Each act is a card
   in its actor's row, drawn as what it is: a mail looks like a mail, a decision like a decision, a
   stopped mail like a stamp. A line runs from the card to whoever it reached. Everything comes from
   GET /api/runtime/cases/{id}/flow; nothing is invented. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type CaseFlow, type FlowChip, type FlowLane, type FlowNode, type FlowOpenItem } from "../api";
import { money, type WorldState } from "../state";
import { gap } from "./caseStory";
import { Icon } from "./Icon";
import { useLive, type Open } from "./Panels";
import { CaseTrust, NEEDS_YOU_EVENTS, TurnCard, itemKind, itemTitle } from "./YourTurn";

const LANES: FlowLane[] = ["data", "team", "checks", "customer", "supplier"];
const LANE_LABEL: Record<FlowLane, string> = {
  data: "Data & detection",
  team: "Our team",
  checks: "Checks",
  customer: "Customer",
  supplier: "Suppliers",
};
const STATUS_LABEL: Record<string, string> = {
  open: "Open",
  waiting_supplier: "Waiting on a supplier",
  waiting_customer: "Waiting on the customer",
  waiting_approval: "Waiting on a decision",
  waiting_decision: "Waiting on a decision",
  waiting_data: "Waiting on data",
  watch: "To watch",
  resolved: "Resolved",
  dropped: "Dropped",
};
/** What the addressed person's row shows where a line arrives. */
const RECEIVED: Record<string, { icon: string; text: string }> = {
  mail_out: { icon: "inbox", text: "got the mail" },
  mail_in: { icon: "inbox", text: "got the reply" },
  ask: { icon: "decide", text: "asked to decide" },
  decision: { icon: "check", text: "got the decision" },
  check: { icon: "stop", text: "mail sent back" },
  review: { icon: "check", text: "draft reviewed" },
  note: { icon: "talk", text: "got a message" },
  assigned: { icon: "folder", text: "now owns the case" },
  worker: { icon: "search", text: "got the answer" },
  detected: { icon: "alert", text: "got the finding" },
};
const COL_W = 300;
const GAP_W = 64;
const NAME_W = 210;

const words = (s: string) => (s || "").replace(/_/g, " ");
const sentence = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const isClosed = (st: string) => st === "resolved" || st === "dropped";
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
function span(from: string, to: string | null): string {
  const ms = Date.parse(to || "") - Date.parse(from);
  if (!Number.isFinite(ms) || ms < 0) return "";
  const h = ms / 3_600_000;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
}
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

const scaleFor = () => Math.min(1.6, Math.max(1, window.innerWidth / 1950));

type Drawer = { type: "node"; id: string } | { type: "evidence" } | { type: "turn"; key: string } | null;
type Column = { kind: "node"; node: FlowNode; newDay: boolean } | { kind: "gap"; label: string };

export function CaseFlowView({ caseId, state, onClose }: { caseId: number; state: WorldState; onOpen: Open; onClose: () => void }) {
  const [flow, setFlow] = useState<CaseFlow | null>(null);
  const [failed, setFailed] = useState(false);
  const [drawer, setDrawer] = useState<Drawer>(null);
  const [focus, setFocus] = useState<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  // Big or zoomed-out screens get a bigger sheet: text stays readable at any width.
  const [zoom, setZoom] = useState(scaleFor);
  useEffect(() => {
    const on = () => setZoom(scaleFor());
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);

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

  // What waits for the person opens next to the flow the first time the case is shown (D-054).
  const [done, setDone] = useState("");
  const opened = useRef(false);
  useEffect(() => {
    if (!flow || opened.current) return;
    opened.current = true;
    if ((flow.needs_you ?? []).length) setDrawer({ type: "turn", key: flow.needs_you![0].key });
  }, [flow]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && drawer) {
        e.stopImmediatePropagation();
        setDrawer(null);
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [drawer]);

  const customerName = useMemo(() => {
    const id = Object.keys(state.places).find((p) => p.startsWith("customer:"));
    return (id && state.places[id]?.name) || "Customer";
  }, [state.places]);

  const columns: Column[] = useMemo(() => {
    const out: Column[] = [];
    let prev: FlowNode | undefined;
    for (const n of flow?.nodes ?? []) {
      const newDay = !prev || day(prev.ts) !== day(n.ts);
      const g = prev?.ts && n.ts ? Date.parse(n.ts) - Date.parse(prev.ts) : 0;
      if (prev && !newDay && g > 45 * 60_000) out.push({ kind: "gap", label: gap(prev.ts!, n.ts!) });
      out.push({ kind: "node", node: n, newDay });
      prev = n;
    }
    return out;
  }, [flow]);

  const selected = drawer?.type === "node" ? flow?.nodes.find((n) => n.id === drawer.id) : undefined;
  const turn = drawer?.type === "turn" ? flow?.needs_you?.find((i) => i.key === drawer.key) : undefined;
  const openTurn = (key: string) => {
    setDone("");
    setDrawer({ type: "turn", key });
    const i = flow?.needs_you?.find((x) => x.key === key);
    const n = i && (i.kind === "draft" ? flow?.nodes.find((x) => x.refs.draft_id === i.id) : i.kind === "decision" ? flow?.nodes.find((x) => x.kind === "ask" && x.refs.approval_id === i.id) : undefined);
    if (n) document.querySelector(`[data-card="${n.id}"]`)?.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
  };
  const pick = (n: FlowNode) => setDrawer(selected?.id === n.id ? null : { type: "node", id: n.id });
  const showNode = (id: string) => {
    setDrawer({ type: "node", id });
    document.querySelector(`[data-card="${id}"]`)?.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
  };
  const nodeFor = (o: FlowOpenItem): FlowNode | undefined => {
    const ns = flow?.nodes ?? [];
    if (o.approval_id != null) return ns.find((n) => n.kind === "ask" && n.refs.approval_id === o.approval_id);
    if (o.thread_id != null) return [...ns].reverse().find((n) => n.refs.thread_id === o.thread_id);
    if (o.draft_id != null) return ns.find((n) => n.refs.draft_id === o.draft_id);
    return undefined;
  };
  const c = flow?.case;

  return (
    <div className={`caseflow${drawer ? " with-drawer" : ""}`} style={{ zoom, left: `calc(var(--dock-w, 84px) / ${zoom})`, width: `calc(var(--story-w, 70vw) / ${zoom})` }} role="dialog" aria-label={c ? `Case ${c.id}: ${c.title}` : "Case"}>
      <div className="cf-sheet">
        <header className="cf-top">
          <button className="btn" onClick={onClose}>
            <Icon name="back" />
            Back
          </button>
          <div className="cf-head">
            {c && (
              <p className="cf-kicker">
                Case {c.id} · {c.type_label}
              </p>
            )}
            <h1>{c?.title ?? "Loading the case"}</h1>
          </div>
          {c && <span className={`cf-stamp st-${isClosed(c.status) ? c.status : "open"}`}>{STATUS_LABEL[c.status] ?? words(c.status)}</span>}
        </header>

        {!flow && <p className="cf-empty">{failed ? "Could not load this case from the backend." : "Loading the case."}</p>}

        {flow && c && (
          <>
            <section className={`cf-brief${isClosed(c.status) ? " closed" : ""}`} aria-label="Where the case stands">
              <div className="cf-brief-main">
                <p className="cf-big">
                  <span>{isClosed(c.status) ? "Outcome" : "Now"}</span>
                  {isClosed(c.status) ? sentence(words(c.resolution)) || STATUS_LABEL[c.status] : STATUS_LABEL[c.status] ?? words(c.status)}
                  {isClosed(c.status) && c.closed_at && <small> · closed {when(c.closed_at)}, {span(c.created_at, c.closed_at)} after it was opened</small>}
                </p>
                {(isClosed(c.status) ? c.summary : c.wait_reason) && <p className="cf-sum" title={isClosed(c.status) ? c.summary : c.wait_reason}>{isClosed(c.status) ? c.summary : c.wait_reason}</p>}
                {!isClosed(c.status) && c.next_action && (
                  <p className="cf-next" title={c.next_action}>
                    <b>Next{c.next_action_at ? `, ${when(c.next_action_at)}` : ""}:</b> {c.next_action}
                  </p>
                )}
              </div>
              <div className="cf-brief-side">
                {c.value_amount != null && <p className="cf-amt">{money(c.value_amount, c.value_currency || "")}</p>}
                <p className="cf-subject">
                  {subjectLines(c.subject, state.places).map(([k, v]) => (
                    <span key={k}>
                      <b>{k}</b> {v}
                    </span>
                  ))}
                </p>
                <p className="cf-meta">
                  Found by {c.found_by.name}, {when(c.created_at)}
                  {c.evidence.length > 0 && (
                    <>
                      {" · "}
                      <button className="linkish" onClick={() => setDrawer({ type: "evidence" })}>
                        {c.evidence.length} evidence quotes
                      </button>
                    </>
                  )}
                </p>
              </div>
            </section>

            {((flow.needs_you ?? []).length > 0 || done) && (
              <section className="cf-yourturn" aria-label="Waiting for you">
                <p className="cf-yt-h">
                  <span className="pulse" aria-hidden="true" />
                  {(flow.needs_you ?? []).length ? "Your turn" : "Done"}
                </p>
                {(flow.needs_you ?? []).map((i) => (
                  <button key={i.key} className={turn?.key === i.key ? "on" : ""} onClick={() => openTurn(i.key)}>
                    <b>{itemKind(i)}</b>
                    <span>{itemTitle(i)}</span>
                  </button>
                ))}
                {done && <span className="cf-yt-done">{done}</span>}
              </section>
            )}

            <div className="cf-tools">
              {!isClosed(c.status) && flow.open_items.length > 0 ? (
                <ul className="cf-open" aria-label="Still open">
                  <li className="cf-open-h">Still open</li>
                  {flow.open_items.map((o, i) => {
                    const n = nodeFor(o);
                    return (
                      <li key={i} className={`oi-${o.kind}`}>
                        <button onClick={() => n && showNode(n.id)} disabled={!n} title={`${o.text}${o.since ? `\nsince ${when(o.since)}` : ""}${o.due ? `\ndue ${when(o.due)}` : ""}`}>
                          {o.title}
                          {o.due && <small> · due {hm(o.due)}</small>}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <span className="cf-hint">Time runs left to right. Click a name to follow one person, a card for the full text.</span>
              )}
              {!isClosed(c.status) && <CaseTrust caseId={c.id} customerId={c.customer_id} />}
              <button className="btn" onClick={() => scroller.current?.scrollTo({ left: 0, behavior: "smooth" })}>
                Start
              </button>
              <button className="btn" onClick={() => scroller.current?.scrollTo({ left: scroller.current.scrollWidth, behavior: "smooth" })}>
                Latest
              </button>
            </div>

            <Chart flow={flow} columns={columns} customerName={customerName} focus={focus} setFocus={setFocus} selected={selected?.id} onPick={pick} scroller={scroller} zoom={zoom} isOpen={!isClosed(c.status)} waitingOn={c.waiting_on} />
          </>
        )}
      </div>

      {drawer && flow && (
        <aside className="cf-drawer" aria-label="Details">
          <button className="iconbtn cf-x" onClick={() => setDrawer(null)} aria-label="Close details">
            <Icon name="close" size={16} />
          </button>
          {drawer.type === "evidence" ? (
            <Evidence flow={flow} />
          ) : drawer.type === "turn" ? (
            turn ? (
              <TurnCard
                key={turn.key}
                item={turn}
                onDone={(msg) => {
                  setDone(msg);
                  api.caseFlow(caseId).then(setFlow, () => {}); // show the outcome at once, not on the next event
                  const next = (flow.needs_you ?? []).find((i) => i.key !== turn.key);
                  setDrawer(next ? { type: "turn", key: next.key } : null);
                }}
              />
            ) : (
              <p className="cf-empty">{done || "This is no longer waiting for you."}</p>
            )
          ) : selected ? (
            <Detail n={selected} />
          ) : null}
        </aside>
      )}
    </div>
  );
}

/* ---------------- the chart ---------------- */

/** A row of the chart: each of our agents alone; everyone else grouped by side (data, checks, customer, suppliers). */
type Row = { key: string; lane: FlowLane; name: string; sub: string; ids: string[]; acts: number; grouped: boolean };
type Line = { id: string; x: number; y1: number; y2: number; tone: string };

function Chart({ flow, columns, customerName, focus, setFocus, selected, onPick, scroller, zoom, isOpen, waitingOn }: {
  zoom: number;
  flow: CaseFlow;
  columns: Column[];
  customerName: string;
  focus: string | null;
  setFocus: (id: string | null) => void;
  selected?: string;
  onPick: (n: FlowNode) => void;
  scroller: React.RefObject<HTMLDivElement | null>;
  isOpen: boolean;
  waitingOn: string;
}) {
  const grid = useRef<HTMLDivElement>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [size, setSize] = useState({ w: 0, h: 0 });

  const rows = useMemo(() => {
    const out: Row[] = [];
    for (const lane of LANES) {
      const as = flow.actors.filter((a) => a.lane === lane);
      if (!as.length) continue;
      if (lane === "team") {
        for (const a of as) out.push({ key: a.id, lane, name: a.name, sub: a.title || "Our team", ids: [a.id], acts: a.count, grouped: false });
      } else {
        out.push({
          key: `lane:${lane}`,
          lane,
          name: lane === "customer" ? customerName : LANE_LABEL[lane],
          sub: as.map((a) => a.name).join(", "),
          ids: as.map((a) => a.id),
          acts: as.reduce((n, a) => n + a.count, 0),
          grouped: true,
        });
      }
    }
    return out;
  }, [flow.actors, customerName]);
  const rowOf = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r, i) => r.ids.forEach((id) => m.set(id, i + 2))); // row 1 is the time header
    return m;
  }, [rows]);
  const groupedRow = useMemo(() => new Set(rows.flatMap((r, i) => (r.grouped ? [i + 2] : []))), [rows]);
  const template = `${NAME_W}px ${columns.map((c) => (c.kind === "gap" ? `${GAP_W}px` : `${COL_W}px`)).join(" ")} 160px`;
  const rowTemplate = `auto ${rows.map((r) => (r.acts ? "minmax(80px, auto)" : "58px")).join(" ")}`;

  // Lines are drawn after layout, from each card to the marker in the addressed row.
  useLayoutEffect(() => {
    const g = grid.current;
    if (!g) return;
    const measure = () => {
      const box = g.getBoundingClientRect();
      const z = (box.width / g.offsetWidth) || 1; // rects are in zoomed pixels, the svg is not
      const out: Line[] = [];
      g.querySelectorAll<HTMLElement>("[data-recv]").forEach((r) => {
        const card = g.querySelector<HTMLElement>(`[data-card="${r.dataset.recv}"]`);
        if (!card) return;
        const a = card.getBoundingClientRect();
        const b = r.getBoundingClientRect();
        const down = b.top > a.top;
        out.push({ id: r.dataset.recv!, x: (b.left + b.width / 2 - box.left) / z, y1: ((down ? a.bottom : a.top) - box.top) / z, y2: ((down ? b.top : b.bottom) - box.top) / z, tone: r.dataset.tone || "" });
      });
      setLines(out);
      setSize({ w: g.scrollWidth, h: g.scrollHeight });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(g);
    g.querySelectorAll("[data-card]").forEach((el) => ro.observe(el));
    return () => ro.disconnect();
  }, [flow, columns, rows, zoom]);

  const focusIds = focus ? rows.find((r) => r.key === focus)?.ids ?? [] : [];
  const involved = (n: FlowNode) => !focus || focusIds.includes(n.actor ?? "") || focusIds.includes(n.to_actor ?? "");
  const placed = columns.map((c, i) => ({ c, col: i + 2 }));
  const tailCol = columns.length + 2;

  return (
    <div className="cf-chart" ref={scroller}>
      <div className="cf-grid" ref={grid} style={{ gridTemplateColumns: template, gridTemplateRows: rowTemplate }}>
        <svg className="cf-lines" width={size.w} height={size.h} aria-hidden="true">
          <defs>
            <marker id="cf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M0 0 10 5 0 10z" fill="context-stroke" />
            </marker>
          </defs>
          {lines.map((l) => {
            const n = flow.nodes.find((x) => x.id === l.id);
            return <line key={l.id} x1={l.x} y1={l.y1} x2={l.x} y2={l.y2} className={`t-${l.tone}${n && !involved(n) ? " dim" : ""}`} markerEnd="url(#cf-arrow)" />;
          })}
        </svg>

        <div className="cf-corner" style={{ gridRow: 1, gridColumn: 1 }}>
          Who ↓ &nbsp; When →
        </div>
        {placed.map(({ c, col }) =>
          c.kind === "gap" ? (
            <div key={`g${col}`} className="cf-gapcol" style={{ gridRow: "1 / -1", gridColumn: col }}>
              <span>{c.label}</span>
            </div>
          ) : (
            <div key={`t${col}`} className={`cf-when${c.newDay ? " newday" : ""}`} style={{ gridRow: 1, gridColumn: col }}>
              {c.newDay && <small>{day(c.node.ts)}</small>}
              <b>{hm(c.node.ts)}</b>
            </div>
          ),
        )}

        {rows.map((r, i) => [
          <div key={`bg${r.key}`} className={`cf-rowbg lane-${r.lane}${focus === r.key ? " on" : ""}${i > 0 && rows[i - 1].lane !== r.lane ? " newlane" : ""}`} style={{ gridRow: i + 2, gridColumn: "1 / -1" }} />,
          <button key={`n${r.key}`} className={`cf-name lane-${r.lane}${focus === r.key ? " on" : ""}${i > 0 && rows[i - 1].lane !== r.lane ? " newlane" : ""}`} style={{ gridRow: i + 2, gridColumn: 1 }} onClick={() => setFocus(focus === r.key ? null : r.key)} aria-pressed={focus === r.key} title="Show only what involves them">
            <i aria-hidden="true">
              <Icon name={r.lane === "checks" ? "check" : r.lane === "data" ? "data" : r.grouped ? "talk" : "person"} size={16} />
            </i>
            <span>
              <b>{r.name}</b>
              <small>{r.sub}</small>
            </span>
          </button>,
        ])}

        {placed.map(({ c, col }) => {
          if (c.kind !== "node") return null;
          const n = c.node;
          const row = n.actor ? rowOf.get(n.actor) : undefined;
          const to = n.to_actor && n.to_actor !== n.actor ? rowOf.get(n.to_actor) : undefined;
          const dim = !involved(n);
          const recv = RECEIVED[n.kind];
          const tone = n.kind === "check" ? "bad" : n.kind === "decision" || n.kind === "ask" ? "decide" : n.kind.startsWith("mail") ? "mail" : "plain";
          return [
            row != null && (
              <div key={n.id} className={`cf-cell${dim ? " dim" : ""}`} style={{ gridRow: row, gridColumn: col }}>
                <NodeCard n={n} on={selected === n.id} onPick={() => onPick(n)} />
              </div>
            ),
            row != null && to != null && recv && (
              <div key={`${n.id}r`} className={`cf-recv-cell${to < row ? " up" : ""}${dim ? " dim" : ""}`} style={{ gridRow: to, gridColumn: col }}>
                <span className={`cf-recv t-${tone}`} data-recv={n.id} data-tone={tone}>
                  <Icon name={recv.icon} size={13} />
                  {groupedRow.has(to) && n.to_name ? `${n.to_name} ${recv.text}` : recv.text}
                </span>
              </div>
            ),
          ];
        })}

        {isOpen && (
          <div className="cf-tail" style={{ gridRow: "2 / -1", gridColumn: tailCol }}>
            <span>Still open{waitingOn ? ` · waiting on ${words(waitingOn)}` : ""}</span>
          </div>
        )}
      </div>
    </div>
  );
}

/* ---------------- one card per kind ---------------- */

function Chips({ chips, only }: { chips: FlowChip[]; only?: (c: FlowChip) => boolean }) {
  const list = only ? chips.filter(only) : chips;
  if (!list.length) return null;
  return (
    <span className="cf-chips">
      {list.map((x, i) => (
        <span key={i} className={`cf-chip t-${x.tone}`} title={x.why || undefined}>
          {x.label}
        </span>
      ))}
    </span>
  );
}

function Card({ n, on, onPick, cls, badge, icon, children }: { n: FlowNode; on: boolean; onPick: () => void; cls: string; badge: string; icon: string; children: ReactNode }) {
  return (
    <button className={`cf-card ${cls}${on ? " on" : ""}`} data-card={n.id} onClick={onPick} aria-expanded={on}>
      <span className="cf-badge">
        <Icon name={icon} size={15} />
        {badge}
      </span>
      {children}
    </button>
  );
}

function NodeCard({ n, on, onPick }: { n: FlowNode; on: boolean; onPick: () => void }) {
  const p = { n, on, onPick };
  switch (n.kind) {
    case "mail_out":
    case "mail_in": {
      const m = mailParts(n);
      const out = n.kind === "mail_out";
      return (
        <Card {...p} cls={`mail ${out ? "out" : "in"}`} badge={out ? "Mail sent" : "Reply received"} icon="mail">
          <span className="mail-head">
            <span>{out ? "To" : "From"}</span> <b>{out ? n.to_name : n.actor_name}</b>
          </span>
          <span className="mail-subj">{m.subject || m.text}</span>
          <Chips chips={n.chips} />
        </Card>
      );
    }
    case "ask":
      return (
        <Card {...p} cls="ask" badge={`Decision asked of ${n.to_name}`} icon="decide">
          <span className="ask-q">{n.text}</span>
          <span className="ask-opts">
            {n.items.map((o, i) => (
              <span key={i} className={o.recommended ? "rec" : ""} title={o.title}>
                {o.title.split(".")[0]}
              </span>
            ))}
            {n.items.some((o) => o.recommended) && <em>★ = recommended</em>}
          </span>
        </Card>
      );
    case "decision": {
      const letter = /^Chose (\S+)/.exec(n.title)?.[1];
      return (
        <Card {...p} cls="decision" badge="Decision made" icon="check">
          <span className="dec-row">
            {letter && <span className="dec-letter">{letter}</span>}
            <span>
              <b>{n.actor_name}</b> {letter ? `chose option ${letter}` : n.title.toLowerCase()}
            </span>
          </span>
          {n.text && <span className="dec-text">{n.text}</span>}
          <Chips chips={n.chips} only={(x) => x.label !== "decided"} />
        </Card>
      );
    }
    case "check":
      return (
        <Card {...p} cls="stop" badge={`${n.actor_name} stopped a mail`} icon="stop">
          <span className="stamp bad">Stopped</span>
          <span className="cf-txt">{n.text}</span>
        </Card>
      );
    case "review":
      return (
        <Card {...p} cls="review" badge="Draft review" icon="check">
          <span className={`stamp ${n.chips[0]?.tone === "ok" ? "ok" : "bad"}`}>{n.chips[0]?.label ?? "reviewed"}</span>
          <span className="cf-ttl">{n.title}</span>
          {n.text && <span className="cf-txt">{n.text}</span>}
        </Card>
      );
    case "work":
      return (
        <Card {...p} cls="work" badge={n.items.length > 1 ? `Worked on it · ${n.items.length} turns` : "Worked on it"} icon="search">
          <span className="cf-txt work-text">{n.text || n.title}</span>
          <Chips chips={n.chips} />
        </Card>
      );
    case "detected":
    case "redetected":
      return (
        <Card {...p} cls="alert" badge={n.kind === "detected" ? "Problem found" : "Finding changed"} icon="alert">
          <span className="cf-ttl">{n.title.replace(/^Found: /, "")}</span>
          {n.text && <span className="alert-amt">{n.text}</span>}
          <span className="cf-who">by {n.actor_name}</span>
        </Card>
      );
    case "opened":
      return (
        <Card {...p} cls="opened" badge="Case opened" icon="folder">
          <span className="cf-ttl">{n.text}</span>
          <span className="cf-who">{n.title}</span>
          <Chips chips={n.chips} />
        </Card>
      );
    case "closed":
      return (
        <Card {...p} cls="closed" badge="Case closed" icon="check">
          <span className="stamp ok big">{n.title.replace(/^Closed: /, "")}</span>
          {n.text && <span className="cf-txt">{n.text}</span>}
          <Chips chips={n.chips} />
        </Card>
      );
    case "indexed":
      return (
        <Card {...p} cls="files" badge={`${n.actor_name} read the files`} icon="doc">
          <span className="cf-ttl">
            {n.items.length} file{n.items.length === 1 ? "" : "s"} the evidence quotes
          </span>
          <ul className="files-list">
            {n.items.slice(0, 2).map((x, i) => (
              <li key={i}>{x.title}</li>
            ))}
            {n.items.length > 2 && <li>and {n.items.length - 2} more</li>}
          </ul>
        </Card>
      );
    case "worker":
      return (
        <Card {...p} cls="worker" badge={`Helper check for ${n.to_name}`} icon="search">
          <span className="cf-txt">{n.text}</span>
          <Chips chips={n.chips} />
        </Card>
      );
    case "assigned":
      return (
        <Card {...p} cls="note" badge="Case handed over" icon="folder">
          <span className="cf-ttl">
            {n.text.replace(/^Before: /, "") || "Nobody"} → {n.to_name}
          </span>
        </Card>
      );
    case "note":
    default:
      return (
        <Card {...p} cls="note" badge={`Message to ${n.to_name || "a colleague"}`} icon="talk">
          <span className="cf-txt bubble">{n.text}</span>
        </Card>
      );
  }
}

/* ---------------- the drawer ---------------- */

function Detail({ n }: { n: FlowNode }) {
  const isMail = n.kind === "mail_out" || n.kind === "mail_in";
  const m = isMail ? mailParts(n) : null;
  return (
    <div className="cf-detail">
      <p className="cf-dkind">{n.kind.replace(/_/g, " ")}</p>
      <h2>{m?.subject || n.title}</h2>
      <p className="cf-meta">
        {n.actor_name}
        {n.to_name && ` → ${n.to_name}`} · {when(n.ts)}
        {n.end_ts && ` to ${hm(n.end_ts)}`}
      </p>
      <Chips chips={n.chips} />
      {n.chips.some((x) => x.why) && (
        <ul className="cf-why">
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
        <ol className="cf-options">
          {n.items.map((o, i) => (
            <li key={i} className={o.recommended ? "rec" : ""}>
              <b>{o.title}</b>
              {o.recommended && <span className="cf-chip t-info">recommended</span>}
              {o.text && <p>{o.text}</p>}
            </li>
          ))}
        </ol>
      )}
      {m ? <p className="cf-bodytext">{m.text}</p> : n.body ? <p className="cf-bodytext">{n.body}</p> : n.text && n.kind !== "work" ? <p className="cf-bodytext">{n.text}</p> : null}
      {n.kind === "work" &&
        n.items.map((t, i) => (
          <article key={i} className="cf-turn">
            <p className="cf-meta">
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
                <ul className="cf-src">
                  {t.sources.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              </details>
            )}
          </article>
        ))}
      {n.kind !== "work" && n.kind !== "ask" && n.items.length > 0 && (
        <dl className="cf-dl">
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

function Evidence({ flow }: { flow: CaseFlow }) {
  return (
    <div className="cf-detail">
      <p className="cf-dkind">Evidence</p>
      <h2>What the case rests on</h2>
      <p className="cf-meta">Quotes recorded on the case, with the file each comes from.</p>
      <ul className="cf-evidence">
        {flow.case.evidence.map((e, i) => (
          <li key={i}>
            <blockquote>{e.quote}</blockquote>
            <small>{e.source}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}
