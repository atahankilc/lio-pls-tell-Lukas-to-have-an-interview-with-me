import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";
import { API_URL, api } from "./api";
import { SPEEDS, director, type Snapshot } from "./director";
import { World, type WorldTarget } from "./scene/World";
import { atStake, isOpen, money, spend, type WorldState } from "./state";
import { Icon } from "./ui/Icon";
import { Inspector } from "./ui/Inspector";
import { JuryPanel } from "./ui/JuryPanel";
import { CasesPanel, MailPanel, NowPanel, type PanelState } from "./ui/Panels";
import { CaseFlowView } from "./ui/CaseFlow";
import { NeedsYouPanel, useNeedsYou } from "./ui/YourTurn";
import "./ui/caseflow.css";
import { Narrator } from "./ui/Narrator";
import { clock, usd } from "./ui/describe";

/* The HUD lives on the left: a dock along the edge, panels open next to it at full height, and the world
   slides right to keep everything in view. */
const DOCK_W = 84;
const PANEL_W = 440;
/** The case story opens wide; the world keeps a strip on the right. */
const storyWidth = (w: number) => Math.max(PANEL_W, w - DOCK_W - Math.min(760, Math.max(300, w * 0.26)));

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
    else if (t.kind === "jury") setPanel({ kind: "jury" });
    else if (t.kind === "mail") setPanel(t.threadId != null ? { kind: "mail", tab: "threads", threadId: t.threadId } : { kind: "mail" });
    else setPanel({ kind: "cases", caseId: t.caseId });
  }, []);
  const beatRef = useRef<((i: number) => void) | null>(null);
  const openRef = useRef(openTarget);
  openRef.current = openTarget;
  const [vw, setVw] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = () => setVw(window.innerWidth);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  const storyW = storyWidth(vw);
  const inset = DOCK_W + (panel ? (panel.kind === "story" ? storyW : PANEL_W) : 0);
  const insetRef = useRef(inset);
  insetRef.current = inset;

  useEffect(() => {
    let w: World | null = null;
    let dead = false;
    let peopleTimer = 0;
    let vaultEvery = 0;
    let unlisten: (() => void) | null = null;
    // the mat prints its numbers in our own face, so wait for it (briefly)
    const fonts = Promise.race([document.fonts.load('600 20px "Sofia Sans Condensed Variable"'), new Promise((r) => setTimeout(r, 1200))]);
    void fonts.then(() => {
      if (dead || !host.current) return;
      w = new World(host.current, { onSelect: setSelected, onAuto: setAuto, onOpen: (t) => openRef.current(t), onBeat: (i) => beatRef.current?.(i) });
      world.current = w;
      w.setInset(insetRef.current); // the Now panel is open from the start
      director.attach(w);
      director.start();
      // the people we know at the customer and its suppliers: who they are, who is away
      const people = () => void api.people().then((rows) => w?.setPeople(rows)).catch(() => undefined);
      people();
      peopleTimer = window.setInterval(people, 60_000);
      // the vault: at risk, claimed and recovered, per currency, for every customer we serve (never converted)
      const vault = () => {
        const live = director.getSnapshot();
        if (live.replay) return;
        const cids = Object.values(live.state.places).filter((pl) => pl.kind === "customer").map((pl) => pl.id.slice("customer:".length));
        if (!cids.length) return;
        void Promise.all(cids.map((c) => api.outcomes(c).then((r) => r.now.money ?? null, () => null))).then((rows) => {
          const sum = { at_risk: {} as Record<string, number>, claimed: {} as Record<string, number>, recovered: {} as Record<string, number>, cases: { at_risk: 0, claimed: 0, recovered: 0 } as Record<string, number> };
          let any = false;
          for (const m of rows) {
            if (!m) continue;
            any = true;
            for (const k of ["at_risk", "claimed", "recovered"] as const) {
              for (const [cur, v] of Object.entries(m[k] ?? {})) sum[k][cur] = (sum[k][cur] ?? 0) + v;
              sum.cases[k] += m.cases?.[k] ?? 0;
            }
          }
          if (any) w?.setVault(sum);
        });
      };
      let vaultTimer = 0;
      const soon = () => {
        window.clearTimeout(vaultTimer);
        vaultTimer = window.setTimeout(vault, 2500);
      };
      unlisten = director.onEvent((e) => {
        if (e.type.startsWith("case.") || e.type === "place.discovered") soon();
      });
      soon();
      vaultEvery = window.setInterval(vault, 120_000);
    });
    return () => {
      dead = true;
      window.clearInterval(peopleTimer);
      window.clearInterval(vaultEvery);
      unlisten?.();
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
    world.current?.setInset(inset);
  }, [selected, inset, agent === undefined]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPanel(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const close = useCallback(() => setPanel(null), []);
  const live = !snap.replay;
  const needsYou = useNeedsYou();

  return (
    <div className={`app${panel ? " with-panel" : ""}`} style={{ "--inset": `${inset}px`, "--dock-w": `${DOCK_W}px`, "--panel-w": `${PANEL_W}px`, "--story-w": `${storyW}px` } as CSSProperties}>
      <div className="world" ref={host} />
      <Waybill s={snap.state} />
      {log && <Feed s={snap.state} onPick={setSelected} />}
      {panel?.kind === "story" && <CaseFlowView key={panel.caseId} caseId={panel.caseId} state={snap.state} onOpen={setPanel} onClose={close} />}
      {snap.ready && panel?.kind !== "story" && <Narrator state={snap.state} onOpen={openTarget} log={log} onLog={() => setLog((v) => !v)} />}
      <Dock snap={snap} auto={auto} panel={panel} onPanel={setPanel} onRecenter={() => world.current?.recenter()} waiting={needsYou?.total ?? 0} />
      {snap.replay && <ReplayBar snap={snap} />}
      <Quiet snap={snap} />
      <Opening ready={snap.settled} lost={snap.link === "lost"} />
      {panel?.kind === "agent" && <Inspector key={panel.id} id={panel.id} state={snap.state} live={live} onClose={close} onOpen={setPanel} />}
      {panel?.kind === "mail" && <MailPanel state={snap.state} live={live} view={panel} onOpen={setPanel} onClose={close} />}
      {panel?.kind === "now" && <NowPanel state={snap.state} onOpen={setPanel} onClose={close} />}
      {panel?.kind === "cases" && <CasesPanel state={snap.state} view={panel} onOpen={setPanel} onClose={close} waiting={needsYou} />}
      {panel?.kind === "inbox" && <NeedsYouPanel onOpen={setPanel} onClose={close} />}
      {panel?.kind === "jury" && <JuryPanel onClose={close} />}
    </div>
  );
}

/* The company in four figures, top right. */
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
    <section className="waybill" aria-label="Company summary">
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

function Dock({ snap, auto, panel, onPanel, onRecenter, waiting }: { snap: Snapshot; auto: boolean; panel: PanelState | null; onPanel: (p: PanelState | null) => void; onRecenter: () => void; waiting: number }) {
  const r = snap.replay;
  const running = snap.state.running;
  const [confirmRun, setConfirmRun] = useState(false);
  const openCases = Object.values(snap.state.cases).filter(isOpen).length;
  const drafts = Object.keys(snap.state.drafts).length;
  const objectives = Object.values(snap.state.objectives);
  const underWay = objectives.filter((o) => o.status === "active" || o.status === "waiting" || o.status === "proposed").length;
  const waitingObj = objectives.filter((o) => o.status === "waiting").length;
  const customerId = Object.keys(snap.state.places).find((p) => p.startsWith("customer:"))?.slice("customer:".length);
  const on = (kind: PanelState["kind"]) => panel?.kind === kind || (kind === "cases" && panel?.kind === "story");
  const toggle = (kind: "now" | "cases" | "mail" | "inbox" | "jury") => onPanel(panel?.kind === kind ? null : { kind });
  const item = (kind: "now" | "cases" | "mail" | "inbox" | "jury", icon: string, label: string, count: number, hot: boolean, title: string, extra = "") => (
    <button className={`dock-item${on(kind) ? " on" : ""}${extra}`} onClick={() => toggle(kind)} disabled={!snap.ready || !!r} aria-pressed={on(kind)} title={title}>
      <Icon name={icon} size={20} />
      <span>{label}</span>
      {count > 0 && <b className={`count${hot ? " hot" : ""}`}>{count}</b>}
    </button>
  );
  return (
    <nav className="dock" aria-label="Panels">
      {item("inbox", "inbox", "For you", waiting, true, "Mail, decisions and stuck cases that wait for you, case by case; what the team may send alone; what it learned from you", " for")}
      <span className="dock-sep" aria-hidden="true" />
      {item("now", "frame", "Now", underWay, waitingObj > 0, "What the company is trying to do, and what it waits for")}
      {item("cases", "case", "Cases", openCases, false, "Every case, open and closed")}
      {item("mail", "mail", "Mail", drafts, true, "Threads with the customer and suppliers, and drafts")}
      {item("jury", "manage", "Jury", 0, false, "The judges that check the agents' work, and how far they can be trusted")}
      <div className="dock-foot">
        {!auto && (
          <button className="dock-item small" onClick={onRecenter} title="Frame the whole world again">
            <Icon name="frame" size={18} />
            <span>Recenter</span>
          </button>
        )}
        {customerId && (
          <a className="dock-item small" href={`/customer/${encodeURIComponent(customerId)}`} title="The page the customer sees">
            <Icon name="link" size={18} />
            <span>Customer</span>
          </a>
        )}
        {!r && (
          <>
            <button className="dock-item small" onClick={() => void director.startReplay()} disabled={!snap.ready} title="Play the company's history from the first event">
              <Icon name="replay" size={18} />
              <span>Replay</span>
            </button>
            {running !== null && snap.ready && (
              <button
                className={`dock-item small${confirmRun ? " on" : ""}`}
                onClick={() => (running ? void director.setRunning(false) : setConfirmRun((v) => !v))}
                title={running ? "Pause the company: agents stop taking turns and stop spending" : "Resume the company: agents take turns again and spend real money on model calls"}
              >
                <Icon name={running ? "pause" : "play"} size={18} />
                <span>{running ? "Pause" : "Resume"}</span>
              </button>
            )}
          </>
        )}
        <div className={`dock-status link-${r ? "replay" : snap.link}`} role="status">
          <i aria-hidden="true" />
          {r ? "Replay" : snap.link === "open" ? (running === false ? "Paused" : "Live") : snap.link === "connecting" ? "Connecting" : "Offline"}
        </div>
      </div>
      {confirmRun && (
        <div className="confirm-run" role="alertdialog" aria-label="Resume the company">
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
    </nav>
  );
}

/* Replaying the history: a bar over the world, where the live controls were. */
function ReplayBar({ snap }: { snap: Snapshot }) {
  const r = snap.replay!;
  return (
    <div className="replay" role="group" aria-label="Replay">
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
  );
}

/* The first moments: the history is folded, then the jury, the files read and the people arrive one by
   one. A curtain hides that, and lifts once the world has settled. */
function Opening({ ready, lost }: { ready: boolean; lost: boolean }) {
  const [phase, setPhase] = useState<"on" | "lifting" | "gone">("on");
  useEffect(() => {
    if (!ready || phase !== "on") return;
    const t1 = window.setTimeout(() => setPhase("lifting"), 900);
    return () => window.clearTimeout(t1);
  }, [ready, phase]);
  useEffect(() => {
    if (phase !== "lifting") return;
    const t2 = window.setTimeout(() => setPhase("gone"), 700);
    return () => window.clearTimeout(t2);
  }, [phase]);
  if (phase === "gone") return null;
  return (
    <div className={`opening${phase === "lifting" ? " lifting" : ""}`} role="status" aria-live="polite">
      <div className="opening-bot" aria-hidden="true">
        <i />
        <i />
      </div>
      <p className="opening-line">{lost ? "Waiting for the backend…" : ready ? "Everyone to their desks" : "Opening the company"}</p>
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
