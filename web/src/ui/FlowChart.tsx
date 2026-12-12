/* A case as a sequence chart: who did what, to whom, and when. Time runs left to right; every actor has
   a row (names stay pinned on the left). Each act is a card in its actor's row, drawn as what it is: a mail
   looks like a mail, a decision like a decision, a stopped mail like a stamp. A line runs from the card to
   whoever it reached. Everything comes from GET /api/runtime/cases/{id}/flow; nothing is invented. */
import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { CaseFlow, FlowChip, FlowLane, FlowNode } from "../api";
import { gap } from "./caseStory";
import { Icon } from "./Icon";
import "./flowchart.css";

const LANES: FlowLane[] = ["data", "team", "checks", "customer", "supplier"];
const LANE_LABEL: Record<FlowLane, string> = {
  data: "Data & detection",
  team: "Our team",
  checks: "Checks",
  customer: "Customer",
  supplier: "Suppliers",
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
/** "Subject: X\n\nbody" as the backend writes mail bodies. */
function mailParts(n: FlowNode): { subject: string; text: string } {
  const m = /^Subject: (.*)\n\n?([\s\S]*)$/.exec(n.body || "");
  return m ? { subject: m[1], text: m[2] } : { subject: "", text: n.text };
}

type Column = { kind: "node"; node: FlowNode; newDay: boolean } | { kind: "gap"; label: string };

/** The case as a sequence chart: one row per actor, time left to right, a line from each act to whoever it reached. */
export function FlowChart({ flow, customerName, selected, onPick, isOpen, waitingOn }: { flow: CaseFlow; customerName: string; selected?: string; onPick: (n: FlowNode) => void; isOpen: boolean; waitingOn: string }) {
  const [focus, setFocus] = useState<string | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const columns: Column[] = useMemo(() => {
    const out: Column[] = [];
    let prev: FlowNode | undefined;
    for (const n of flow.nodes) {
      const newDay = !prev || day(prev.ts) !== day(n.ts);
      const g = prev?.ts && n.ts ? Date.parse(n.ts) - Date.parse(prev.ts) : 0;
      if (prev && !newDay && g > 45 * 60_000) out.push({ kind: "gap", label: gap(prev.ts!, n.ts!) });
      out.push({ kind: "node", node: n, newDay });
      prev = n;
    }
    return out;
  }, [flow]);
  // open at the newest end: that is where the case stands
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [flow.case.id]);
  return (
    <div className="cv-flow">
      <div className="cv-flow-tools">
        <span>Time runs left to right. Click a name to follow one person, a card for the full text.</span>
        <button className="hud-link" onClick={() => scroller.current?.scrollTo({ left: 0, behavior: "smooth" })}>
          ← Start
        </button>
        <button className="hud-link" onClick={() => scroller.current?.scrollTo({ left: scroller.current.scrollWidth, behavior: "smooth" })}>
          Latest →
        </button>
      </div>
      <Chart flow={flow} columns={columns} customerName={customerName} focus={focus} setFocus={setFocus} selected={selected} onPick={onPick} scroller={scroller} zoom={1} isOpen={isOpen} waitingOn={waitingOn} />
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

export function NodeCard({ n, on, onPick }: { n: FlowNode; on: boolean; onPick: () => void }) {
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
