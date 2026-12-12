/* Human in the loop (D-054): what waits for a person on the customer's side, case by case.
   A held mail (passed every check, waits to be sent, edited or stopped), a decision request (options,
   recommendation, evidence), a stuck case (a line from the person unblocks it). Each card carries the
   context to decide it without opening anything else; it is shown in the case sheet next to the flow.
   Edits and reasons are labels the team learns from; the panel lists what it learned and what it may
   send alone. Everything comes from /api/runtime/needs-you, /autonomy and /lessons. */
import { useCallback, useState } from "react";
import {
  api,
  type AutonomyGrant,
  type AutonomyPolicy,
  type TrustOption,
  type EditReason,
  type Lesson,
  type NeedsYouDecision,
  type NeedsYouDraft,
  type NeedsYouItem,
  type NeedsYouStuck,
  type NeedsYouSummary,
} from "../api";
import { Icon } from "./Icon";
import { Shell, useLive, type Open } from "./Panels";
import "./yourturn.css";

export const NEEDS_YOU_EVENTS = (t: string) =>
  t.startsWith("email.draft") || t.startsWith("approval.") || t.startsWith("case.") || t === "policy.updated" || t === "knowledge.updated";

export const INTENT_LABEL: Record<string, string> = {
  status_request: "Asks a supplier for a status",
  info_request: "Asks a supplier for information",
  question: "Asks your staff a question",
  decision_request: "Asks your staff for a decision",
  commitment: "Tells a supplier what was decided",
  reply: "Replies in a thread",
};
const REASONS: { key: EditReason; label: string }[] = [
  { key: "wrong_facts", label: "A fact is wrong" },
  { key: "wrong_person", label: "Wrong person" },
  { key: "commits_too_much", label: "Commits too much" },
  { key: "tone", label: "Tone" },
  { key: "not_needed", label: "Not needed" },
  { key: "polish", label: "Wording only" },
  { key: "other", label: "Other" },
];
const words = (s: string) => (s || "").replace(/_/g, " ");

function due(ts: string | null): string {
  if (!ts) return "";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

/** The live list of what waits for a person. */
export function useNeedsYou(): NeedsYouSummary | null {
  const [data, setData] = useState<NeedsYouSummary | null>(null);
  const load = useCallback((signal: AbortSignal) => {
    api.needsYou(signal).then(
      (d) => !signal.aborted && setData(d),
      () => {},
    );
  }, []);
  useLive(load, NEEDS_YOU_EVENTS);
  return data;
}

export function itemTitle(i: NeedsYouItem): string {
  if (i.kind === "draft") return `Mail to ${i.to_name || i.to}: ${i.subject}`;
  if (i.kind === "decision") return i.topic || "A decision";
  return `${i.author.name || "The owner"} is stuck`;
}
export function itemKind(i: NeedsYouItem): string {
  if (i.kind === "draft") return "Mail to approve";
  if (i.kind === "decision") return i.channel === "app" ? "Decision for you" : `Asked ${i.decider} by mail`;
  return "Needs a hint";
}

/* ---------------- the cards ---------------- */

export function TurnCard({ item, onDone }: { item: NeedsYouItem; onDone?: (msg: string) => void }) {
  if (item.kind === "draft") return <DraftCard d={item} onDone={onDone} />;
  if (item.kind === "decision") return <DecisionCard a={item} onDone={onDone} />;
  return <StuckCard c={item} onDone={onDone} />;
}

function DraftCard({ d, onDone }: { d: NeedsYouDraft; onDone?: (msg: string) => void }) {
  const [subject, setSubject] = useState(d.subject);
  const [body, setBody] = useState(d.body);
  const [reason, setReason] = useState<EditReason | "">("");
  const [note, setNote] = useState("");
  const [stopping, setStopping] = useState(false);
  const [trust, setTrust] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const edited = body.trim() !== d.body.trim() || (d.op !== "reply" && subject.trim() !== d.subject.trim());
  const needReason = edited || stopping;
  const failed = d.checks.filter((c) => !c.ok);

  const act = async (approve: boolean) => {
    if ((approve && edited && !reason) || (!approve && !reason)) {
      setErr(approve ? "Say what you changed, so the team learns the right thing." : "Say why it should not go.");
      return;
    }
    setBusy(true);
    setErr("");
    try {
      await api.decideDraft(d.id, approve ? "approved" : "rejected", note, approve && edited ? { subject, body, reason } : { reason });
      const msg = approve ? await grantPicked(d.trust, trust, d.customer_id, `after draft #${d.id}`) : "";
      if (msg) {
        onDone?.(`Sent. ${msg}`);
        return;
      }
      onDone?.(
        approve
          ? edited
            ? "Sent with your changes. The team keeps your version and learns the rule behind it."
            : "Approved and sent."
          : "Stopped; nothing was sent. The writer is told why.",
      );
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <article className="yt-card yt-draft">
      <p className="yt-kind">
        <Icon name="mail" size={15} /> Mail waiting for your OK
      </p>
      <h3>{INTENT_LABEL[d.intent] ?? words(d.intent)}</h3>
      <p className="yt-meta">
        {d.author.name} ({d.author.title}) wrote it to <b>{d.to_name || d.to}</b>
        {d.to_kind ? `, ${d.to_kind === "customer" ? "your staff" : d.to_kind}` : ""}
        {d.op === "reply" ? ", as a reply in its thread" : ", as a new thread"}.
      </p>
      {d.why && (
        <details className="yt-why" open>
          <summary>Why {d.author.name} wrote it</summary>
          <p>{d.why}</p>
        </details>
      )}
      <ul className="yt-checks" aria-label="Checks it passed">
        {d.checks.length === 0 && <li className="none">No check record (sent under an older rule)</li>}
        {d.checks.map((c) => (
          <li key={c.name} className={c.ok ? "ok" : "bad"} title={c.note}>
            <Icon name={c.ok ? "check" : "stop"} size={12} />
            {c.name}
          </li>
        ))}
      </ul>
      {failed.length > 0 && <p className="err">Some checks did not pass; read it closely.</p>}

      <label className="yt-field">
        <span>Subject</span>
        <input value={subject} onChange={(e) => setSubject(e.target.value)} disabled={busy || d.op === "reply"} />
      </label>
      <label className="yt-field">
        <span>Text{edited && <em> · edited by you</em>}</span>
        <textarea value={body} onChange={(e) => setBody(e.target.value)} disabled={busy} rows={Math.min(18, Math.max(6, body.split("\n").length + 1))} />
      </label>
      <p className="yt-sig">The signature is added when it goes out.</p>

      {needReason && (
        <fieldset className="yt-reasons">
          <legend>{stopping ? "Why should it not go?" : "What did you change?"}</legend>
          <div>
            {REASONS.filter((r) => !(stopping && r.key === "polish")).map((r) => (
              <button key={r.key} type="button" className={reason === r.key ? "on" : ""} onClick={() => setReason(r.key)} aria-pressed={reason === r.key}>
                {r.label}
              </button>
            ))}
          </div>
          <input placeholder="A line for the team (optional): what should they do next time?" value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
        </fieldset>
      )}
      {!stopping && <TrustChips options={d.trust} picked={trust} setPicked={setTrust} />}
      {err && <p className="err">{err}</p>}
      <div className="row yt-actions">
        {!stopping ? (
          <>
            <button className="btn solid" onClick={() => act(true)} disabled={busy}>
              <Icon name="send" />
              {edited ? "Send my version" : "Approve and send"}
            </button>
            {edited && (
              <button className="btn" onClick={() => (setBody(d.body), setSubject(d.subject), setReason(""))} disabled={busy}>
                Undo my edits
              </button>
            )}
            <button className="btn" onClick={() => (setStopping(true), setReason(""))} disabled={busy}>
              Don't send
            </button>
          </>
        ) : (
          <>
            <button className="btn signal" onClick={() => act(false)} disabled={busy}>
              <Icon name="stop" />
              Stop this mail
            </button>
            <button className="btn" onClick={() => (setStopping(false), setReason(""))} disabled={busy}>
              Back
            </button>
          </>
        )}
      </div>
    </article>
  );
}

/** "Stop asking me" chips under a draft or a decision (D-055, D-057). */
function TrustChips({ options, picked, setPicked }: { options: TrustOption[]; picked: Set<string>; setPicked: (f: (s: Set<string>) => Set<string>) => void }) {
  if (!options.length) return null;
  return (
    <fieldset className="yt-trust">
      <legend>After this one, stop asking me for</legend>
      <div>
        {options.map((o) => {
          const k = `${o.scope}:${o.key}`;
          const on = picked.has(k);
          return (
            <button
              key={k}
              type="button"
              className={on ? "on" : ""}
              aria-pressed={on}
              title={trustTitle(o)}
              onClick={() =>
                setPicked((s) => {
                  const n = new Set(s);
                  if (on) n.delete(k);
                  else n.add(k);
                  return n;
                })
              }
            >
              {o.label}
              {o.record && o.record.reviewed > 0 && <small> · {o.record.approved}/{o.record.reviewed} unchanged</small>}
            </button>
          );
        })}
      </div>
      <p>Mail goes out after the checks and the agents decide on their own recommendation. Price offers still wait. Mail already waiting there goes now. You can take it back in “For you”.</p>
    </fieldset>
  );
}

async function grantPicked(options: TrustOption[], picked: Set<string>, customerId: string | null, reason: string): Promise<string> {
  const granted = options.filter((o) => picked.has(`${o.scope}:${o.key}`));
  let released = 0;
  for (const o of granted) {
    const g = await api.grant({ scope: o.scope, key: o.key, customer_id: customerId, label: o.label, reason });
    released += g.releasing?.length ?? 0;
  }
  if (!granted.length) return "";
  const rest = released ? ` ${released} waiting mail${released === 1 ? " goes" : "s go"} out now, after the checks again.` : "";
  return `From now on nobody asks you for ${granted.map((o) => o.label).join(", ")}.${rest}`;
}

function trustTitle(o: TrustOption): string {
  const r = o.record;
  const rec = r && r.reviewed ? ` So far: ${r.approved} sent unchanged, ${r.edited} edited, ${r.rejected} stopped.` : "";
  return `From now on, for ${o.label}: mail goes out after the checks and the agents decide on their own, without waiting for you.${rec}`;
}

const SCOPE_LABEL: Record<string, string> = { case: "Case", supplier: "Supplier", person: "Person", agent: "Agent", customer: "Customer" };

/** On the case sheet: let the agents send on this case without asking, or take it back (D-055). */
export function CaseTrust({ caseId, customerId }: { caseId: number; customerId?: string | null }) {
  const [grant, setGrant] = useState<AutonomyGrant | null | undefined>(undefined);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.grants(signal, caseId).then((g) => !signal.aborted && setGrant(g[0] ?? null), () => {});
    },
    [caseId],
  );
  useLive(load, (t) => t.startsWith("autonomy."));
  if (grant === undefined) return null;
  return grant ? (
    <button className="btn" onClick={() => api.revokeGrant(grant.id).then(() => setGrant(null))} title="On this case mail goes out after the checks and the agents decide on their own. Click to be asked again.">
      <Icon name="check" />
      Sends without asking · ask me again
    </button>
  ) : (
    <button
      className="btn"
      onClick={() => api.grant({ scope: "case", key: String(caseId), customer_id: customerId, label: `case #${caseId}` }).then(setGrant)}
      title="Let the agents send mail after the checks and decide on their own on this case. Waiting mail goes now. Price offers still wait."
    >
      <Icon name="manage" />
      Stop asking me on this case
    </button>
  );
}

function DecisionCard({ a, onDone }: { a: NeedsYouDecision; onDone?: (msg: string) => void }) {
  const [pick, setPick] = useState<string>("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [trust, setTrust] = useState<Set<string>>(new Set());
  const run = async (fn: () => Promise<unknown>, msg: string, withTrust = false) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      const more = withTrust ? await grantPicked(a.trust ?? [], trust, a.customer_id ?? null, `after decision #${a.id}`) : "";
      onDone?.(more ? `${msg} ${more}` : msg);
    } catch (e) {
      setErr((e as Error).message);
      setBusy(false);
    }
  };
  const chosen = a.options.find((o) => o.key === pick);
  return (
    <article className="yt-card yt-decision">
      <p className="yt-kind">
        <Icon name="decide" size={15} /> {a.channel === "app" ? "Decision for you" : `Asked ${a.decider} by mail`}
        {a.due_at && <span className="yt-due"> · due {due(a.due_at)}</span>}
      </p>
      <h3>{a.topic}</h3>
      {a.why_now && <p className="yt-lead">{a.why_now}</p>}
      <p className="yt-meta">
        {a.author.name} asks.{" "}
        {a.channel === "app" ? (
          <>
            By your company's rules <b>{a.decider}</b> decides this ({a.basis}). You can decide it here, or send it to them by mail.
          </>
        ) : (
          <>
            The request went to <b>{a.decider}</b> by mail{a.queued ? " (in their next list)" : ""}. If you decide here, it counts as their answer.
          </>
        )}
      </p>
      <ol className="yt-options" aria-label="Options">
        {a.options.map((o) => (
          <li key={o.key}>
            <button className={`${pick === o.key ? "on" : ""}${o.key === a.recommended ? " rec" : ""}`} onClick={() => setPick(o.key)} aria-pressed={pick === o.key} disabled={busy}>
              <b className="k">{o.key}</b>
              <span className="a">
                {o.action}
                {o.key === a.recommended && <em className="yt-rec">Recommended by {a.author.name}</em>}
              </span>
              <span className="e">{o.effect}</span>
              {o.resolution && <span className="r">Ends the case as: {words(o.resolution)}</span>}
            </button>
          </li>
        ))}
      </ol>
      {a.after_reply && (
        <p className="yt-meta">
          <b>After your answer:</b> {a.after_reply}
        </p>
      )}
      {a.evidence.length > 0 && (
        <details className="yt-why">
          <summary>Evidence ({a.evidence.length})</summary>
          <ul className="yt-ev">
            {a.evidence.map((e, i) => (
              <li key={i}>
                <q>{e.quote}</q> <cite>{e.source}</cite>
              </li>
            ))}
          </ul>
        </details>
      )}
      <TrustChips options={a.trust ?? []} picked={trust} setPicked={setTrust} />
      <input className="yt-note" placeholder="A note with your decision (optional)" value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
      {err && <p className="err">{err}</p>}
      <div className="row yt-actions">
        <button
          className="btn solid"
          disabled={!chosen || busy}
          onClick={() => chosen && run(() => api.decideOption(a.id, chosen.key, note), `Decided: ${chosen.key}. ${a.author.name} carries it out now.`, true)}
        >
          <Icon name="check" />
          {chosen ? `Decide ${chosen.key}` : "Pick an option"}
        </button>
        {a.channel === "app" && (
          <button className="btn" disabled={busy} onClick={() => run(() => api.forwardDecision(a.id), `Sent to ${a.decider} by mail. Their reply is recorded on the case.`)}>
            <Icon name="mail" />
            Ask {a.decider} by mail
          </button>
        )}
      </div>
    </article>
  );
}

function StuckCard({ c, onDone }: { c: NeedsYouStuck; onDone?: (msg: string) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  return (
    <article className="yt-card yt-stuck">
      <p className="yt-kind">
        <Icon name="alert" size={15} /> Needs a hint
      </p>
      <h3>{c.author.name} has looked at this case {c.wakes} times without moving it</h3>
      {c.next_action && (
        <p className="yt-meta">
          <b>Trying to:</b> {c.next_action}
        </p>
      )}
      {c.summary && <p className="yt-lead">{c.summary}</p>}
      <textarea rows={3} placeholder="What do you know that the team does not? (a phone call, a fact, who to ask, or to drop it)" value={text} onChange={(e) => setText(e.target.value)} disabled={busy} />
      {err && <p className="err">{err}</p>}
      <div className="row yt-actions">
        <button
          className="btn solid"
          disabled={!text.trim() || busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api.hintCase(c.case_id!, text);
              onDone?.(`${c.author.name} has your note and works on it now.`);
            } catch (e) {
              setErr((e as Error).message);
              setBusy(false);
            }
          }}
        >
          <Icon name="talk" />
          Send to {c.author.name}
        </button>
      </div>
    </article>
  );
}

/* ---------------- on the world: a short list by case ---------------- */

export function NeedsYouOverlay({ data, onOpen }: { data: NeedsYouSummary | null; onOpen: Open }) {
  if (!data || data.total === 0) return null;
  const shown = data.cases.slice(0, 4);
  const more = data.cases.length - shown.length;
  return (
    <section className="label approvals needs-you" aria-label="What waits for you">
      <h2>
        <span className="pulse" aria-hidden="true" />
        Waiting for you · {data.total}
      </h2>
      {shown.map((c) => (
        <article key={c.case_id}>
          <button className="ny-row" onClick={() => onOpen({ kind: "story", caseId: c.case_id })}>
            <span className="q">
              Case {c.case_id}: {c.title}
            </span>
            <span className="who">{countLine(c)}</span>
          </button>
        </article>
      ))}
      {more > 0 && (
        <article>
          <button className="linkish" onClick={() => onOpen({ kind: "inbox" })}>
            {more} more case{more > 1 ? "s" : ""}
          </button>
        </article>
      )}
    </section>
  );
}

export function countLine(c: { draft: number; decision: number; stuck: number }): string {
  const parts = [];
  if (c.decision) parts.push(`${c.decision} decision${c.decision > 1 ? "s" : ""}`);
  if (c.draft) parts.push(`${c.draft} mail${c.draft > 1 ? "s" : ""} to approve`);
  if (c.stuck) parts.push("needs a hint");
  return parts.join(" · ");
}

/* ---------------- the side panel: by case, what the team may do alone, what it learned ---------------- */

export function NeedsYouPanel({ onOpen, onClose }: { onOpen: Open; onClose: () => void }) {
  const data = useNeedsYou();
  const [policies, setPolicies] = useState<AutonomyPolicy[] | null>(null);
  const [lessons, setLessons] = useState<Lesson[] | null>(null);
  const [grants, setGrants] = useState<AutonomyGrant[] | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback((signal: AbortSignal) => {
    api.autonomy(signal).then((p) => !signal.aborted && setPolicies(p), () => {});
    api.lessons(signal).then((l) => !signal.aborted && setLessons(l), () => {});
    api.grants(signal).then((g) => !signal.aborted && setGrants(g), () => {});
  }, []);
  useLive(load, (t) => t === "policy.updated" || t === "knowledge.updated" || t === "email.draft_decided" || t.startsWith("autonomy."));

  const groups = new Map<number, NeedsYouItem[]>();
  for (const i of data?.items ?? []) {
    if (i.case_id == null) continue;
    groups.set(i.case_id, [...(groups.get(i.case_id) ?? []), i]);
  }

  const toggle = async (p: AutonomyPolicy) => {
    setErr("");
    try {
      await api.setAutonomy(p.intent, !p.hold);
      setPolicies((ps) => ps?.map((x) => (x.intent === p.intent ? { ...x, hold: !p.hold, set_by: "human" } : x)) ?? null);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <Shell title="Waiting for you" sub={data ? `${data.total} item${data.total === 1 ? "" : "s"} in ${groups.size} case${groups.size === 1 ? "" : "s"}` : "Loading"} onClose={onClose}>
      <div className="ny-body">
      {data && data.total === 0 && <p className="empty">Nothing waits for you. Mail of the kinds below that you want to see first will show up here, by case.</p>}
      <ol className="ny-cases">
        {[...groups.entries()].map(([cid, items]) => (
          <li key={cid}>
            <button className="ny-case" onClick={() => onOpen({ kind: "story", caseId: cid })}>
              <span className="case-id">Case {cid}</span>
              <span className="case-title">{items[0].case_title}</span>
            </button>
            <ul>
              {items.map((i) => (
                <li key={i.key}>
                  <button className="linkish plain" onClick={() => onOpen({ kind: "story", caseId: cid })}>
                    <b>{itemKind(i)}</b> · {itemTitle(i)}
                  </button>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>

      <h3 className="gap">What the team sends without asking you</h3>
      <p className="sub">Every mail passes the checks first. Kinds you hold wait for you here; let a kind go once its record shows you rarely change it.</p>
      {err && <p className="err">{err}</p>}
      <table className="ny-policy">
        <thead>
          <tr>
            <th>Kind of mail</th>
            <th title="Of the mails of this kind you reviewed">You sent unchanged</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {(policies ?? []).map((p) => {
            const s = p.stats;
            return (
              <tr key={p.intent}>
                <td>
                  {INTENT_LABEL[p.intent] ?? words(p.intent)}
                  {p.intent === "commitment" && <small> · carries out a decision</small>}
                </td>
                <td>
                  {s.reviewed ? (
                    <span title={`${s.approved} approved, ${s.edited} edited, ${s.rejected} stopped`}>
                      {s.approved} of {s.reviewed}
                      {s.edited + s.rejected > 0 && <small> · {s.edited} edited, {s.rejected} stopped</small>}
                    </span>
                  ) : (
                    <small>none reviewed yet</small>
                  )}
                </td>
                <td>
                  <button className={`btn${p.hold ? " solid" : ""}`} onClick={() => toggle(p)} title={p.hold ? "Let this kind go after the checks" : "Hold this kind for you again"}>
                    {p.hold ? "Ask me first" : "Sends after checks"}
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="sub">Price offers always wait for you, whatever the setting.</p>

      <h3 className="gap">Trusted to go without asking</h3>
      {grants && grants.length === 0 && <p className="empty">Nothing yet. When you approve a mail you can say “stop asking me” for its case, supplier, person, agent or the whole customer.</p>}
      <ul className="ny-lessons ny-grants">
        {(grants ?? []).map((g) => (
          <li key={g.id}>
            <p>
              <b>{SCOPE_LABEL[g.scope] ?? g.scope}:</b> {g.label || g.key}
            </p>
            <small>
              since {new Date(g.created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
              {" · "}
              <button className="linkish" onClick={() => api.revokeGrant(g.id).then(() => setGrants((gs) => gs?.filter((x) => x.id !== g.id) ?? null))}>
                ask me again
              </button>
            </small>
          </li>
        ))}
      </ul>

      <h3 className="gap">What the team learned from you</h3>
      {lessons && lessons.length === 0 && <p className="empty">Nothing yet. When you edit or stop a mail, the rule behind your change is written here, every agent follows it, and the mail checker checks for it.</p>}
      <ul className="ny-lessons">
        {(lessons ?? []).map((l) => (
          <li key={l.id}>
            <p>{l.rule}</p>
            <small>
              from {l.source.replace("mail_draft:", "your edit of draft #")}
              {" · "}
              <button
                className="linkish"
                onClick={async () => {
                  await api.dropLesson(l.id);
                  setLessons((ls) => ls?.filter((x) => x.id !== l.id) ?? null);
                }}
              >
                remove
              </button>
            </small>
          </li>
        ))}
      </ul>
      </div>
    </Shell>
  );
}
