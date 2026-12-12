/* The right-hand panels besides the agent inspector: now (objectives), mail and cases. */
import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, type CaseRow, type Funnel, type MailDraft, type MailMessage, type MailThread, type NeedsYouSummary } from "../api";
import { director } from "../director";
import { resolveLook } from "../scene/character";
import { OBJECTIVE_ORDER, isLiveObjective, isOpenStatus, jurorName, money, nameOf, outIn, placeFallbackName, rates, shortages, type ObjectiveState, type WorldState } from "../state";
import { Icon } from "./Icon";
import { clock } from "./describe";
import { ScorecardPanel } from "./Scorecard";

export type PanelState =
  | { kind: "now" }
  | { kind: "story"; caseId: number }
  | { kind: "agent"; id: string }
  | { kind: "cases"; caseId?: number }
  | { kind: "mail"; tab?: "drafts" | "threads"; threadId?: number; draftId?: number }
  | { kind: "inbox" }
  | { kind: "jury" };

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

/* ---------------- mail ---------------- */

const MAIL_EVENTS = (t: string) => t.startsWith("email.");

export function MailPanel({ state, live, view, onOpen, onClose }: { state: WorldState; live: boolean; view: Extract<PanelState, { kind: "mail" }>; onOpen: Open; onClose: () => void }) {
  if (view.draftId != null) return <DraftView id={view.draftId} state={state} live={live} onOpen={onOpen} onBack={() => onOpen({ kind: "mail", tab: "drafts" })} onClose={onClose} />;
  if (view.threadId != null) return <ThreadView id={view.threadId} state={state} onOpen={onOpen} onBack={() => onOpen({ kind: "mail", tab: "threads" })} onClose={onClose} />;
  return <MailList state={state} tab={view.tab ?? (Object.keys(state.drafts).length ? "drafts" : "threads")} onOpen={onOpen} onClose={onClose} />;
}

function MailList({ state, tab, onOpen, onClose }: { state: WorldState; tab: "drafts" | "threads"; onOpen: Open; onClose: () => void }) {
  const [threads, setThreads] = useState<MailThread[] | null>(null);
  const [drafts, setDrafts] = useState<MailDraft[] | null>(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback((signal: AbortSignal) => {
    Promise.all([api.mailThreads(), api.mailDrafts("")]).then(
      ([t, d]) => {
        if (signal.aborted) return;
        setThreads(t);
        setDrafts(d);
        setFailed(false);
      },
      () => !signal.aborted && setFailed(true),
    );
  }, []);
  useLive(load, MAIL_EVENTS);
  const pending = (drafts ?? []).filter((d) => d.status === "pending");
  const decided = (drafts ?? []).filter((d) => d.status !== "pending");
  return (
    <Shell title="Mail" sub={threads ? `${threads.length} thread${threads.length === 1 ? "" : "s"} · ${pending.length} draft${pending.length === 1 ? "" : "s"} waiting` : "Loading"} onClose={onClose}>
      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={tab === "drafts"} className={tab === "drafts" ? "on" : ""} onClick={() => onOpen({ kind: "mail", tab: "drafts" })}>
          Drafts{pending.length > 0 && <b className="count">{pending.length}</b>}
        </button>
        <button role="tab" aria-selected={tab === "threads"} className={tab === "threads" ? "on" : ""} onClick={() => onOpen({ kind: "mail", tab: "threads" })}>
          Threads
        </button>
      </div>
      {failed && <p className="note">The mail module did not answer. It may not be running on this backend.</p>}
      {tab === "drafts" && (
        <section>
          {drafts && drafts.length === 0 && <p className="empty">No drafts yet. When an agent writes mail that needs a review, it shows up here.</p>}
          {pending.length > 0 && <h3>Waiting for review</h3>}
          <ul className="rows">
            {pending.map((d) => (
              <DraftRow key={d.id} d={d} s={state} onOpen={onOpen} />
            ))}
          </ul>
          {decided.length > 0 && <h3 className="gap">Decided</h3>}
          <ul className="rows">
            {decided.map((d) => (
              <DraftRow key={d.id} d={d} s={state} onOpen={onOpen} />
            ))}
          </ul>
        </section>
      )}
      {tab === "threads" && (
        <section>
          {threads && threads.length === 0 && <p className="empty">No mail threads yet.</p>}
          <ul className="rows">
            {(threads ?? []).map((t) => (
              <li key={t.id}>
                <button className="row-btn" onClick={() => onOpen({ kind: "mail", threadId: t.id })}>
                  <span className="row-top">
                    <span className={`dir ${t.last_direction}`}>{t.last_direction === "in" ? "Reply in" : "Sent"}</span>
                    <time>{clock(t.last_at || t.updated_at)}</time>
                    {t.unread > 0 && <b className="count">{t.unread} new</b>}
                  </span>
                  <span className="row-title">{t.subject}</span>
                  <span className="row-sub">
                    {t.counterpart_name} · {t.messages} message{t.messages === 1 ? "" : "s"} · {t.owner_agent_id ? nameOf(state, t.owner_agent_id) : "no owner"}
                    {t.case_id != null && <> · case {t.case_id}</>}
                  </span>
                  {t.last_preview && <span className="row-prev">{t.last_preview}</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Shell>
  );
}

function DraftRow({ d, s, onOpen }: { d: MailDraft; s: WorldState; onOpen: Open }) {
  const reviewer = d.status === "pending" ? d.reviewer : d.decided_by;
  return (
    <li>
      <button className={`row-btn${d.status === "pending" && d.reviewer === "human" ? " hot" : ""}`} onClick={() => onOpen({ kind: "mail", draftId: d.id })}>
        <span className="row-top">
          <span className={`st st-${d.status}`}>{d.status === "pending" ? (d.reviewer === "human" ? "Needs you" : "In review") : d.status}</span>
          <time>{clock(d.decided_at || d.created_at)}</time>
        </span>
        <span className="row-title">{d.subject}</span>
        <span className="row-sub">
          {nameOf(s, d.agent_id)} to {d.to_name || d.to} · {d.status === "pending" ? "reviewer" : "decided by"} {reviewer === "human" ? "you" : nameOf(s, reviewer)}
        </span>
        {d.status === "rejected" && d.note && <span className="row-prev">{d.note}</span>}
      </button>
    </li>
  );
}

function DraftView({ id, state, live, onOpen, onBack, onClose }: { id: number; state: WorldState; live: boolean; onOpen: Open; onBack: () => void; onClose: () => void }) {
  const [d, setD] = useState<MailDraft | null>(null);
  const [missing, setMissing] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.mailDraft(id).then(
        (x) => !signal.aborted && setD(x),
        () => !signal.aborted && setMissing(true),
      );
    },
    [id],
  );
  useLive(load, (t) => t === "email.draft_decided" || t === "email.sent");

  const decide = async (status: "approved" | "rejected") => {
    if (status === "rejected" && !note.trim()) {
      setError("Say why, so the author can fix it.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      setD(await api.decideDraft(id, status, note.trim()));
      setConfirm(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The decision did not go through.");
    }
    setBusy(false);
  };

  const pending = d?.status === "pending";
  return (
    <Shell title={d ? d.subject : `Draft ${id}`} sub={d ? `Draft ${d.id} · ${d.op}` : "Loading"} onBack={onBack} onClose={onClose}>
      {missing && <p className="note">This draft is not on the backend.</p>}
      {d && (
        <>
          <dl className="facts">
            <div>
              <dt>Author</dt>
              <dd>
                <Who id={d.agent_id} s={state} onOpen={onOpen} />
              </dd>
            </div>
            <div>
              <dt>{pending ? "Reviewer" : "Decided by"}</dt>
              <dd>
                <Who id={pending ? d.reviewer : d.decided_by} s={state} onOpen={onOpen} />
              </dd>
            </div>
            <div className="span">
              <dt>To</dt>
              <dd className="plain">
                {d.to_name} <span className="addr">{d.to}</span>
              </dd>
            </div>
            <div>
              <dt>Status</dt>
              <dd>
                <span className={`st st-${d.status}`}>{pending ? "Waiting" : d.status}</span>
              </dd>
            </div>
            <div>
              <dt>Case</dt>
              <dd>
                {d.case_id != null ? (
                  <button className="linkish" onClick={() => onOpen({ kind: "cases", caseId: d.case_id! })}>
                    Case {d.case_id}
                  </button>
                ) : (
                  "None"
                )}
              </dd>
            </div>
          </dl>
          {!pending && (
            <section className={`verdict v-${d.status}`}>
              <h3>
                {d.status === "approved" ? "Approved" : "Rejected"} by {d.decided_by === "human" ? "you" : nameOf(state, d.decided_by)}
                {d.decided_at && <> · {clock(d.decided_at)}</>}
              </h3>
              <p>{d.note || "No note."}</p>
              {d.thread_id != null && (
                <button className="linkish" onClick={() => onOpen({ kind: "mail", threadId: d.thread_id! })}>
                  Open the thread
                </button>
              )}
            </section>
          )}
          <section>
            <h3>{d.status === "pending" ? "Exactly what goes out" : d.status === "approved" ? "What went out" : "What it would have sent"}</h3>
            <pre className="letter">{d.text || d.body}</pre>
          </section>
        </>
      )}
      {d && pending && (
        <section className="decide">
          <h3>Your decision</h3>
          {!live ? (
            <p className="empty">Decisions work in live mode.</p>
          ) : (
            <>
              <textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to the author (required to reject)" rows={3} aria-label="Note to the author" />
              {error && <p className="err">{error}</p>}
              {!confirm ? (
                <div className="row">
                  <button className="btn solid" disabled={busy} onClick={() => setConfirm(true)}>
                    Approve and send
                  </button>
                  <button className="btn" disabled={busy} onClick={() => void decide("rejected")}>
                    Reject
                  </button>
                </div>
              ) : (
                <div className="confirm">
                  <p>This sends the mail above to {d.to_name || d.to} now. It cannot be called back.</p>
                  <div className="row">
                    <button className="btn solid signal" disabled={busy} onClick={() => void decide("approved")}>
                      Send it
                    </button>
                    <button className="btn" disabled={busy} onClick={() => setConfirm(false)}>
                      Not yet
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </section>
      )}
    </Shell>
  );
}

function ThreadView({ id, state, onOpen, onBack, onClose }: { id: number; state: WorldState; onOpen: Open; onBack: () => void; onClose: () => void }) {
  const [t, setT] = useState<(MailThread & { messages: MailMessage[] }) | null>(null);
  const [missing, setMissing] = useState(false);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.mailThread(id).then(
        (x) => !signal.aborted && setT(x),
        () => !signal.aborted && setMissing(true),
      );
    },
    [id],
  );
  useLive(load, MAIL_EVENTS);
  return (
    <Shell title={t?.subject ?? `Thread ${id}`} sub={t ? `${t.counterpart_name} · ${t.status}` : "Loading"} onBack={onBack} onClose={onClose}>
      {missing && <p className="note">This thread is not on the backend.</p>}
      {t && (
        <dl className="facts">
          <div>
            <dt>Written by</dt>
            <dd>
              <Who id={t.owner_agent_id} s={state} onOpen={onOpen} />
            </dd>
          </div>
          <div>
            <dt>Case</dt>
            <dd>
              {t.case_id != null ? (
                <button className="linkish" onClick={() => onOpen({ kind: "cases", caseId: t.case_id! })}>
                  Case {t.case_id}
                </button>
              ) : (
                "None"
              )}
            </dd>
          </div>
        </dl>
      )}
      <ol className="mails">
        {(t?.messages ?? []).map((m) => (
          <li key={m.id} className={`mail ${m.direction}`}>
            <p className="mail-head">
              <span className={`dir ${m.direction}`}>{m.direction === "in" ? "In" : "Out"}</span>
              <span className="from">{m.direction === "out" && m.agent_id ? nameOf(state, m.agent_id) : m.from}</span>
              <time>{clock(m.at)}</time>
              {m.dry_run && <span className="st st-pending">dry run</span>}
            </p>
            <pre className="letter">{m.text}</pre>
          </li>
        ))}
      </ol>
    </Shell>
  );
}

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
                            <button className="linkish" onClick={() => onOpen({ kind: "mail", threadId: t.id })}>
                              {t.subject}
                            </button>{" "}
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

/* ---------------- now: what the company is trying to do ---------------- */

function customerName(s: WorldState, id: string | null): string {
  if (!id) return "The company";
  const key = `customer:${id}`;
  return s.places[key]?.name || placeFallbackName(key);
}

function Avatar({ id, s }: { id: string | null; s: WorldState }) {
  const a = id ? s.agents[id] : undefined;
  const color = a ? resolveLook(a.role, a.accessory, a.color).color : "var(--paper-3)";
  return <i className="avatar" style={{ background: color }} aria-hidden="true" />;
}

function ObjectiveRow({ o, s, onOpen }: { o: ObjectiveState; s: WorldState; onOpen: Open }) {
  const owner = o.owner ? s.agents[o.owner] : undefined;
  return (
    <li className={`objective o-${o.status}`}>
      <div className="row-top">
        <span className={`st st-${o.status}`}>{statusWord(o.status)}</span>
        <span className="owner">
          <Avatar id={o.owner} s={s} />
          {o.owner ? <Who id={o.owner} s={s} onOpen={onOpen} /> : "no owner yet"}
        </span>
        {owner?.activity && isLiveObjective(o.status) && <span className="doing">{owner.activity}</span>}
      </div>
      <p className="row-title">{o.title}</p>
      {o.waitingFor && o.status !== "done" && o.status !== "dropped" && (
        <p className="waiting-for">
          <b>Waiting for</b> {o.waitingFor}
        </p>
      )}
      {o.progress && <p className="progress clamp" title={o.progress}>{o.progress}</p>}
      {o.nextStep && isLiveObjective(o.status) && (
        <p className="next clamp" title={o.nextStep}>
          <b>Next</b> {o.nextStep}
        </p>
      )}
      {o.caseIds.length > 0 && (
        <p className="o-cases">
          {o.caseIds.map((id) => (
            <button key={id} className="linkish" onClick={() => onOpen({ kind: "cases", caseId: id })}>
              Case {id}
              {s.cases[id]?.amount != null ? ` · ${money(s.cases[id].amount, s.cases[id].currency)}` : ""}
            </button>
          ))}
        </p>
      )}
    </li>
  );
}

const FUNNEL_STEPS: [string, string][] = [
  ["detected", "Detected"],
  ["owned", "Owned"],
  ["first_question", "First question"],
  ["decision_requested", "Decision requested"],
  ["decided", "Decided"],
  ["resolved", "Resolved"],
];

/** The company plan: where a customer's cases stand, from detection to an outcome (GET /api/evals/outcomes). */
function CompanyPlan({ customerId, name }: { customerId: string; name: string }) {
  const [f, setF] = useState<Funnel | null>(null);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.outcomes(customerId).then(
        (r) => !signal.aborted && setF(r?.now ?? null),
        () => {},
      );
    },
    [customerId],
  );
  useLive(load, (t) => t.startsWith("case.") || t.startsWith("approval.") || t === "email.sent");
  if (!f || !f.cases) return null;
  const top = Math.max(1, f.reached.detected ?? f.cases);
  const st = f.by_state;
  // a gain is shown only when the supplier's evidence backs it (D-060); claims and amounts at stake are not gains
  const recovered = Object.entries(f.money?.recovered || {}).filter(([, a]) => a > 0).map(([c, a]) => money(a, c)).join(" · ");
  return (
    <section className="now-group">
      <h3>Company plan · {name}</h3>
      <ul className="funnel">
        {FUNNEL_STEPS.map(([k, label], i) => {
          const n = f.reached[k] ?? 0;
          return (
            <li key={k} className={i === FUNNEL_STEPS.length - 1 ? "last" : ""}>
              <span>{label}</span>
              <span className="bar"><i style={{ width: `${(n / top) * 100}%` }} /></span>
              <b>{n}</b>
            </li>
          );
        })}
      </ul>
      {st ? (
        <ul className="case-states row-sub" style={{ listStyle: "none", padding: 0, margin: 0 }}>
          <li>Being worked: <b>{st.open}</b></li>
          <li>
            Waiting: customer {st.waiting.customer} · supplier {st.waiting.supplier} · data {st.waiting.data}
          </li>
          {st.watch > 0 && <li>To watch: {st.watch}</li>}
          <li>
            Closed: supplier confirmed {st.closed.supplier} · our position {st.closed.enforced} · decided{" "}
            {st.closed.decision} · do nothing {st.closed.no_action} · dropped {st.closed.dropped}
          </li>
          {recovered && (
            <li title="Only what the supplier's own evidence shows coming back">Recovered, supplier confirmed: <b>{recovered}</b></li>
          )}
        </ul>
      ) : (
        <p className="row-sub">
          {f.open} open · {f.dropped} dropped
        </p>
      )}
    </section>
  );
}

/** Shortage Radar (D-043): parts projected to run out, soonest first; each opens its case's story. */
function ShortageRadar({ state, onOpen }: { state: WorldState; onOpen: Open }) {
  const list = shortages(state);
  if (!list.length) return null;
  return (
    <section className="now-group">
      <h3>Shortage radar</h3>
      <p className="row-sub">Stock projected day by day from the production plan, the bill of materials and open supply.</p>
      <ul className="radar">
        {list.map((x) => (
          <li key={x.c.id} className={x.days <= 7 ? "urgent" : ""}>
            <button className="radar-row" onClick={() => onOpen({ kind: "story", caseId: x.c.id })}>
              <b>{x.part || x.c.title}</b>
              <span className="radar-when">{outIn(x.days)}</span>
              <span className="row-sub">
                {[x.supplier && `supplier ${x.supplier}`, nameOf(state, x.c.ownerId), !!x.c.amount && money(x.c.amount, x.c.currency)].filter(Boolean).join(" · ")}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The jury: who scores the company's work, and whether that score counts yet (D-033). */
function JuryTable({ state }: { state: WorldState }) {
  const judges = Object.values(state.jury).filter((j) => j.kind === "judge");
  const codes = Object.values(state.jury).filter((j) => j.kind === "code");
  if (!judges.length && !codes.length) return null;
  return (
    <section className="now-group">
      <h3>The jury</h3>
      <p className="row-sub">Judges count only once they catch bad work and pass good work often enough. Nobody they judge can change them.</p>
      <table className="jury-table">
        <tbody>
          {judges.map((j) => (
            <tr key={j.name}>
              <td>{jurorName(j.name)} {j.version}</td>
              <td>{j.calibrated === null ? "not calibrated yet" : rates(j)}</td>
              <td><span className={`pill${j.calibrated ? " ok" : ""}`}>{j.calibrated ? "trusted" : "in training"}</span></td>
            </tr>
          ))}
          {codes.length > 0 && (
            <tr>
              <td>{codes.length} code check{codes.length === 1 ? "" : "s"}</td>
              <td>{codes.map((c) => jurorName(c.name)).join(", ")}</td>
              <td><span className="pill ok">trusted</span></td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

export function NowPanel({ state, onOpen, onClose }: { state: WorldState; onOpen: Open; onClose: () => void }) {
  const [showClosed, setShowClosed] = useState(false);
  const all = Object.values(state.objectives);
  const live = all.filter((o) => isLiveObjective(o.status));
  const closed = all.filter((o) => !isLiveObjective(o.status));
  const waiting = live.filter((o) => o.status === "waiting").length;
  const order = (a: ObjectiveState, b: ObjectiveState) => OBJECTIVE_ORDER.indexOf(a.status) - OBJECTIVE_ORDER.indexOf(b.status) || a.id - b.id;
  const groups = new Map<string, ObjectiveState[]>();
  for (const o of [...live, ...(showClosed ? closed : [])].sort(order)) {
    const k = o.customerId || "";
    groups.set(k, [...(groups.get(k) || []), o]);
  }
  const sub = !all.length
    ? "Nothing set yet"
    : `${live.length} under way${waiting ? ` · ${waiting} waiting` : ""}${closed.length ? ` · ${closed.length} closed` : ""}`;
  return (
    <Shell title="Now" sub={sub} onClose={onClose}>
      {Object.values(state.places)
        .filter((p) => p.kind === "customer")
        .map((p) => (
          <Fragment key={p.id}>
            <CompanyPlan customerId={p.id.slice("customer:".length)} name={p.name} />
            <ScorecardPanel customerId={p.id.slice("customer:".length)} name={p.name} />
          </Fragment>
        ))}
      <ShortageRadar state={state} onOpen={onOpen} />
      {!all.length ? (
        <section className="empty-now">
          <p>The CEO has not set objectives yet.</p>
          <p className="row-sub">Each objective appears here as soon as it is set, with its owner, its next step and what it is waiting for.</p>
        </section>
      ) : (
        <>
          {[...groups].map(([cid, list]) => (
            <section key={cid} className="now-group">
              <h3>For {customerName(state, cid || null)}</h3>
              <ul className="objectives">
                {list.map((o) => (
                  <ObjectiveRow key={o.id} o={o} s={state} onOpen={onOpen} />
                ))}
              </ul>
            </section>
          ))}
          {!live.length && <section className="empty-now"><p>No objective is under way right now.</p></section>}
          {closed.length > 0 && (
            <section>
              <button className="btn" onClick={() => setShowClosed((v) => !v)}>
                {showClosed ? "Hide done and dropped" : `Show done and dropped (${closed.length})`}
              </button>
            </section>
          )}
        </>
      )}
      <JuryTable state={state} />
    </Shell>
  );
}
