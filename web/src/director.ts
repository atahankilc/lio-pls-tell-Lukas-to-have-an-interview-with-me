/* Connects the backend to the scene.

   Live: load what exists, fold the event history into the state, then follow the
   stream and hand each event to the scene. Replay: play the same history from the
   first event at 1x to 60x through the same reducer and the same scene.

   One history serves both: every event, with its place on a clock where long silences are cut short.
   The timeline under the world draws it; seeking anywhere in it is a replay from there, and playing
   up to its end is live again. */
import { API_URL, allEvents, api, type WorldEvent } from "./api";
import type { World } from "./scene/World";
import { emptyState, fold, reduce, seedAgents, seedApprovals, seedCases, seedCoverage, seedDrafts, seedIntake, seedFiles, seedJury, seedObjectives, seedPlaces, seedThreads, type WorldState } from "./state";

export type Link = "connecting" | "open" | "lost";

export interface ReplayInfo {
  loading: boolean;
  playing: boolean;
  speed: number;
  index: number;
  total: number;
  ts: string | null;
}

export interface Snapshot {
  state: WorldState;
  link: Link;
  ready: boolean;
  /** The first loads after boot (jury, file counts, what was read) have come back: the world looks whole. */
  settled: boolean;
  replay: ReplayInfo | null;
}

export const SPEEDS = [1, 4, 16, 60];
const MAX_GAP = 4; // seconds: longer silences in the history are cut to this

class Director {
  private live = emptyState();
  private view = this.live;
  private link: Link = "connecting";
  private ready = false;
  private world: World | null = null;
  private source: EventSource | null = null;
  private retry = 0;
  private stale = false;
  private listeners = new Set<() => void>();
  private eventListeners = new Set<(e: WorldEvent) => void>();
  private shownListeners = new Set<(e: WorldEvent, after: WorldState, speed: number) => void>();
  private snapshot: Snapshot = { state: this.view, link: this.link, ready: false, settled: false, replay: null };
  /** First loads still out after boot; -1 before boot. */
  private opening = -1;
  private opened<T>(p: Promise<T>): Promise<T> {
    if (this.opening < 0) return p;
    this.opening++;
    const done = () => {
      // after the caller's own handler has seeded what came back
      if (--this.opening === 0) window.setTimeout(() => this.publish(), 0);
    };
    p.then(done, done);
    return p;
  }
  private pending = false;
  private started = false;

  // the whole history, on the timeline's clock (seconds; silences cut to MAX_GAP)
  private history: WorldEvent[] = [];
  private historyAt: number[] = [];
  private historyMs = 0;
  private historyVersion = 0;
  private pushHistory(e: WorldEvent) {
    const ms = Date.parse(e.ts);
    const n = this.historyAt.length;
    const clock = n ? this.historyAt[n - 1] + (this.historyMs && ms ? Math.min(MAX_GAP, Math.max(0, (ms - this.historyMs) / 1000)) : 0) : 0.6;
    this.history.push(e);
    this.historyAt.push(clock);
    if (ms) this.historyMs = ms;
    this.historyVersion++;
  }
  /** The events and where each sits on the timeline; `version` changes when one is added. */
  getHistory = () => ({ events: this.history, at: this.historyAt, version: this.historyVersion });
  /** The speed a replay plays at; kept when going live and back. */
  private speed = 4;

  // replay
  private rp: { events: WorldEvent[]; at: number[]; base: WorldState; index: number; clock: number; speed: number; playing: boolean; loading: boolean } | null = null;
  private rpRaf = 0;
  private rpLast = 0;

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  getSnapshot = () => this.snapshot;
  /** Every event the view plays, live or in a replay, with the state right after it. */
  onShown(fn: (e: WorldEvent, after: WorldState, speed: number) => void) {
    this.shownListeners.add(fn);
    return () => {
      this.shownListeners.delete(fn);
    };
  }

  onEvent(fn: (e: WorldEvent) => void) {
    this.eventListeners.add(fn);
    return () => {
      this.eventListeners.delete(fn);
    };
  }

  private publish() {
    if (this.pending) return;
    this.pending = true;
    requestAnimationFrame(() => {
      this.pending = false;
      const r = this.rp;
      this.snapshot = {
        state: this.view,
        link: this.link,
        ready: this.ready,
        settled: this.ready && this.opening === 0,
        replay: r
          ? { loading: r.loading, playing: r.playing, speed: r.speed, index: r.index, total: r.events.length, ts: r.events[Math.max(0, r.index - 1)]?.ts ?? null }
          : null,
      };
      for (const fn of this.listeners) fn();
    });
  }

  attach(world: World) {
    this.world = world;
    world.snap(this.view);
    world.setSpeed(this.rp ? Math.min(this.rp.speed, 16) : 1);
  }
  detach(world: World) {
    if (this.world === world) this.world = null;
  }

  start() {
    if (this.started) return;
    this.started = true;
    document.addEventListener("visibilitychange", this.onVisible);
    void this.boot();
  }

  private onVisible = () => {
    if (!document.hidden && this.stale && !this.rp) {
      this.stale = false;
      this.world?.snap(this.live);
    }
  };

  private async boot() {
    this.link = "connecting";
    this.publish();
    try {
      const [world, agents, cases, approvals, history, drafts, threads, objectives] = await Promise.all([
        api.world(),
        api.agents(),
        api.cases(),
        api.approvals().catch(() => []),
        allEvents(0),
        api.mailDrafts("pending").catch(() => []),
        api.mailThreads().catch(() => []),
        api.objectives(true).catch(() => []),
      ]);
      let s = seedPlaces(emptyState(), world.places);
      s = fold(s, history);
      this.history = [];
      this.historyAt = [];
      this.historyMs = 0;
      for (const e of history) this.pushHistory(e);
      s = seedAgents(s, agents);
      s = seedCases(s, cases);
      s = seedApprovals(s, approvals);
      s = seedThreads(s, threads);
      s = seedDrafts(s, drafts);
      s = seedObjectives(s, objectives);
      this.live = s;
      this.ready = true;
      if (!this.rp) {
        this.view = s;
        this.world?.snap(s);
      }
      api.runtimeStatus().then(
        (st) => {
          if (this.live.running === null) {
            this.live = { ...this.live, running: st.running };
            if (!this.rp) this.view = this.live;
            this.publish();
          }
        },
        () => {},
      );
      this.opening = 0;
      this.loadJury();
      this.customers = world.customers.map((c) => c.id);
      this.countFiles(this.customers);
      for (const c of this.customers) this.fetchCoverage(c);
      this.listen();
    } catch {
      this.link = "lost";
      this.retry = window.setTimeout(() => void this.boot(), 2500);
    }
    this.publish();
  }

  private listen() {
    this.source?.close();
    const src = new EventSource(`${API_URL}/api/events/stream?after=${this.live.lastId}`);
    this.source = src;
    src.onopen = () => {
      this.link = "open";
      this.publish();
    };
    src.onmessage = (m) => {
      let e: WorldEvent;
      try {
        e = JSON.parse(m.data);
      } catch {
        return;
      }
      this.take(e);
    };
    src.onerror = () => {
      // reconnect ourselves, from the last event we have seen
      src.close();
      if (this.source !== src) return;
      this.link = "lost";
      this.publish();
      clearTimeout(this.retry);
      this.retry = window.setTimeout(() => this.listen(), 1500);
    };
  }

  private customers: string[] = [];
  private juryTimer = 0;
  private coverageTimers = new Map<string, number>();

  /** What we have read of a customer's workspace, by folder and by supplier. Debounced: reads come in bursts. */
  private loadCoverage(cid: string, wait = 0) {
    clearTimeout(this.coverageTimers.get(cid));
    this.coverageTimers.set(
      cid,
      window.setTimeout(() => this.fetchCoverage(cid), wait),
    );
  }

  private fetchCoverage(cid: string) {
    this.opened(api.knowledgeCoverage(cid)).then(
      (k) => {
        if (typeof k?.indexed !== "number") return;
        this.live = seedIntake(this.live, cid, k);
        if (!this.rp) this.view = this.live;
        this.publish();
      },
      () => {},
    );
    this.opened(api.coverage(cid)).then(
      (c) => {
        if (!c?.totals) return;
        this.live = seedCoverage(this.live, c);
        if (!this.rp) {
          this.view = this.live;
          this.world?.snapKnowledge(this.live);
        }
        this.publish();
      },
      () => {},
    );
  }

  /** The evaluators and their calibration; eval.calibrated events keep it current after that. */
  private loadJury(again = false) {
    this.opened(api.evalStatus()).then(
      (r) => {
        if (!Array.isArray(r?.evaluators)) return;
        this.live = seedJury(this.live, r.evaluators);
        if (this.rp) this.rp.base = seedJury(this.rp.base, r.evaluators);
        else {
          this.view = this.live;
          // the first time it seats the jurors; later only the lamp and labels follow
          if (again) this.world?.refresh(this.live);
          else this.world?.snap(this.live);
        }
        this.publish();
      },
      () => {},
    );
  }

  /** How many files each customer has given us: the data room measures what we read against it. */
  private countFiles(customers: string[]) {
    for (const cid of customers)
      this.opened(api.workspaceFiles(cid)).then(
        (r) => {
          if (typeof r?.count !== "number") return;
          this.live = seedFiles(this.live, { [cid]: r.count });
          if (this.rp) this.rp.base = seedFiles(this.rp.base, { [cid]: r.count });
          else {
            this.view = this.live;
            this.world?.snapKnowledge(this.live);
          }
          this.publish();
        },
        () => {},
      );
  }

  /** A local, made-up event: a fractional id so it can never shadow a real one. */
  play(e: WorldEvent) {
    this.take({ ...e, id: this.live.lastId + 0.001 });
  }

  private take(e: WorldEvent) {
    if (typeof e?.id !== "number" || e.id <= this.live.lastId) return;
    const before = this.live;
    this.live = reduce(before, e);
    this.pushHistory(e);
    for (const fn of this.eventListeners) fn(e);
    if (e.type === "eval.calibrated" || (e.type === "overseer.woke" && Array.isArray(e.payload?.reasons) && e.payload.reasons.some((r: unknown) => String(r).startsWith("eval_alarm")))) {
      clearTimeout(this.juryTimer);
      this.juryTimer = window.setTimeout(() => this.loadJury(true), 1500);
    }
    if (e.type === "workspace.synced" && (e.payload?.added || e.payload?.removed) && e.customer_id) this.countFiles([e.customer_id]);
    const touchesCoverage = e.type === "workspace.synced" || e.type === "table.loaded" || e.type === "document.indexed" || e.type === "memory.added" || (e.type === "document.read" && e.payload?.first);
    if (touchesCoverage) for (const c of e.customer_id ? [e.customer_id] : this.customers) this.loadCoverage(c, e.type === "document.indexed" ? 8000 : 1500);
    if (this.rp) {
      this.publish(); // the timeline grows while a replay is shown
      return;
    }
    this.view = this.live;
    if (document.hidden) this.stale = true;
    else this.world?.apply(e, before, this.live);
    for (const fn of this.shownListeners) fn(e, this.live, 1);
    this.publish();
  }

  /* ---------- replay ---------- */

  /** Leave live: from here on the view plays the history, starting at `index` (the events before it folded). */
  private enterReplay(index: number, play: boolean) {
    if (!this.rp) {
      const keep = Object.values(this.live.places).filter((p) => p.kind === "hq" || p.kind === "jury"); // a replay grows the company from its first office
      const base = { ...seedFiles(seedPlaces(emptyState(), keep), this.live.files), jury: this.live.jury };
      // the history grows while we watch: the replay reads the same arrays, so it can play up to live
      this.rp = { events: this.history, at: this.historyAt, base, index: 0, clock: 0, speed: this.speed, playing: false, loading: false };
      this.world?.setSpeed(Math.min(this.speed, 16));
      this.rpLast = performance.now();
      cancelAnimationFrame(this.rpRaf);
      this.rpRaf = requestAnimationFrame(this.tick);
    }
    this.seekIndex(index, play);
  }

  /** Play the history from its first event. */
  startReplay() {
    if (!this.ready) return;
    this.enterReplay(0, true);
  }

  /** Go to event `index` of the history (0 = before the first): live when it is the end and we would play on. */
  seekIndex(index: number, play?: boolean) {
    const n = this.history.length;
    index = Math.max(0, Math.min(n, Math.round(index)));
    if (!this.rp) {
      if (index >= n && play !== false) return;
      return this.enterReplay(index, play ?? false);
    }
    const r = this.rp;
    if (index >= n && (play ?? r.playing)) return this.exitReplay();
    r.index = index;
    r.clock = index > 0 ? r.at[index - 1] : 0;
    this.view = fold(r.base, r.events.slice(0, index));
    this.world?.snap(this.view);
    if (play !== undefined) r.playing = play;
    this.publish();
  }

  /** Play or pause what is shown. Pausing live freezes the view where it is; playing catches up to live. */
  togglePlay() {
    if (!this.rp) return this.enterReplay(this.history.length, false);
    const r = this.rp;
    if (r.index >= r.events.length) return this.exitReplay();
    r.playing = !r.playing;
    this.rpLast = performance.now();
    this.publish();
  }

  private tick = (now: number) => {
    const r = this.rp;
    if (!r) return;
    this.rpRaf = requestAnimationFrame(this.tick);
    const dt = Math.min(0.1, (now - this.rpLast) / 1000);
    this.rpLast = now;
    if (!r.playing) return;
    r.clock += dt * r.speed;
    let moved = false;
    while (r.index < r.events.length && r.at[r.index] <= r.clock) {
      const e = r.events[r.index++];
      const before = this.view;
      this.view = reduce(before, e);
      if (!document.hidden) this.world?.apply(e, before, this.view);
      else this.stale = true;
      for (const fn of this.shownListeners) fn(e, this.view, r.speed);
      moved = true;
    }
    // played up to the newest event: that is live
    if (r.playing && r.index >= r.events.length) return this.exitReplay();
    if (moved) this.publish();
  };

  toggleReplay() {
    this.togglePlay();
  }

  setSpeed(x: number) {
    this.speed = x;
    if (this.rp) {
      this.rp.speed = x;
      this.world?.setSpeed(Math.min(x, 16));
    }
    this.publish();
  }

  get playSpeed() {
    return this.speed;
  }

  /** Jump to a point in the history (0..1). */
  seek(frac: number, play?: boolean) {
    this.seekIndex(Math.min(1, Math.max(0, frac)) * this.history.length, play);
  }

  exitReplay() {
    cancelAnimationFrame(this.rpRaf);
    this.rp = null;
    this.view = this.live;
    this.world?.setSpeed(1);
    this.world?.snap(this.live);
    this.publish();
  }

  /* ---------- the clock of the real company ---------- */

  async setRunning(run: boolean) {
    try {
      const st = run ? await api.resume() : await api.pause();
      this.live = { ...this.live, running: !!st.running };
      if (!this.rp) this.view = this.live;
      this.publish();
    } catch {
      /* the status stays as it was */
    }
  }
}

export const director = new Director();

// Development only: play a made-up event through the live view, to see how the world shows it.
// It never reaches the backend, and the next reload forgets it.
if (import.meta.env.DEV) (window as unknown as { __play: (e: WorldEvent) => void }).__play = (e) => director.play(e);
// the pitch recorder (docs/pitch/record) seeks the replay to a moment; dev builds only
if (import.meta.env.DEV) (window as unknown as { __director: Director }).__director = director;
