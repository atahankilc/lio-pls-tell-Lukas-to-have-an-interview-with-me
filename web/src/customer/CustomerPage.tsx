/* The customer's page: what their Head of Procurement opens. No 3D, no internals:
   what is at stake, what waits for them, what we found and on what evidence, what we are
   working on, and how much of their data we have read. Everything comes from the live API. */
import { useEffect, useMemo, useState } from "react";
import { api, type AgentPublic, type ApprovalRow, type CaseRow, type Coverage, type MailMessage, type MailThread, type Objective } from "../api";

interface Data {
  name: string;
  cases: CaseRow[];
  approvals: ApprovalRow[];
  objectives: Objective[];
  threads: MailThread[];
  agents: AgentPublic[];
  coverage: Coverage | null;
}

const isOpen = (status: string) => !/resolv|done|closed|drop/.test(status);
const isResolved = (status: string) => /resolv|done|closed/.test(status);

function amount(n: number, currency: string | null): string {
  return `${currency ? currency + " " : ""}${n.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

function totals(cases: CaseRow[]): [string, number][] {
  const t: Record<string, number> = {};
  for (const c of cases) if (c.value_amount != null) t[c.value_currency || ""] = (t[c.value_currency || ""] || 0) + c.value_amount;
  return Object.entries(t).sort((a, b) => b[1] - a[1]);
}

function day(ts: string | null | undefined): string {
  if (!ts) return "";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

const words = (s: string) => s.toLowerCase().split(/[^a-zà-ž0-9]+/i).filter((w) => w.length > 2);

function Conversation({ thread }: { thread: MailThread }) {
  const [messages, setMessages] = useState<MailMessage[] | null>(null);
  const [all, setAll] = useState(false);
  useEffect(() => {
    let live = true;
    api.mailThread(thread.id).then(
      (t) => live && setMessages(((t as unknown as { messages: MailMessage[] }).messages || []).slice().reverse()),
      () => live && setMessages([]),
    );
    return () => {
      live = false;
    };
  }, [thread.id]);
  const shown = all ? messages : messages?.slice(0, 2);
  return (
    <div className="cust-thread">
      <p className="cust-thread-head">
        <b>{thread.subject}</b>
        <span>
          with {thread.counterpart_name || "your team"} · {thread.messages} message{Number(thread.messages) === 1 ? "" : "s"}
        </span>
      </p>
      {messages === null ? (
        <p className="cust-muted">Loading…</p>
      ) : (
        <ol className="cust-messages">
          {shown!.map((m) => (
            <li key={m.id} className={m.direction === "in" ? "in" : "out"}>
              <p className="cust-msg-meta">
                {m.direction === "in" ? thread.counterpart_name || "You" : "Atem"} · {day(m.at)}
              </p>
              <p className="cust-msg-text">{m.text.length > 700 ? m.text.slice(0, 700).trimEnd() + "…" : m.text}</p>
            </li>
          ))}
          {messages.length > 2 && (
            <li className="cust-more">
              <button onClick={() => setAll((v) => !v)}>{all ? "Show only the latest" : `Show all ${messages.length} messages`}</button>
            </li>
          )}
        </ol>
      )}
    </div>
  );
}

function Finding({ c, threads, agents }: { c: CaseRow; threads: MailThread[]; agents: AgentPublic[] }) {
  const owner = agents.find((a) => a.id === c.owner_agent_id);
  const [open, setOpen] = useState(false);
  const evidence = c.evidence ?? [];
  return (
    <article className={`cust-finding${isOpen(c.status) ? "" : " closed"}`}>
      <header>
        <div>
          <p className="cust-kicker">
            Finding {c.id} · {c.type.replace(/_/g, " ")}
          </p>
          <h3>{c.title}</h3>
        </div>
        <div className="cust-value">
          {c.value_amount != null ? amount(c.value_amount, c.value_currency) : <span className="cust-muted">No amount</span>}
          <span className={`cust-status s-${c.status}`}>{c.status.replace(/_/g, " ")}</span>
        </div>
      </header>
      {c.summary && <p className="cust-claim">{c.summary}</p>}
      <p className="cust-owner">
        Handled by {owner ? `${owner.name}, ${owner.title || owner.role}` : "the team"} · opened {day(c.created_at)} · updated {day(c.updated_at)}
      </p>
      <div className="cust-actions">
        <button className="cust-link" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "Hide the evidence and the conversation" : `Evidence (${evidence.length}) and conversation (${threads.length})`}
        </button>
        <a className="cust-link" href={`/?story=${c.id}`}>
          See how we found this
        </a>
      </div>
      {open && (
        <div className="cust-detail">
          {evidence.length > 0 && (
            <section>
              <h4>Evidence</h4>
              <ol className="cust-evidence">
                {evidence.map((e, i) => (
                  <li key={i}>
                    {e.quote && <q>{e.quote}</q>}
                    {e.source && <span className="cust-source">{e.source}</span>}
                  </li>
                ))}
              </ol>
            </section>
          )}
          <section>
            <h4>Conversation so far</h4>
            {threads.length ? threads.map((t) => <Conversation key={t.id} thread={t} />) : <p className="cust-muted">No mail on this finding yet.</p>}
          </section>
        </div>
      )}
    </article>
  );
}

export function CustomerPage({ customerId }: { customerId: string }) {
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    document.body.classList.add("customer-page");
    let live = true;
    Promise.all([
      api.world(),
      api.cases(),
      api.approvals().catch(() => []),
      api.objectives(true).catch(() => []),
      api.mailThreads().catch(() => []),
      api.agents().catch(() => []),
      api.coverage(customerId).catch(() => null),
    ]).then(
      ([world, cases, approvals, objectives, threads, agents, coverage]) => {
        if (!live) return;
        const name = world.customers.find((c) => c.id === customerId)?.name || customerId;
        setData({
          name,
          cases: cases.filter((c) => c.customer_id === customerId),
          approvals: approvals.filter((a) => a.status === "pending"),
          objectives: objectives.filter((o) => o.customer_id === customerId),
          threads: threads.filter((t) => t.customer_id === customerId),
          agents,
          coverage,
        });
        document.title = `${name} · findings`;
      },
      () => live && setFailed(true),
    );
    return () => {
      live = false;
      document.body.classList.remove("customer-page");
    };
  }, [customerId]);

  const view = useMemo(() => {
    if (!data) return null;
    const open = data.cases.filter((c) => isOpen(c.status)).sort((a, b) => (b.value_amount ?? -1) - (a.value_amount ?? -1));
    const closed = data.cases.filter((c) => !isOpen(c.status));
    // the customer's own people are the ones we write to on their side
    const people = [...new Set(data.threads.filter((t) => t.kind === "customer" && t.counterpart_name).map((t) => t.counterpart_name))];
    const names = people.map((p) => ({ full: p, parts: words(p) }));
    const mentions = (text: string | null) => {
      const w = new Set(words(text || ""));
      return names.filter((n) => n.parts.some((x) => w.has(x))).map((n) => n.full);
    };
    const waiting: { what: string; who: string; caseId: number | null }[] = [];
    for (const a of data.approvals) waiting.push({ what: a.question, who: a.approver === "human" ? "your approval" : a.approver, caseId: a.case_id });
    for (const c of open) if (/waiting_(customer|approval)/.test(c.status)) waiting.push({ what: c.title, who: "your answer", caseId: c.id });
    for (const o of data.objectives)
      if (o.status !== "done" && o.status !== "dropped" && o.waiting_for) {
        const who = mentions(o.waiting_for);
        if (who.length) waiting.push({ what: o.waiting_for, who: who.join(", "), caseId: o.case_ids?.[0] ?? null });
      }
    return {
      open,
      closed,
      stake: totals(open),
      recovered: totals(closed.filter((c) => isResolved(c.status))),
      resolvedCount: closed.filter((c) => isResolved(c.status)).length,
      droppedCount: closed.length - closed.filter((c) => isResolved(c.status)).length,
      waiting,
      byCase: (id: number) => data.threads.filter((t) => t.case_id === id),
      goals: data.objectives.filter((o) => o.status !== "done" && o.status !== "dropped"),
    };
  }, [data]);

  if (failed) return <main className="cust"><p className="cust-muted">The findings could not be loaded. Is the service running?</p></main>;
  if (!data || !view) return <main className="cust"><p className="cust-muted">Loading your findings…</p></main>;
  const agentName = (id: string | null) => data.agents.find((a) => a.id === id)?.name || "the team";
  const cov = data.coverage;

  return (
    <main className="cust">
      <header className="cust-top">
        <div>
          <p className="cust-kicker">Procurement findings for</p>
          <h1>{data.name}</h1>
        </div>
        <a className="cust-link" href="/">
          Inside the team
        </a>
      </header>

      <section className="cust-summary" aria-label="Summary">
        <div className="cust-tile">
          <h2>At stake in open findings</h2>
          {view.stake.length ? (
            <ul className="cust-money">
              {view.stake.map(([cur, n]) => (
                <li key={cur}>
                  <b>{n.toLocaleString("en-US", { maximumFractionDigits: 0 })}</b> {cur}
                </li>
              ))}
            </ul>
          ) : (
            <p className="cust-muted">No open findings with an amount.</p>
          )}
          <p className="cust-note">
            {view.open.length} open finding{view.open.length === 1 ? "" : "s"}. Each currency is totalled on its own.
          </p>
        </div>
        <div className="cust-tile">
          <h2>Settled so far</h2>
          {view.recovered.length ? (
            <ul className="cust-money small">
              {view.recovered.map(([cur, n]) => (
                <li key={cur}>
                  <b>{n.toLocaleString("en-US", { maximumFractionDigits: 0 })}</b> {cur}
                </li>
              ))}
            </ul>
          ) : (
            <p className="cust-big-zero">Nothing settled yet</p>
          )}
          <p className="cust-note">
            {view.resolvedCount} resolved · {view.droppedCount} set aside after checking
          </p>
        </div>
        <div className={`cust-tile${view.waiting.length ? " ask" : ""}`}>
          <h2>Decisions waiting for you</h2>
          <p className="cust-count">{view.waiting.length}</p>
          <p className="cust-note">{view.waiting.length ? "Listed below, oldest first." : "Nothing is waiting on your side."}</p>
        </div>
      </section>

      {view.waiting.length > 0 && (
        <section className="cust-section">
          <h2>Waiting for you</h2>
          <ul className="cust-waiting">
            {view.waiting.map((w, i) => (
              <li key={i}>
                <p>{w.what}</p>
                <span>
                  Needs {w.who}
                  {w.caseId != null && <> · finding {w.caseId}</>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="cust-section">
        <h2>What we found</h2>
        {view.open.map((c) => (
          <Finding key={c.id} c={c} threads={view.byCase(c.id)} agents={data.agents} />
        ))}
        {view.closed.length > 0 && (
          <details className="cust-closed">
            <summary>
              {view.closed.length} closed finding{view.closed.length === 1 ? "" : "s"}
            </summary>
            {view.closed.map((c) => (
              <Finding key={c.id} c={c} threads={view.byCase(c.id)} agents={data.agents} />
            ))}
          </details>
        )}
      </section>

      <section className="cust-section">
        <h2>What the team is working on for you</h2>
        {view.goals.length ? (
          <ul className="cust-goals">
            {view.goals.map((o) => (
              <li key={o.id}>
                <p className="cust-goal-title">{o.title}</p>
                <p className="cust-goal-meta">
                  {agentName(o.owner)} · {o.status}
                </p>
                {o.next_step && (
                  <p>
                    <b>Next:</b> {o.next_step}
                  </p>
                )}
                {o.waiting_for && (
                  <p className="cust-goal-wait">
                    <b>Waiting for:</b> {o.waiting_for}
                  </p>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="cust-muted">No objectives set yet.</p>
        )}
      </section>

      {cov && (
        <section className="cust-section">
          <h2>Your data</h2>
          <p className="cust-coverage">
            We have read <b>{cov.totals.opened}</b> of your <b>{cov.totals.files}</b> files ({Math.round(cov.totals.understood * 100)}%)
            {cov.last_drop?.at || cov.last_sync ? <>; last data received {day(cov.last_drop?.at || cov.last_sync)}</> : null}.
          </p>
          <div className="cust-bar" aria-hidden="true">
            <i style={{ width: `${Math.round(cov.totals.understood * 100)}%` }} />
          </div>
          <ul className="cust-folders">
            {[...cov.places, ...cov.folders].map((f) => (
              <li key={f.id}>
                <span>{"name" in f && f.name ? f.name : f.id}</span>
                <span>
                  {f.opened} / {f.files}
                </span>
              </li>
            ))}
          </ul>
          <p className="cust-note">
            The team also keeps {cov.knowledge.kb_entries} entries in its knowledge base and {cov.knowledge.agent_memories} working notes.
          </p>
        </section>
      )}

      <footer className="cust-foot">
        <p>
          <b>Atem</b> · atem-lab.com
        </p>
        <p>This work is done by a team of AI agents at Atem. Every finding links to the evidence it rests on.</p>
      </footer>
    </main>
  );
}
