/* The side panel for one agent: who it is, what it is doing, how it got here,
   what it knows, what it costs, and a line to talk to it. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type AgentDetail, type MessageRow } from "../api";
import { director } from "../director";
import { resolveLook } from "../scene/character";
import { isOpen, money, nameOf, tierRank, tierWord, type WorldState } from "../state";
import { Icon } from "./Icon";
import { clock, describeEvent, placeName, usd } from "./describe";

function concerns(id: string, e: { agent_id: string | null; payload: Record<string, any> }): boolean {
  const p = e.payload || {};
  return e.agent_id === id || p.to === id || p.from === id || p.subject_agent === id || p.agent?.id === id;
}

export function Inspector({ id, state, live, onClose }: { id: string; state: WorldState; live: boolean; onClose: () => void }) {
  const a = state.agents[id];
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [messages, setMessages] = useState<MessageRow[]>([]);
  const [missing, setMissing] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState(false);
  const [waiting, setWaiting] = useState(false);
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
                <span className="t">{c.title}</span>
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
