/* The left-hand panels besides the agent inspector and the case story: the case list, and the shared shell. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type CaseRow, type MailThread, type NeedsYouSummary } from "../api";
import { director } from "../director";
import { isOpenStatus, money, nameOf, type WorldState } from "../state";
import { Icon } from "./Icon";
import { clock } from "./describe";

export type PanelState =
  | { kind: "story"; caseId: number }
  | { kind: "agent"; id: string }
  | { kind: "cases"; caseId?: number };

export type Open = (p: PanelState) => void;

/** Reload `load` now and again (debounced) whenever an event of interest arrives. */
export function useLive(load: (signal: AbortSignal) => void, interested: (type: string) => boolean) {
  useEffect(() => {
    const ac = new AbortController();
    load(ac.signal);
    let timer = 0;
    const off = director.onEvent((e) => {
      if (!interested(e.type)) return;
      clearTimeout(timer);
      timer = window.setTimeout(() => load(ac.signal), 400);
    });
    return () => {
      ac.abort();
      off();
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);
}

export function Shell({ title, sub, onClose, onBack, children, foot, mark }: { title: string; sub?: ReactNode; onClose: () => void; onBack?: () => void; children: ReactNode; foot?: ReactNode; mark?: ReactNode }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => close.current?.focus({ preventScroll: true }), []);
  return (
    <aside className="inspector label" aria-label={title}>
      <header>
        {onBack && (
          <button className="iconbtn" onClick={onBack} aria-label="Back">
            <Icon name="back" size={16} />
          </button>
        )}
        {mark}
        <div className="who">
          <h2 className={title.length > 30 ? "long" : ""}>{title}</h2>
          {sub && <p>{sub}</p>}
        </div>
        <button ref={close} className="iconbtn" onClick={onClose} aria-label="Close">
          <Icon name="close" size={16} />
        </button>
      </header>
      <div className="scroll">{children}</div>
      {foot}
    </aside>
  );
}

function Who({ id, s, onOpen }: { id: string | null | undefined; s: WorldState; onOpen: Open }) {
  if (!id) return <>nobody</>;
  if (id === "human") return <>you</>;
  if (!s.agents[id]) return <>{nameOf(s, id)}</>;
  return (
    <button className="linkish" onClick={() => onOpen({ kind: "agent", id })}>
      {nameOf(s, id)}
    </button>
  );
}

const statusWord = (st: string) => st.replace(/_/g, " ");
const waitLine = (c: { draft: number; decision: number; stuck: number }) =>
  [c.decision && "decide", c.draft && `${c.draft} mail${c.draft > 1 ? "s" : ""} to OK`, c.stuck && "hint"].filter(Boolean).join(" · ") + " · you";

/* ---------------- cases ---------------- */

export function CasesPanel({ state, view, onOpen, onClose, waiting }: { state: WorldState; view: Extract<PanelState, { kind: "cases" }>; onOpen: Open; onClose: () => void; waiting?: NeedsYouSummary | null }) {
  const forYou = new Map((waiting?.cases ?? []).map((c) => [c.case_id, c]));
  const [cases, setCases] = useState<CaseRow[] | null>(null);
  const [threads, setThreads] = useState<MailThread[]>([]);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState<number | null>(view.caseId ?? null);
  const load = useCallback((signal: AbortSignal) => {
    api.cases().then(
      (c) => {
        if (signal.aborted) return;
        setCases(c);
        setFailed(false);
      },
      () => !signal.aborted && setFailed(true),
    );
    api.mailThreads().then((t) => !signal.aborted && setThreads(t), () => {});
  }, []);
  useLive(load, (t) => t.startsWith("case.") || t === "email.sent" || t === "email.received");
  const focus = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (view.caseId != null) setOpen(view.caseId);
  }, [view.caseId]);
  useEffect(() => {
    if (view.caseId != null && cases) focus.current?.scrollIntoView({ block: "start" });
  }, [cases === null, view.caseId]);

  const list = [...(cases ?? [])].sort((a, b) => Number(forYou.has(b.id)) - Number(forYou.has(a.id)) || Number(isOpenStatus(b.status)) - Number(isOpenStatus(a.status)) || (b.value_amount ?? 0) - (a.value_amount ?? 0));
  const totals: Record<string, number> = {};
  for (const c of list) if (isOpenStatus(c.status) && c.value_amount != null) totals[c.value_currency || ""] = (totals[c.value_currency || ""] || 0) + c.value_amount;
  const openCount = list.filter((c) => isOpenStatus(c.status)).length;

  return (
    <Shell title="Cases" sub={cases ? `${openCount} open of ${list.length}` : "Loading"} onClose={onClose}>
      {failed && <p className="note">Could not load the cases.</p>}
      <section className="stake">
        <h3>Money at stake in open cases</h3>
        {Object.keys(totals).length === 0 && <p className="empty">No open case carries a value yet.</p>}
        <ul>
          {Object.entries(totals)
            .sort((a, b) => b[1] - a[1])
            .map(([cur, amt]) => (
              <li key={cur}>
                <b>{Math.round(amt).toLocaleString("en-US")}</b>
                <span>{cur || "no currency"}</span>
              </li>
            ))}
        </ul>
        {Object.keys(totals).length > 1 && <p className="sub">Each currency is totalled on its own; they are never added together.</p>}
      </section>
      <ol className="case-list">
        {list.map((c) => {
          const linked = threads.filter((t) => t.case_id === c.id);
          const expanded = open === c.id;
          return (
            <li key={c.id} ref={c.id === view.caseId ? focus : undefined} className={`case${isOpenStatus(c.status) ? "" : " closed"}${expanded ? " expanded" : ""}`}>
              <button className="case-head" onClick={() => setOpen(expanded ? null : c.id)} aria-expanded={expanded}>
                <span className="row-top">
                  <span className={`st st-${c.status}`}>{statusWord(c.status)}</span>
                  <span className="case-id">Case {c.id}</span>
                  <span className="case-type">{statusWord(c.type)}</span>
                  {forYou.has(c.id) && (
                    <span className="for-you" title="Waiting for you: open the case to act">
                      {waitLine(forYou.get(c.id)!)}
                    </span>
                  )}
                </span>
                <span className="case-title">{c.title}</span>
                <span className="case-value">{c.value_amount != null ? money(c.value_amount, c.value_currency) : "No value"}</span>
              </button>
              {expanded && (
                <div className="case-body">
                  <p className="row-sub">
                    Owner <Who id={c.owner_agent_id} s={state} onOpen={onOpen} /> · opened {clock(c.created_at)} · updated {clock(c.updated_at)}
                  </p>
                  <button className={`btn solid follow${forYou.has(c.id) ? " signal" : ""}`} onClick={() => onOpen({ kind: "story", caseId: c.id })}>
                    <Icon name={forYou.has(c.id) ? "decide" : "play"} />
                    {forYou.has(c.id) ? "Open the case: it waits for you" : "Follow this case, step by step"}
                  </button>
                  {c.summary && <p className="case-summary">{c.summary}</p>}
                  {linked.length > 0 && (
                    <>
                      <h3>Mail</h3>
                      <ul className="links">
                        {linked.map((t) => (
                          <li key={t.id}>
                            <span>{t.subject}</span>{" "}
                            <span className="row-sub">
                              {t.counterpart_name} · {t.messages} message{t.messages === 1 ? "" : "s"}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  <h3>Evidence</h3>
                  {(c.evidence ?? []).length === 0 && <p className="empty">None recorded.</p>}
                  <ol className="evidence">
                    {(c.evidence ?? []).map((ev, i) => (
                      <li key={i}>
                        {ev.quote && <q>{String(ev.quote)}</q>}
                        {ev.source && <span className="src">{String(ev.source)}</span>}
                        {!ev.quote && !ev.source && <span className="src">{JSON.stringify(ev)}</span>}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </li>
          );
        })}
      </ol>
    </Shell>
  );
}

