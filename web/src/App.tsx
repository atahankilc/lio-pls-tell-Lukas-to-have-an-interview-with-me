import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from "react";
import { API_URL, api, type MailThread, type PersonRow } from "./api";
import { director, type Snapshot } from "./director";
import { Timeline } from "./ui/Timeline";
import { WaitingStrip, waits } from "./ui/Waiting";
import { World, type WorldTarget } from "./scene/World";
import { isOpen } from "./state";
import { Icon } from "./ui/Icon";
import { Inspector } from "./ui/Inspector";
import { JuryBody, juryCount, useJury } from "./ui/JuryPanel";
import { CasesPanel, type PanelState } from "./ui/Panels";
import { CaseFlowView } from "./ui/CaseFlow";
import { ForYouBody, LearnedBody, useLessons, useNeedsYou } from "./ui/YourTurn";
import "./ui/caseflow.css";
import { NewsBar } from "./ui/NewsBar";
import { HudCard } from "./ui/Hud";
import { NowBody, nowCounts } from "./ui/NowCard";

/* The HUD: a dock on the left edge opens the full-height panels (cases, an agent, a case's story), and the
   world slides right to keep everything in view. Two cards float over the world: Now and the jury at top
   left, what waits for you and what the team learned from you at top right. Each folds to its tabs. */
const DOCK_W = 84;
const PANEL_W = 440;
/** The case story opens wide; the world keeps a strip on the right. */
const storyWidth = (w: number) => Math.max(PANEL_W, w - DOCK_W - Math.min(760, Math.max(300, w * 0.26)));

export function App() {
  const snap = useSyncExternalStore(director.subscribe, director.getSnapshot);
  const host = useRef<HTMLDivElement>(null);
  const world = useRef<World | null>(null);
  const [people, setPeople] = useState<PersonRow[]>([]);
  const [threads, setThreads] = useState<MailThread[]>([]);
  // the bottom: the timeline, or the waiting chart (taller: one row per waiting case)
  const [bottomTab, setBottomTab] = useState<"timeline" | "waiting">("timeline");
  const [panel, setPanel] = useState<PanelState | null>(() => {
    // /?story=<case id> opens straight into that case's story
    const story = Number(new URLSearchParams(location.search).get("story"));
    return Number.isInteger(story) && story > 0 ? { kind: "story", caseId: story } : null;
  });
  // the two cards over the world: which tab each shows, and whether it is unfolded
  const [left, setLeft] = useState<{ tab: "now" | "jury"; open: boolean }>({ tab: "now", open: true });
  const [right, setRight] = useState<{ tab: "for" | "learned"; open: boolean }>({ tab: "for", open: true });
  const threadsRef = useRef<MailThread[]>([]);
  const selected = panel?.kind === "agent" ? panel.id : null;
  const setSelected = useCallback((id: string | null) => setPanel(id ? { kind: "agent", id } : null), []);
  const [auto, setAuto] = useState(true);
  const openTarget = useCallback((t: WorldTarget) => {
    if (t.kind === "agent") setPanel({ kind: "agent", id: t.id });
    else if (t.kind === "story") setPanel({ kind: "story", caseId: t.caseId });
    else if (t.kind === "jury") setLeft({ tab: "jury", open: true });
    else if (t.kind === "mail") {
      // mail has no panel of its own: a thread opens its case, anything else what waits for you
      const cid = t.threadId != null ? threadsRef.current.find((x) => x.id === t.threadId)?.case_id : null;
      if (cid != null) setPanel({ kind: "story", caseId: cid });
      else setRight({ tab: "for", open: true });
    }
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
    let threadTimer = 0;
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
      const people = () =>
        void api
          .people()
          .then((rows) => {
            w?.setPeople(rows);
            setPeople(rows);
          })
          .catch(() => undefined);
      // who each case writes to: the waiting view names the person, and whether they are away
      const threadsOf = () => void api.mailThreads().then(setThreads, () => undefined);
      threadsOf();
      threadTimer = window.setInterval(threadsOf, 60_000);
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
      // at most one fetch every few seconds, however busy the stream: a fetch is never put off forever
      const soon = () => {
        if (vaultTimer) return;
        vaultTimer = window.setTimeout(() => {
          vaultTimer = 0;
          vault();
        }, 2500);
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
      window.clearInterval(threadTimer);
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
  const jury = useJury();
  const [lessons, setLessons] = useLessons();
  threadsRef.current = threads;
  const story = panel?.kind === "story";
  const now = nowCounts(snap.state);
  const jc = juryCount(jury);

  return (
    <div className={`app${panel ? " with-panel" : ""}`} style={{ "--inset": `${inset}px`, "--dock-w": `${DOCK_W}px`, "--panel-w": `${PANEL_W}px`, "--story-w": `${storyW}px`, ...(bottomTab === "waiting" ? { "--tl-h": "min(380px, 46vh)" } : {}) } as CSSProperties}>
      <div className="world" ref={host} />
      {panel?.kind === "story" && <CaseFlowView key={panel.caseId} caseId={panel.caseId} state={snap.state} onOpen={setPanel} onClose={close} />}
      {snap.ready && panel?.kind !== "story" && <NewsBar state={snap.state} onOpen={openTarget} />}
      <Dock snap={snap} panel={panel} onPanel={setPanel} />
      {snap.ready && !story && (
        <HudCard
          side="left"
          label="Now and the jury"
          active={left.tab}
          open={left.open}
          onChange={(tab, open) => setLeft({ tab, open })}
          tabs={[
            { key: "now", label: "Now", icon: "frame", count: now.underWay, hot: now.waiting > 0, title: "What the company is doing, what runs out first, where the cases stand" },
            { key: "jury", label: jc.judges ? `Jury ${jc.trusted}/${jc.judges}` : "Jury", icon: "manage", hot: jc.alarm, title: "The judges that check the agents' work, and whether each can be trusted yet" },
          ]}
        >
          {left.tab === "now" ? <NowBody state={snap.state} onOpen={setPanel} /> : <JuryBody data={jury} />}
        </HudCard>
      )}
      {snap.ready && !story && (
        <HudCard
          side="right"
          label="What waits for you"
          active={right.tab}
          open={right.open}
          onChange={(tab, open) => setRight({ tab, open })}
          tabs={[
            { key: "for", label: "For you", icon: "inbox", count: needsYou?.total ?? 0, hot: true, title: "Decisions, held mail and stuck cases that wait for you, case by case" },
            { key: "learned", label: "Learned from you", icon: "memory", count: lessons?.length ?? 0, title: "The rules the team took from your edits; every agent follows them" },
          ]}
        >
          {right.tab === "for" ? <ForYouBody data={needsYou} onOpen={setPanel} /> : <LearnedBody lessons={lessons} setLessons={setLessons} />}
        </HudCard>
      )}
      {!auto && (
        <button className="recenter" onClick={() => world.current?.recenter()} title="Frame the whole world again">
          <Icon name="frame" size={16} />
          Recenter
        </button>
      )}
      <Bottom snap={snap} people={people} threads={threads} onOpen={openTarget} tab={bottomTab} setTab={setBottomTab} />
      <Quiet snap={snap} />
      <Opening ready={snap.settled} lost={snap.link === "lost"} />
      {panel?.kind === "agent" && <Inspector key={panel.id} id={panel.id} state={snap.state} live={live} onClose={close} onOpen={setPanel} />}
      {panel?.kind === "cases" && <CasesPanel state={snap.state} view={panel} onOpen={setPanel} onClose={close} waiting={needsYou} />}
    </div>
  );
}

/* The dock: the case list, the way into every case. */
function Dock({ snap, panel, onPanel }: { snap: Snapshot; panel: PanelState | null; onPanel: (p: PanelState | null) => void }) {
  const openCases = Object.values(snap.state.cases).filter(isOpen).length;
  const on = panel?.kind === "cases" || panel?.kind === "story";
  return (
    <nav className="dock" aria-label="Panels">
      <button
        className={`dock-item${on ? " on" : ""}`}
        onClick={() => onPanel(panel?.kind === "cases" ? null : { kind: "cases" })}
        disabled={!snap.ready || !!snap.replay}
        aria-pressed={on}
        title="Every case, open and closed"
      >
        <Icon name="case" size={20} />
        <span>Cases</span>
        {openCases > 0 && <b className="count">{openCases}</b>}
      </button>
    </nav>
  );
}

/* The bottom of the screen: the timeline, or what the open cases are waiting for. */
function Bottom({ snap, people, threads, onOpen, tab, setTab }: { snap: Snapshot; people: PersonRow[]; threads: MailThread[]; onOpen: (t: WorldTarget) => void; tab: "timeline" | "waiting"; setTab: (t: "timeline" | "waiting") => void }) {
  const n = waits(snap.state, people, threads).length;
  const now = snap.replay && snap.state.lastTs ? Date.parse(snap.state.lastTs) : Date.now();
  return (
    <div className="bottom">
      <div className="bottom-tabs" role="tablist" aria-label="Bottom view">
        <button role="tab" aria-selected={tab === "timeline"} aria-controls="bottom-timeline" className={tab === "timeline" ? "on" : ""} onClick={() => setTab("timeline")}>
          <Icon name="replay" size={16} />
          Timeline
        </button>
        <button role="tab" aria-selected={tab === "waiting"} className={tab === "waiting" ? "on" : ""} onClick={() => setTab("waiting")}>
          <Icon name="wait" size={16} />
          Waiting
          {n > 0 && <span className="count">{n}</span>}
        </button>
      </div>
      {tab === "timeline" ? <Timeline snap={snap} /> : <WaitingStrip state={snap.state} people={people} threads={threads} now={now} onOpen={onOpen} />}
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
