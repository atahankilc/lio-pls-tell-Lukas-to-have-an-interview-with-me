/* The side panel for one agent: who it is, what it is doing, how it got here,
   what it knows, what it costs, and a line to talk to it. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type AgentDetail, type ChangeAttempt, type MessageRow, type Performance, type ScoreStat, type TurnRow } from "../api";
import { director } from "../director";
import { resolveLook } from "../scene/character";
import { isOpen, money, nameOf, tierRank, tierWord, type WorldState } from "../state";
import { Icon } from "./Icon";
import { clock, describeEvent, placeName, usd } from "./describe";
import type { Open } from "./Panels";

function concerns(id: string, e: { agent_id: string | null; payload: Record<string, any> }): boolean {
  const p = e.payload || {};
  return e.agent_id === id || p.to === id || p.from === id || p.subject_agent === id || p.agent?.id === id;
}

export function Inspector({ id, state, live, onClose, onOpen }: { id: string; state: WorldState; live: boolean; onClose: () => void; onOpen: Open }) {
  const a = state.agents[id];
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [messages, setMessages] = useState<MessageRow[]>([]);
  const [missing, setMissing] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [perf, setPerf] = useState<Performance | null>(null);
  const [perfState, setPerfState] = useState<"loading" | "ok" | "none">("loading");
  const [changes, setChanges] = useState<ChangeAttempt[]>([]);
  const [turns, setTurns] = useState<TurnRow[]>([]);
  const perfAt = useRef(0);
  const chatEnd = useRef<HTMLDivElement>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);

  const load = useCallback(
    (signal?: AbortSignal) => {
      api.agent(id, signal).then(
        (d) => {
          setDetail(d);
          setMissing(false);
        },
        (err) => {
          if (err?.name !== "AbortError") setMissing(true);
        },
      );
      api.turns(id, signal).then((t) => setTurns(t), () => {});
      if (Date.now() - perfAt.current > 15000) {
        perfAt.current = Date.now();
        api.performance(id, signal).then(
          (p) => {
            setPerf(p);
            setPerfState("ok");
          },
          (err) => err?.name !== "AbortError" && setPerfState((was) => (was === "ok" ? was : "none")),
        );
        api.changes(id, signal).then((c) => setChanges(c.attempts ?? []), () => {});
      }
      api.messages(id, signal).then(
        (m) => {
          setMessages(m);
          if (m.length && m[m.length - 1].from_id !== "human") setWaiting(false);
        },
        () => {},
      );
    },
    [id],
  );

  useEffect(() => {
    const ac = new AbortController();
    load(ac.signal);
    let timer = 0;
    const off = director.onEvent((e) => {
      if (!concerns(id, e)) return;
      clearTimeout(timer);
      timer = window.setTimeout(() => load(ac.signal), 450);
    });
    closeBtn.current?.focus({ preventScroll: true });
    return () => {
      ac.abort();
      off();
      clearTimeout(timer);
    };
  }, [id, load]);

  useEffect(() => {
    chatEnd.current?.scrollIntoView({ block: "nearest" });
  }, [messages.length, waiting]);

  const send = async () => {
    const body = draft.trim();
    if (!body || sending) return;
    setSending(true);
    setSendError(false);
    try {
      const thread = [...messages].reverse().find((m) => m.thread_id)?.thread_id;
      const m = await api.chat(id, body, thread);
      setMessages((list) => (list.some((x) => x.id === m.id) ? list : [...list, m]));
      setDraft("");
      setWaiting(true);
    } catch {
      setSendError(true);
    }
    setSending(false);
  };

  const gone = !a;
  const name = a?.name ?? detail?.name ?? id;
  const title = a?.title ?? detail?.title ?? "";
  const tier = a?.tier ?? detail?.tier ?? "";
  const look = resolveLook(a?.role ?? detail?.role ?? "", a?.accessory ?? detail?.appearance?.accessory ?? null, a?.color ?? detail?.appearance?.color ?? null);
  const model = a?.model ?? detail?.model ?? null;
  const manager = a?.managerId ?? detail?.manager_id ?? null;
  const versions = detail ? [...detail.versions].sort((x, y) => y.version - x.version) : [];
  const cases = Object.values(state.cases).filter((c) => c.ownerId === id);
  const recent = (detail?.recent_events ?? []).map((e) => ({ e, text: describeEvent(e, state) })).filter((x) => x.text).slice(0, 14);

  return (
    <aside className="inspector label" aria-label={`${name}, ${title}`}>
      <header>
        <span className="swatch" style={{ background: look.color }} aria-hidden="true" />
        <div className="who">
          <h2>{name}</h2>
          <p>{title}</p>
        </div>
        <button ref={closeBtn} className="iconbtn" onClick={onClose} aria-label="Close">
          <Icon name="close" size={16} />
        </button>
      </header>

      <div className="scroll">
        {gone && <p className="note">{name} no longer works here. This is what is on file.</p>}

        <dl className="facts">
          <div>
            <dt>Tier</dt>
            <dd>
              <span className="pips" data-tier={tier} aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              {tierWord(tier) || "Unknown"}
            </dd>
          </div>
          <div>
            <dt>Model</dt>
            <dd>{model || (tier ? `${tierWord(tier)} tier default` : "Unknown")}</dd>
          </div>
          <div>
            <dt>Reports to</dt>
            <dd>{manager ? nameOf(state, manager) : "Nobody"}</dd>
          </div>
          <div>
            <dt>Cost so far</dt>
            <dd>
              {a ? usd(a.costUsd) : "Unknown"}
              {a && a.turns > 0 && <small> in {a.turns} turn{a.turns === 1 ? "" : "s"}</small>}
            </dd>
          </div>
        </dl>

        {a && (
          <section className="now">
            <h3>Right now</h3>
            <p className={a.activity ? "" : "idle"}>
              {a.activity || "Idle"}
              {a.thinking && <span className="thinking" aria-label="thinking"><i /><i /><i /></span>}
            </p>
            <p className="sub">
              {placeName(state, a.location)}
              {a.tool && <> · using {a.tool}</>}
            </p>
            {a.traceUrl && (
              <a className="trace" href={a.traceUrl} target="_blank" rel="noreferrer">
                <Icon name="link" size={13} />
                Latest trace in Langfuse
              </a>
            )}
          </section>
        )}

        <PerformanceBlock perf={perf} state={perfState} />

        {perf?.mail && <MailBlock mail={perf.mail} state={state} onOpen={onOpen} />}

        <section>
          <h3>How it got here</h3>
          {versions.length === 0 && <p className="empty">{missing ? "The backend has no record of this agent." : "Loading the config history."}</p>}
          <ol className="versions">
            {versions.map((v, i) => {
              const prev = versions[i + 1];
              const t = v.snapshot?.tier as string | undefined, pt = prev?.snapshot?.tier as string | undefined;
              const move = t && pt && t !== pt ? (tierRank(t) > tierRank(pt) ? "up" : "down") : null;
              return (
                <li key={v.version}>
                  <span className="v">v{v.version}</span>
                  <div>
                    <p>
                      {move && <b className={`move ${move}`}>{move === "up" ? "Up" : "Down"} to {t}. </b>}
                      {v.reason || "No reason recorded."}
                    </p>
                    <p className="sub">
                      by {nameOf(state, v.changed_by)} · {clock(v.created_at)}
                    </p>
                  </div>
                </li>
              );
            })}
          </ol>
        </section>

        {changes.length > 0 && (
          <section>
            <h3>Changes tried, predicted against observed</h3>
            <ol className="changes">
              {changes.map((c) => (
                <ChangeRow key={c.attempt_id} c={c} state={state} />
              ))}
            </ol>
          </section>
        )}

        <section>
          <h3>Turns</h3>
          {turns.length === 0 && <p className="empty">No turns yet.</p>}
          <ol className="turns">
            {turns.map((t) => (
              <li key={t.id}>
                <span className="row-top">
                  <time>{clock(t.started_at)}</time>
                  <span className={`st st-${t.status === "ok" ? "approved" : "rejected"}`}>{t.status.replace(/_/g, " ")}</span>
                  <span className="turn-meta">
                    {t.trigger} · v{t.agent_version} · {t.tier} · {usd(t.cost_usd)}
                    {t.tool_errors > 0 && <> · {t.tool_errors} tool error{t.tool_errors === 1 ? "" : "s"}</>}
                  </span>
                  {t.trace_url ? (
                    <a className="trace small" href={t.trace_url} target="_blank" rel="noreferrer" aria-label={`Langfuse trace of turn ${t.id}`}>
                      <Icon name="link" size={12} />
                      Trace
                    </a>
                  ) : (
                    <span className="sub">no trace</span>
                  )}
                </span>
                {(t.summary || t.error) && <span className="turn-sum">{t.error ? `Error: ${t.error}` : t.summary}</span>}
              </li>
            ))}
          </ol>
        </section>

        <section>
          <h3>What it knows</h3>
          {detail && detail.memories.length === 0 && <p className="empty">Nothing written down yet.</p>}
          <ul className="memories">
            {(detail?.memories ?? []).slice(0, 12).map((m) => (
              <li key={m.id}>
                <span className="subject">{m.subject}</span>
                {m.content}
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h3>Cases</h3>
          {cases.length === 0 && <p className="empty">None of its own.</p>}
          <ul className="cases">
            {cases.map((c) => (
              <li key={c.id} className={isOpen(c) ? "" : "closed"}>
                <span className="status">{c.status.replace(/_/g, " ")}</span>
                <button className="t linkish plain" onClick={() => onOpen({ kind: "cases", caseId: c.id })}>
                  {c.title}
                </button>
                {c.amount != null && <span className="amt">{money(c.amount, c.currency)}</span>}
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h3>Lately</h3>
          {detail && recent.length === 0 && <p className="empty">Nothing yet.</p>}
          <ol className="recent">
            {recent.map(({ e, text }) => (
              <li key={e.id}>
                <time>{clock(e.ts)}</time>
                <span>{text}</span>
              </li>
            ))}
          </ol>
        </section>
      </div>

      <footer className="chat">
        <div className="thread" aria-live="polite">
          {messages.length === 0 && <p className="empty">Ask {name} what it is working on.</p>}
          {messages.slice(-30).map((m) => (
            <p key={m.id} className={m.from_id === "human" ? "me" : "them"}>
              {m.body}
            </p>
          ))}
          {waiting && (
            <p className="them pending">
              <span className="thinking" aria-label={`${name} is thinking`}><i /><i /><i /></span>
            </p>
          )}
          <div ref={chatEnd} />
        </div>
        {sendError && <p className="err">The message did not go through. Check the backend and send it again.</p>}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void send();
          }}
        >
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={gone ? "This agent is gone" : live ? `Write to ${name}` : "Chat works in live mode"}
            disabled={gone || !live}
            aria-label={`Message to ${name}`}
          />
          <button className="btn solid" type="submit" disabled={gone || !live || sending || !draft.trim()} aria-label="Send">
            <Icon name="send" size={15} />
          </button>
        </form>
      </footer>
    </aside>
  );
}

const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${Math.round(v * 100)}%`);
const num = (v: number | null | undefined, d = 2) => (v == null ? "n/a" : Math.abs(v) <= 1 ? v.toFixed(d) : String(Math.round(v * 100) / 100));
const word = (k: string) => k.replace(/_/g, " ");

function Score({ name, stat, delta }: { name: string; stat: ScoreStat; delta?: number | null }) {
  const m = stat.mean;
  const bounded = m != null && m >= 0 && m <= 1;
  return (
    <li className="score">
      <span className="score-name">{word(name)}</span>
      <span className="score-bar" aria-hidden="true">
        {bounded && <i style={{ width: `${m! * 100}%` }} className={m! < 0.6 ? "low" : ""} />}
      </span>
      <span className="score-val">
        {num(m)}
        {delta != null && delta !== 0 && <em className={delta > 0 ? "up" : "down"}>{delta > 0 ? "+" : ""}{num(delta)}</em>}
        <small> n={stat.n}</small>
      </span>
    </li>
  );
}

function PerformanceBlock({ perf, state }: { perf: Performance | null; state: "loading" | "ok" | "none" }) {
  if (!perf)
    return (
      <section>
        <h3>Performance</h3>
        <p className="empty">{state === "loading" ? "Reading the numbers from Langfuse." : "No performance data on this backend."}</p>
      </section>
    );
  const since = perf.since_last_review?.scores ?? {};
  const scores = Object.entries(perf.scores ?? {}).sort((a, b) => a[0].localeCompare(b[0]));
  return (
    <section>
      <h3>Performance, last 24 hours</h3>
      <dl className="mini">
        <div>
          <dt>Cost</dt>
          <dd>{usd(perf.cost_usd)}</dd>
        </div>
        <div>
          <dt>Turns</dt>
          <dd>{perf.turns}</dd>
        </div>
        <div>
          <dt>Per turn</dt>
          <dd>{usd(perf.cost_per_turn_usd)}</dd>
        </div>
        <div>
          <dt>Tool errors</dt>
          <dd>{pct(perf.tool_error_rate)}</dd>
        </div>
      </dl>
      {scores.length > 0 && (
        <ul className="scores">
          {scores.map(([k, v]) => (
            <Score key={k} name={k} stat={v} delta={since[k]?.delta} />
          ))}
        </ul>
      )}
      {perf.since_last_review && (
        <p className="sub">
          Change since the last review ({clock(perf.since_last_review.reviewed_at)}) shown beside each score. {perf.since_last_review.decision}
        </p>
      )}
      {perf.langfuse && !perf.langfuse.enabled && <p className="sub">Langfuse is off on this backend, so scores may be missing.</p>}
    </section>
  );
}

function MailBlock({ mail, state, onOpen }: { mail: NonNullable<Performance["mail"]>; state: WorldState; onOpen: Open }) {
  const a = mail.as_author;
  return (
    <section>
      <h3>Mail</h3>
      <p className="autonomy">
        <span className={`st st-${mail.autonomy === "review" ? "pending" : "approved"}`}>{word(mail.autonomy)}</span>
        {mail.reviewer ? <> reviewed by {mail.reviewer === "human" ? "you" : nameOf(state, mail.reviewer)}</> : null}
        {mail.source && <span className="sub"> · {mail.source}</span>}
      </p>
      {a && a.drafts > 0 && (
        <dl className="mini">
          <div>
            <dt>Drafts</dt>
            <dd>{a.drafts}</dd>
          </div>
          <div>
            <dt>Approved</dt>
            <dd>{pct(a.approval_rate)}</dd>
          </div>
          <div>
            <dt>Rejected</dt>
            <dd>{a.rejected}</dd>
          </div>
          <div>
            <dt>Sent</dt>
            <dd>{a.emails_sent}</dd>
          </div>
        </dl>
      )}
      {a?.recent_rejections && a.recent_rejections.length > 0 && (
        <ul className="rejections">
          {a.recent_rejections.map((r) => (
            <li key={r.draft_id}>
              <button className="linkish plain" onClick={() => onOpen({ kind: "mail", draftId: r.draft_id })}>
                {r.subject}
              </button>
              <span>{r.note}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ChangeRow({ c, state }: { c: ChangeAttempt; state: WorldState }) {
  const o = c.observed ?? {};
  const scoreRows = Object.entries(o.scores ?? {});
  const fields = Object.keys(c.changes ?? {}).map(word).join(", ");
  const tier = Array.isArray(c.changes?.tier) ? `${c.changes.tier[0]} to ${c.changes.tier[1]}` : "";
  return (
    <li>
      <p className="row-top">
        <span className="v">v{c.versions?.join(" to v")}</span>
        <time>{clock(c.at)}</time>
        <span className="sub">by {nameOf(state, c.by)}</span>
      </p>
      <p>
        <b>{tier ? `Tier ${tier}` : `Changed ${fields || c.kind}`}.</b> {c.reason}
      </p>
      <div className="pvo">
        <div>
          <h4>Predicted</h4>
          <p>{c.predicted?.effect || "Nothing stated."}</p>
          {c.predicted?.metric && (
            <p className="sub">
              {word(c.predicted.metric)} {c.predicted.direction ?? ""}
            </p>
          )}
        </div>
        <div>
          <h4>Observed{o.turns != null ? ` over ${o.turns} turns` : ""}</h4>
          {o.turns === 0 || o.turns == null ? (
            <p className="sub">No turns since the change yet.</p>
          ) : (
            <ul className="obs">
              {o.cost_per_turn_usd && (
                <li>
                  cost per turn {o.cost_per_turn_usd.before != null ? usd(o.cost_per_turn_usd.before) : "n/a"} to {o.cost_per_turn_usd.after != null ? usd(o.cost_per_turn_usd.after) : "n/a"}
                </li>
              )}
              {o.tool_error_rate && (
                <li>
                  tool errors {pct(o.tool_error_rate.before)} to {pct(o.tool_error_rate.after)}
                </li>
              )}
              {scoreRows.map(([k, v]) => (
                <li key={k}>
                  {word(k)} {num(v.before?.mean)} to {num(v.after?.mean)}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </li>
  );
}
