import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { API_URL } from "./api";
import { SPEEDS, director, type Snapshot } from "./director";
import { World, type WorldTarget } from "./scene/World";
import { atStake, isOpen, money, nameOf, spend, type WorldState } from "./state";
import { Icon } from "./ui/Icon";
import { Inspector } from "./ui/Inspector";
import { CasesPanel, MailPanel, NowPanel, type PanelState } from "./ui/Panels";
import { CaseStory } from "./ui/StoryView";
import { Narrator } from "./ui/Narrator";
import { clock, usd } from "./ui/describe";

const PANEL_W = 400;

export function App() {
  const snap = useSyncExternalStore(director.subscribe, director.getSnapshot);
  const host = useRef<HTMLDivElement>(null);
  const world = useRef<World | null>(null);
  const [panel, setPanel] = useState<PanelState | null>(() => {
    // /?story=<case id> opens straight into that case's story (the customer page links here)
    const story = Number(new URLSearchParams(location.search).get("story"));
    return Number.isInteger(story) && story > 0 ? { kind: "story", caseId: story } : { kind: "now" };
  });
  const selected = panel?.kind === "agent" ? panel.id : null;
  const setSelected = useCallback((id: string | null) => setPanel(id ? { kind: "agent", id } : null), []);
  const [auto, setAuto] = useState(true);
  const [log, setLog] = useState(false);
  const openTarget = useCallback((t: WorldTarget) => {
    if (t.kind === "agent") setPanel({ kind: "agent", id: t.id });
    else if (t.kind === "story") setPanel({ kind: "story", caseId: t.caseId });
    else if (t.kind === "mail") setPanel(t.threadId != null ? { kind: "mail", tab: "threads", threadId: t.threadId } : { kind: "mail" });
    else setPanel({ kind: "cases", caseId: t.caseId });
  }, []);
  const beatRef = useRef<((i: number) => void) | null>(null);
  const [worldObj, setWorldObj] = useState<World | null>(null);
  const openRef = useRef(openTarget);
  openRef.current = openTarget;
  const panelOpen = useRef(panel !== null);
  panelOpen.current = panel !== null;

  useEffect(() => {
    let w: World | null = null;
    let dead = false;
    // the mat prints its numbers in our own face, so wait for it (briefly)
    const fonts = Promise.race([document.fonts.load('600 20px "Sofia Sans Condensed Variable"'), new Promise((r) => setTimeout(r, 1200))]);
    void fonts.then(() => {
      if (dead || !host.current) return;
      w = new World(host.current, { onSelect: setSelected, onAuto: setAuto, onOpen: (t) => openRef.current(t), onBeat: (i) => beatRef.current?.(i) });
      world.current = w;
      setWorldObj(w);
      w.setInset(panelOpen.current ? PANEL_W : 0); // the Now panel is open from the start
      director.attach(w);
      director.start();
    });
    return () => {
      dead = true;
      if (w) {
        director.detach(w);
        w.dispose();
      }
      world.current = null;
    };
  }, []);

  const agent = selected ? snap.state.agents[selected] : undefined;
  useEffect(() => {
    world.current?.setSelected(selected);
    world.current?.setInset(panel ? PANEL_W : 0);
  }, [selected, panel !== null, agent === undefined]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPanel(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const close = useCallback(() => setPanel(null), []);
  const live = !snap.replay;

  return (
    <div className={`app${panel ? " with-panel" : ""}`}>
      <div className="world" ref={host} />
      <div className="topleft">
        <Waybill s={snap.state} />
        <Intake s={snap.state} />
        <Approvals s={snap.state} onPick={setSelected} onOpen={setPanel} />
      </div>
      {log && <Feed s={snap.state} onPick={setSelected} />}
      {panel?.kind === "story" && <CaseStory key={panel.caseId} caseId={panel.caseId} state={snap.state} world={worldObj} onOpen={setPanel} onClose={close} beatHook={beatRef} />}
      {snap.ready && panel?.kind !== "story" && <Narrator state={snap.state} onOpen={openTarget} log={log} onLog={() => setLog((v) => !v)} />}
      <Controls snap={snap} auto={auto} panel={panel} onPanel={setPanel} onRecenter={() => world.current?.recenter()} />
      <Quiet snap={snap} />
      {panel?.kind === "agent" && <Inspector key={panel.id} id={panel.id} state={snap.state} live={live} onClose={close} onOpen={setPanel} />}
      {panel?.kind === "mail" && <MailPanel state={snap.state} live={live} view={panel} onOpen={setPanel} onClose={close} />}
      {panel?.kind === "now" && <NowPanel state={snap.state} onOpen={setPanel} onClose={close} />}
      {panel?.kind === "cases" && <CasesPanel state={snap.state} view={panel} onOpen={setPanel} onClose={close} />}
    </div>
  );
}

/* The waybill: what the company is, in four fields. */
/** Where the money went: agents, intake, detection, workers, mail checks, evals. */
function spendBreakdown(s: WorldState): string {
  const k = s.spentByKind;
  if (!k) return "Every model call, whoever made it";
  return Object.entries(k)
    .sort((a, b) => b[1] - a[1])
    .map(([kind, v]) => `${kind}: ${usd(v)}`)
    .join("\n");
}

function Waybill({ s }: { s: WorldState }) {
  const agents = Object.keys(s.agents).length;
  const open = Object.values(s.cases).filter(isOpen).length;
  const stake = atStake(s);
  const { spent, limit } = spend(s);
  return (
    <section className="label waybill" aria-label="Company summary">
      <dl>
        <div className="field">
          <dt>Agents</dt>
          <dd>{agents}</dd>
        </div>
        <div className="field">
          <dt>Open cases</dt>
          <dd>{open}</dd>
        </div>
        <div className="field wide">
          <dt>At stake</dt>
          <dd>
            {stake.length === 0 && <span className="none">Nothing yet</span>}
            {stake.map((x) => (
              <span key={x.currency} className="amount">
                {money(x.amount, x.currency)}
              </span>
            ))}
          </dd>
        </div>
        <div className="field" title={spendBreakdown(s)}>
          <dt>Spent</dt>
          <dd>
            {usd(spent)}
            {limit != null && limit > 0 && <small> of ${Math.round(limit)}</small>}
          </dd>
        </div>
      </dl>
      <div className="bars" aria-hidden="true" />
    </section>
  );
}

const DOC_TYPE: Record<string, string> = {
  order_confirmation: "order confirmation", delivery_note: "delivery note", contract: "contract",
  supplier_notice: "supplier notice", inspection_report: "inspection report", internal_directive: "internal directive",
  org_chart: "org chart", policy: "policy", contact_list: "contact list", company_profile: "company profile",
  table: "table", other: "document",
};

/** Intake: the customer's files being read once, outside the agents (D-030). */
function Intake({ s }: { s: WorldState }) {
  const entries = Object.entries(s.intake).filter(([, i]) => i.indexed + i.pending + i.failed > 0);
  if (!entries.length) return null;
  return (
    <>
      {entries.map(([cid, i]) => {
        const total = i.indexed + i.failed + i.pending;
        const pct = total ? Math.round((i.indexed / total) * 100) : 0;
        const done = i.pending === 0;
        const name = i.last?.path.split("/").pop() ?? "";
        return (
          <section key={cid} className="label intake" aria-label={`Intake for ${cid}`}>
            <h2>
              {!done && <span className="pulse" aria-hidden="true" />}
              Intake · {done ? "all files read" : "reading the customer's files"}
            </h2>
            <div className="body">
              <p className="count">
                <b>{i.indexed}</b> of {total} files read{i.failed ? `, ${i.failed} failed` : ""}
              </p>
              <div className="meter" aria-hidden="true">
                <i style={{ width: `${pct}%` }} />
              </div>
              {!done && name && (
                <p className="last">
                  Last: {name} <span>({DOC_TYPE[i.last!.docType] ?? i.last!.docType}{i.last!.via === "vision" ? ", scan" : ""})</span>
                </p>
              )}
              <p className="facts">
                {i.records} records extracted
                {i.unverified ? ` · ${i.unverified} not backed by their source, kept out` : ""} · {usd(i.cost)}
              </p>
            </div>
          </section>
        );
      })}
    </>
  );
}

function dueText(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function Approvals({ s, onPick, onOpen }: { s: WorldState; onPick: (id: string) => void; onOpen: (p: PanelState) => void }) {
  const list = Object.values(s.approvals);
  const drafts = Object.values(s.drafts).filter((d) => d.reviewer === "human");
  if (!list.length && !drafts.length) return null;
  return (
    <section className="label approvals" aria-label="Decision requests and drafts that wait on a person">
      <h2>
        <span className="pulse" aria-hidden="true" />
        Waiting on the customer
      </h2>
      {list.map((a) => (
        <article key={a.id}>
          <p className="q">
            Decision request to {a.approver}: {a.question}
          </p>
          <p className="who">
            Sent by email by{" "}
            {a.agentId && s.agents[a.agentId] ? (
              <button className="linkish" onClick={() => onPick(a.agentId!)}>
                {nameOf(s, a.agentId)}
              </button>
            ) : (
              nameOf(s, a.agentId)
            )}
            {a.recommended ? `, recommends ${a.recommended}` : ""}. Waiting for {a.approver}'s reply
            {a.dueAt ? ` (due ${dueText(a.dueAt)})` : ""}; it is recorded from that mail.
          </p>
          {a.caseId != null && (
            <div className="row">
              <button className="btn" onClick={() => onOpen({ kind: "story", caseId: a.caseId! })}>
                Open case {a.caseId}
              </button>
            </div>
          )}
        </article>
      ))}
      {drafts.map((d) => (
        <article key={`d${d.id}`}>
          <p className="q">Mail to {d.toName || "someone"}: {d.subject}</p>
          <p className="who">
            {d.authorId && s.agents[d.authorId] ? (
              <button className="linkish" onClick={() => onPick(d.authorId!)}>
                {nameOf(s, d.authorId)}
              </button>
            ) : (
              nameOf(s, d.authorId)
            )}{" "}
            wrote it; you review it before it goes out
          </p>
          <div className="row">
            <button className="btn solid" onClick={() => onOpen({ kind: "mail", draftId: d.id })}>
              Read the draft
            </button>
          </div>
        </article>
      ))}
    </section>
  );
}

function Feed({ s, onPick }: { s: WorldState; onPick: (id: string) => void }) {
  const items = s.feed.slice(-7).reverse();
  if (!items.length) return null;
  return (
    <section className="label feed" aria-label="Latest events">
      <ol>
        {items.map((f, i) => {
          const can = f.agentId && s.agents[f.agentId];
          const body = (
            <>
              <time>{clock(f.ts)}</time>
              <span className={`verb tone-${f.tone}`}>{f.verb}</span>
              <span className="text">{f.text}</span>
            </>
          );
          return (
            <li key={f.id} className={i === 0 ? "new" : ""}>
              {can ? (
                <button onClick={() => onPick(f.agentId!)}>{body}</button>
              ) : (
                <div className="line">{body}</div>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Controls({ snap, auto, panel, onPanel, onRecenter }: { snap: Snapshot; auto: boolean; panel: PanelState | null; onPanel: (p: PanelState | null) => void; onRecenter: () => void }) {
  const r = snap.replay;
  const running = snap.state.running;
  const [confirmRun, setConfirmRun] = useState(false);
  const openCases = Object.values(snap.state.cases).filter(isOpen).length;
  const drafts = Object.keys(snap.state.drafts).length;
  const toggle = (kind: "now" | "cases" | "mail") => onPanel(panel?.kind === kind ? null : { kind });
  const objectives = Object.values(snap.state.objectives);
  const underWay = objectives.filter((o) => o.status === "active" || o.status === "waiting" || o.status === "proposed").length;
  const waitingObj = objectives.filter((o) => o.status === "waiting").length;
  const customerId = Object.keys(snap.state.places).find((p) => p.startsWith("customer:"))?.slice("customer:".length);
  return (
    <div className="controls">
      {!auto && (
        <button className="label chipbtn" onClick={onRecenter} title="Frame the whole world again">
          <Icon name="frame" />
          Recenter
        </button>
      )}
      {!r && (
        <>
          <div className={`label status link-${snap.link}`} role="status">
            <i aria-hidden="true" />
            {snap.link === "open" ? "Live" : snap.link === "connecting" ? "Connecting" : "Reconnecting"}
          </div>
          {running !== null && snap.ready && !confirmRun && (
            <button
              className="label chipbtn"
              onClick={() => (running ? void director.setRunning(false) : setConfirmRun(true))}
              title={running ? "Pause the company: agents stop taking turns and stop spending" : "Resume the company: agents take turns again and spend real money on model calls"}
            >
              <Icon name={running ? "pause" : "play"} />
              {running ? "Running · pause" : "Paused · resume"}
            </button>
          )}
          {confirmRun && (
            <div className="label confirm-run" role="alertdialog" aria-label="Resume the company">
              <p>Resuming spends real money: every turn is a paid model call.</p>
              <div className="row">
                <button
                  className="btn solid signal"
                  onClick={() => {
                    setConfirmRun(false);
                    void director.setRunning(true);
                  }}
                >
                  Resume
                </button>
                <button className="btn" onClick={() => setConfirmRun(false)}>
                  Stay paused
                </button>
              </div>
            </div>
          )}
          {customerId && (
            <a className="label chipbtn" href={`/customer/${encodeURIComponent(customerId)}`} title="The page the customer sees">
              Customer view
            </a>
          )}
          <button className={`label chipbtn${panel?.kind === "now" ? " on" : ""}`} onClick={() => toggle("now")} disabled={!snap.ready} aria-pressed={panel?.kind === "now"} title="What the company is trying to do, and what it waits for">
            <Icon name="frame" />
            Now
            {underWay > 0 && <b className={`count${waitingObj ? " hot" : ""}`}>{underWay}</b>}
          </button>
          <button className={`label chipbtn${panel?.kind === "cases" ? " on" : ""}`} onClick={() => toggle("cases")} disabled={!snap.ready} aria-pressed={panel?.kind === "cases"}>
            <Icon name="case" />
            Cases
            {openCases > 0 && <b className="count">{openCases}</b>}
          </button>
          <button className={`label chipbtn${panel?.kind === "mail" ? " on" : ""}`} onClick={() => toggle("mail")} disabled={!snap.ready} aria-pressed={panel?.kind === "mail"}>
            <Icon name="mail" />
            Mail
            {drafts > 0 && <b className="count hot">{drafts}</b>}
          </button>
          <button className="label chipbtn" onClick={() => void director.startReplay()} disabled={!snap.ready} title="Play the company's history from the first event">
            <Icon name="replay" />
            Replay
          </button>
        </>
      )}
      {r && (
        <div className="label replay">
          <button className="iconbtn" onClick={() => director.toggleReplay()} disabled={r.loading} aria-label={r.playing ? "Pause replay" : "Play replay"}>
            <Icon name={r.playing ? "pause" : "play"} size={16} />
          </button>
          <div className="scrub">
            <input
              type="range"
              min={0}
              max={1000}
              value={r.total ? Math.round((r.index / r.total) * 1000) : 0}
              onChange={(e) => director.seek(Number(e.target.value) / 1000)}
              disabled={r.loading || !r.total}
              aria-label="Position in the history"
            />
            <span className="when">{r.loading ? "Loading the history" : r.total ? `${r.ts ? clock(r.ts) : "Start"} · event ${r.index} of ${r.total}` : "No history yet"}</span>
          </div>
          <div className="speeds" role="group" aria-label="Replay speed">
            {SPEEDS.map((x) => (
              <button key={x} className={x === r.speed ? "on" : ""} onClick={() => director.setSpeed(x)} aria-pressed={x === r.speed}>
                {x}x
              </button>
            ))}
          </div>
          <button className="btn solid" onClick={() => director.exitReplay()}>
            Back to live
          </button>
        </div>
      )}
    </div>
  );
}

/* What the world says when it has nothing to show. */
function Quiet({ snap }: { snap: Snapshot }) {
  const none = Object.keys(snap.state.agents).length === 0;
  if (snap.replay) return null;
  if (!snap.ready && snap.link === "lost")
    return (
      <p className="label quiet" role="status">
        No answer from the backend at <b>{API_URL}</b>. Trying again every few seconds.
      </p>
    );
  if (snap.ready && none)
    return (
      <p className="label quiet" role="status">
        Nobody is at work yet. The first hire will arrive here.
      </p>
    );
  return null;
}
