/* The timeline under the world, like a video editor's: the whole history from the first event to now.
   Moments worth a look sit on it as icons; the strip under them shows how busy each stretch was.
   Click or drag anywhere to go there (a replay from that point); play runs forward at the chosen speed
   and becomes live again when it reaches the newest event. */
import { useEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import type { WorldEvent } from "../api";
import { SPEEDS, director, type Snapshot } from "../director";
import { caseFamily } from "../state";
import { Icon } from "./Icon";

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

const COL = 18; // px per icon slot
const BARS = 2; // px per activity bar

function when(ts: string | undefined) {
  if (!ts) return "";
  const d = new Date(ts);
  const today = new Date();
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === today.toDateString() ? time : `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${time}`;
}

export function Timeline({ snap }: { snap: Snapshot }) {
  const track = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  const [hover, setHover] = useState<number | null>(null); // a position on the track (px) under the pointer
  const dragging = useRef(false);
  const h = director.getHistory();
  const n = h.events.length;
  const total = n ? h.at[n - 1] : 1;

  useEffect(() => {
    const el = track.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // the moments, one icon per slot: the highest-ranked wins, the rest are counted in its tooltip
  const { slots, bars, peak } = useMemo(() => {
    const cols = Math.max(1, Math.floor(width / COL));
    const slots: { i: number; m: Moment; more: Moment[] }[] = new Array(cols);
    const nb = Math.max(1, Math.floor(width / BARS));
    const bars = new Array<number>(nb).fill(0);
    for (let i = 0; i < n; i++) {
      const x = h.at[i] / total;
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
    // the history only grows: its version says when to count again
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [h.version, width, total]);

  const r = snap.replay;
  const live = !r;
  const index = r ? r.index : n;
  const head = n ? (index > 0 ? h.at[index - 1] / total : 0) : 1;
  const playing = r ? r.playing : true;
  const speed = r ? r.speed : director.playSpeed;

  /** The event index at a point of the track: the first event at or after it. */
  const indexAt = (px: number) => {
    const t = Math.max(0, Math.min(1, px / Math.max(1, width))) * total;
    let lo = 0, hi = n;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (h.at[mid] < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  };
  const pxOf = (e: RPointerEvent) => e.clientX - (track.current?.getBoundingClientRect().left ?? 0);

  const seekPx = (px: number, play?: boolean) => director.seekIndex(indexAt(px), play);
  let raf = useRef(0);
  const onDown = (e: RPointerEvent<HTMLDivElement>) => {
    if (!n || !snap.ready) return;
    dragging.current = true;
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

  const hoverAt = hover != null && n ? h.events[Math.min(n - 1, indexAt(hover))] : null;
  const firstTs = h.events[0]?.ts;
  const headTs = live ? h.events[n - 1]?.ts : r?.ts ?? firstTs;
  const ticks = [0.25, 0.5, 0.75].map((f) => ({ f, ts: n ? h.events[Math.min(n - 1, indexAt(f * width))]?.ts : undefined }));

  return (
    <div className={`timeline${live ? " is-live" : ""}`} role="group" aria-label="Timeline">
      <div className="tl-controls">
        <button className="tl-play" onClick={() => director.togglePlay()} disabled={!snap.ready || !n} aria-label={playing ? "Pause" : "Play"} title={playing ? (live ? "Freeze the view here" : "Pause") : "Play from here"}>
          <Icon name={playing ? "pause" : "play"} size={18} />
        </button>
        <div className="tl-speeds" role="group" aria-label="Speed">
          {SPEEDS.map((x) => (
            <button key={x} className={x === speed ? "on" : ""} onClick={() => director.setSpeed(x)} aria-pressed={x === speed} title={live ? `Play at ${x}x when you go back in time` : `Play at ${x}x`}>
              {x}x
            </button>
          ))}
        </div>
        <div className="tl-clock">{headTs ? when(headTs) : "No history yet"}</div>
      </div>

      <div className="tl-track" ref={track} onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerLeave={() => setHover(null)}>
        <div className="tl-moments">
          {slots.map((s) => (
            <button
              key={s.c}
              className={`tl-moment tone-${s.m.tone}`}
              style={{ left: s.c * COL }}
              onPointerDown={(e) => e.stopPropagation()}
              onClick={() => director.seekIndex(Math.max(0, s.i - 3), true)}
              title={[s.m.text, ...s.more.slice(0, 4).map((m) => m.text), s.more.length > 4 ? `and ${s.more.length - 4} more` : ""].filter(Boolean).join("\n")}
              aria-label={s.m.text}
            >
              <Icon name={s.m.icon} size={12} />
              {s.more.length > 0 && <i className="tl-more" aria-hidden="true" />}
            </button>
          ))}
        </div>
        <div className="tl-lane">
          <div className="tl-bars" aria-hidden="true">
            {bars.map((b, i) => (b ? <i key={i} style={{ left: i * BARS, height: `${Math.max(12, (b / peak) * 100)}%` }} /> : null))}
          </div>
          <div className="tl-played" style={{ width: `${head * 100}%` }} />
          {ticks.map((t) => (t.ts ? <span key={t.f} className="tl-tick" style={{ left: `${t.f * 100}%` }}>{when(t.ts)}</span> : null))}
        </div>
        <div className="tl-head" style={{ left: `${head * 100}%` }} aria-hidden="true" />
        {hover != null && hoverAt && !dragging.current && (
          <div className="tl-hover" style={{ left: hover }}>
            {when(hoverAt.ts)}
          </div>
        )}
      </div>

      <button className={`tl-live${live ? " on" : ""}`} onClick={() => director.exitReplay()} disabled={live} title={live ? "You are watching live" : "Back to live"}>
        <i aria-hidden="true" />
        Live
      </button>
    </div>
  );
}
