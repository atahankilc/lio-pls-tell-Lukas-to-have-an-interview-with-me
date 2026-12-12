/* The timeline under the world, like a video editor's: the whole history from the first event to now.
   Moments worth a look sit on it as icons; the strip under them shows how busy each stretch was.
   Click or drag anywhere to go there (a replay from that point); play runs forward at the chosen speed
   and becomes live again when it reaches the newest event. */
import { useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import type { WorldEvent } from "../api";
import { SPEEDS, director, type Snapshot } from "../director";
import { caseFamily } from "../state";
import { Icon } from "./Icon";
import { RunSwitch } from "./Hud";

type Tone = "signal" | "good" | "money" | "ours" | "plain";

interface Moment {
  icon: string;
  tone: Tone;
  rank: number; // the higher, the more it wins a crowded spot
  text: string;
}

const FAMILY_TONE: Record<string, Tone> = { money: "money", supply: "signal", quality: "ours", contract: "ours", other: "plain" };

/** What on the timeline is worth an icon: told apart by event type and payload, never by a name or id. */
function momentOf(e: WorldEvent): Moment | null {
  const p = e.payload || {};
  switch (e.type) {
    case "case.opened": {
      const fam = caseFamily(String(p.case_type ?? p.type ?? ""));
      return { icon: "case", tone: FAMILY_TONE[fam] ?? "plain", rank: 5, text: `Case opened: ${String(p.title ?? "").slice(0, 80) || `#${p.case_id}`}` };
    }
    case "case.updated": {
      const st = String(p.status ?? "");
      if (/resolv|closed|done/.test(st)) return { icon: "check", tone: "good", rank: 6, text: `Case #${p.case_id} ${st.replace(/_/g, " ")}` };
      return null;
    }
    case "approval.requested":
      return { icon: "decide", tone: "signal", rank: 7, text: `Decision asked: ${String(p.question ?? "").slice(0, 90)}` };
    case "approval.decided":
      return { icon: "decide", tone: p.status === "approved" ? "good" : "plain", rank: 4, text: `Decision ${String(p.status ?? "made")}` };
    case "email.draft_created":
      return String(p.reviewer || "human") === "human" ? { icon: "inbox", tone: "signal", rank: 6, text: `Draft held for you: ${String(p.subject ?? "").slice(0, 80)}` } : null;
    case "email.received":
      return { icon: "mail", tone: "plain", rank: 3, text: `Reply from ${String(p.from_name ?? p.party ?? "").slice(0, 40)}: ${String(p.subject ?? "").slice(0, 60)}` };
    case "mail.checked":
      return p.verdict === "pass" ? null : { icon: "stop", tone: "signal", rank: 5, text: `Mail stopped: ${String(p.reasons ?? "").slice(0, 90)}` };
    case "decision.batch_sent":
      return { icon: "send", tone: "ours", rank: 4, text: `${Array.isArray(p.approval_ids) ? p.approval_ids.length : ""} decision requests sent together` };
    case "agent.hired":
      return { icon: "person", tone: "ours", rank: 8, text: `Hired: ${String(p.agent?.name ?? "an agent")}` };
    case "agent.fired":
      return { icon: "person", tone: "signal", rank: 8, text: "An agent was let go" };
    case "overseer.woke":
      return Array.isArray(p.reasons) && p.reasons.some((r: unknown) => String(r).startsWith("eval_alarm")) ? { icon: "alert", tone: "signal", rank: 9, text: "A judge raised an alarm" } : null;
    case "eval.calibrated":
      return { icon: "manage", tone: p.calibrated ? "good" : "plain", rank: 3, text: `Judge ${String(p.judge ?? "").replace(/_/g, " ")} ${p.calibrated ? "calibrated" : "still in training"}` };
    case "workspace.synced": {
      const n = (Number(p.added) || 0) + (Number(p.changed) || 0) + (Number(p.removed) || 0);
      return n ? { icon: "folder", tone: "plain", rank: 2, text: `New data: ${n} file${n === 1 ? "" : "s"}` } : null;
    }
    case "knowledge.updated":
      return p.what === "standing_instruction" || p.what === "experience" ? { icon: "memory", tone: "ours", rank: 2, text: `Learned: ${String(p.statement ?? "").slice(0, 90)}` } : null;
    default:
      return null;
  }
}

const COL = 28; // px per icon slot
const BARS = 3; // px per activity bar

function when(ts: string | number | undefined) {
  if (ts === undefined || ts === "") return "";
  const d = new Date(ts);
  const today = new Date();
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === today.toDateString() ? time : `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${time}`;
}

/* How much of the calendar the track shows. A day first; wider when you want to see further back. */
const HOUR = 3_600_000, DAY = 24 * HOUR;
const SCALES = [
  { key: "day", label: "Day", span: DAY },
  { key: "week", label: "Week", span: 7 * DAY },
] as const;
type ScaleKey = (typeof SCALES)[number]["key"];

/** Tick marks for a window: every three hours for a day, every day for a week. */
function ticksFor(start: number, end: number, key: ScaleKey): { t: number; text: string }[] {
  const out: { t: number; text: string }[] = [];
  const d = new Date(start);
  if (key === "day") {
    d.setMinutes(0, 0, 0);
    d.setHours(Math.ceil(d.getHours() / 3) * 3);
    for (; d.getTime() <= end; d.setHours(d.getHours() + 3))
      out.push({ t: d.getTime(), text: d.getHours() === 0 ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : `${String(d.getHours()).padStart(2, "0")}:00` });
  } else {
    d.setHours(24, 0, 0, 0);
    for (; d.getTime() <= end; d.setDate(d.getDate() + 1)) out.push({ t: d.getTime(), text: d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }) });
  }
  return out;
}

const clamp01 = (x: number) => Math.max(0, Math.min(1, x));

export function Timeline({ snap }: { snap: Snapshot }) {
  const track = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  const [hover, setHover] = useState<number | null>(null); // a position on the track (px) under the pointer
  const [scale, setScale] = useState<ScaleKey>("day");
  const [end, setEnd] = useState<number | null>(null); // the window's right edge; null follows now
  const dragging = useRef(false);
  const h = director.getHistory();
  const n = h.events.length;

  useEffect(() => {
    const el = track.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // when each event happened (ms): the axis is the calendar
  const ms = useMemo(() => h.events.map((e) => Date.parse(e.ts) || 0), [h.version]); // eslint-disable-line react-hooks/exhaustive-deps

  const span = SCALES.find((x) => x.key === scale)!.span;
  const now = Math.max(Date.now(), n ? ms[n - 1] : 0);
  const r = snap.replay;
  const live = !r;
  const index = r ? r.index : n;
  const headMs = n ? (live ? now : index > 0 ? ms[index - 1] : ms[0]) : now;

  // the window follows now, or the playhead when it walks out of view
  const right = end ?? now;
  const winEnd = Math.min(now + span * 0.02, right);
  const winStart = winEnd - span;
  useEffect(() => {
    if (end === null || dragging.current) return;
    if (headMs < winStart || headMs > winEnd) setEnd(Math.min(now, headMs + span * 0.75) >= now - span * 0.02 ? null : headMs + span * 0.75);
  }, [headMs, winStart, winEnd]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (live) setEnd(null);
  }, [live]);

  const xOf = (t: number) => ((t - winStart) / span) * width;
  const first = (t: number) => {
    let lo = 0, hi = n;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (ms[mid] < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  };

  // the moments in view, one icon per slot: the highest-ranked wins, the rest are counted in its tooltip
  const { slots, bars, peak } = useMemo(() => {
    const cols = Math.max(1, Math.floor(width / COL));
    const slots: { i: number; m: Moment; more: Moment[] }[] = new Array(cols);
    const nb = Math.max(1, Math.floor(width / BARS));
    const bars = new Array<number>(nb).fill(0);
    for (let i = first(winStart); i < n && ms[i] <= winEnd; i++) {
      const x = (ms[i] - winStart) / span;
      bars[Math.min(nb - 1, Math.floor(x * nb))]++;
      const m = momentOf(h.events[i]);
      if (!m) continue;
      const c = Math.min(cols - 1, Math.floor(x * cols));
      const s = slots[c];
      if (!s) slots[c] = { i, m, more: [] };
      else if (m.rank > s.m.rank) slots[c] = { i, m, more: [s.m, ...s.more] };
      else s.more.push(m);
    }
    return { slots: slots.map((s, c) => (s ? { ...s, c } : null)).filter(Boolean) as { i: number; m: Moment; more: Moment[]; c: number }[], bars, peak: Math.max(1, ...bars) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [h.version, width, Math.round(winStart / 60000), span]);

  const head = clamp01((headMs - winStart) / span);
  const playing = r ? r.playing : true;
  const speed = r ? r.speed : director.playSpeed;

  /** The event index at a point of the track: the first event at or after that moment. */
  const indexAt = (px: number) => first(winStart + Math.max(0, Math.min(1, px / Math.max(1, width))) * span);
  const pxOf = (e: RPointerEvent) => e.clientX - (track.current?.getBoundingClientRect().left ?? 0);

  const seekPx = (px: number, play?: boolean) => director.seekIndex(indexAt(px), play);
  const pan = (dir: -1 | 1) => {
    const next = winEnd + dir * span * 0.8;
    setEnd(next >= now ? null : Math.max(next, (n ? ms[0] : now) + span * 0.2));
  };
  /** Replay from the first event, with the window opened at the start so the playhead is in view. */
  const fromStart = () => {
    if (!n) return;
    setEnd(Math.min(now, ms[0] + span * 0.98));
    director.startReplay();
  };
  const raf = useRef(0);
  const onDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (!n || !snap.ready) return;
    dragging.current = true;
    if (end === null) setEnd(winEnd); // hold the window still while you drag in it
    e.currentTarget.setPointerCapture(e.pointerId);
    seekPx(pxOf(e), false);
  };
  const onMove = (e: RPointerEvent<HTMLDivElement>) => {
    const px = pxOf(e);
    setHover(px);
    if (!dragging.current) return;
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(() => seekPx(px, false));
  };
  const onUp = (e: RPointerEvent<HTMLDivElement>) => {
    if (!dragging.current) return;
    dragging.current = false;
    cancelAnimationFrame(raf.current);
    seekPx(pxOf(e), true);
  };

  const hoverMs = hover != null ? winStart + (hover / Math.max(1, width)) * span : null;
  const headTs = live ? now : r?.ts ?? h.events[0]?.ts;
  const ticks = ticksFor(winStart, winEnd, scale);
  const before = n > 0 && ms[0] < winStart, after = winEnd < now - span * 0.03;

  return (
    <div className={`timeline${live ? " is-live" : ""}`} role="group" aria-label="Timeline" id="bottom-timeline">
      <div className="tl-controls">
        <button className="tl-play" onClick={() => director.togglePlay()} disabled={!snap.ready || !n} aria-label={playing ? "Pause" : "Play"} title={playing ? (live ? "Freeze the view here" : "Pause") : "Play from here"}>
          <Icon name={playing ? "pause" : "play"} size={22} />
        </button>
        <div className="tl-speeds" role="group" aria-label="Speed">
          {SPEEDS.map((x) => (
            <button key={x} className={x === speed ? "on" : ""} onClick={() => director.setSpeed(x)} aria-pressed={x === speed} title={live ? `Play at ${x}x when you go back in time` : `Play at ${x}x`}>
              {x}x
            </button>
          ))}
        </div>
        <div className="tl-row">
          <button className="tl-start" onClick={fromStart} disabled={!snap.ready || !n} title="Replay the company from its first event">
            <Icon name="replay" size={16} />
            From the start
          </button>
          <div className="tl-clock">{headTs ? when(headTs) : "No history yet"}</div>
        </div>
      </div>

      <div className="tl-window">
        <div className="tl-scales" role="group" aria-label="How much time the timeline shows">
          {SCALES.map((x) => (
            <button key={x.key} className={x.key === scale ? "on" : ""} aria-pressed={x.key === scale} onClick={() => setScale(x.key)}>
              {x.label}
            </button>
          ))}
        </div>
        <div className="tl-pan">
          <button onClick={() => pan(-1)} disabled={!before} aria-label="Earlier" title="Earlier">
            ‹
          </button>
          <button onClick={() => pan(1)} disabled={!after} aria-label="Later" title="Later">
            ›
          </button>
        </div>
      </div>

      <div className="tl-track" ref={track} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={() => setHover(null)}>
        <div className="tl-moments">
          {slots.map((s) => (
            <button
              key={s.c}
              className={`tl-moment tone-${s.m.tone}`}
              style={{ left: s.c * COL + (COL - 26) / 2 }}
              onPointerDown={(e) => e.stopPropagation()}
              onClick={() => director.seekIndex(Math.max(0, s.i - 3), true)}
              title={[s.m.text, ...s.more.slice(0, 4).map((m) => m.text), s.more.length > 4 ? `and ${s.more.length - 4} more` : ""].filter(Boolean).join("\n")}
              aria-label={s.m.text}
            >
              <Icon name={s.m.icon} size={16} />
              {s.more.length > 0 && <i className="tl-more" aria-hidden="true" />}
            </button>
          ))}
        </div>
        <div className="tl-lane">
          <div className="tl-bars" aria-hidden="true">
            {bars.map((b, i) => (b ? <i key={i} style={{ left: i * BARS, height: `${Math.max(12, (b / peak) * 100)}%` }} /> : null))}
          </div>
          <div className="tl-played" style={{ width: `${head * 100}%` }} />
          {ticks.map((t) => (
            <span key={t.t} className="tl-tick" style={{ left: xOf(t.t) }}>
              {t.text}
            </span>
          ))}
        </div>
        <div className="tl-head" style={{ left: `${head * 100}%` }} aria-hidden="true" />
        {hoverMs != null && !dragging.current && (
          <div className="tl-hover" style={{ left: hover! }}>
            {when(hoverMs)}
          </div>
        )}
      </div>

      <button className={`tl-live${live ? " on" : ""}`} onClick={() => director.exitReplay()} disabled={live} title={live ? "You are watching live" : "Back to live"}>
        <i aria-hidden="true" />
        Live
      </button>

      {/* the real company, not the view of it: whether the agents take (paid) turns */}
      <RunSwitch snap={snap} />
    </div>
  );
}
