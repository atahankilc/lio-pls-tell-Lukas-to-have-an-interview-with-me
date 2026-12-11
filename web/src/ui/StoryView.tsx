/* Following one case: the world draws its path, this file draws the card for the current beat
   (right) and the strip to play the story (bottom). The timeline comes from the backend; the
   grouping into beats is ours. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type CaseTimeline, type TimelineStep } from "../api";
import type { World } from "../scene/World";
import { money, nameOf, placeOfCase, type WorldState } from "../state";
import { BEAT_COLOR, BEAT_LABEL, beatsOf, gap, type Beat } from "./caseStory";
import { placeName, clock } from "./describe";
import { Icon } from "./Icon";
import { Shell, type Open } from "./Panels";

const BEAT_SECONDS = 3.6;

function when(ts: string): string {
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

function Step({ s, state, onOpen }: { s: TimelineStep; state: WorldState; onOpen: Open }) {
  const [more, setMore] = useState(false);
  const detail = s.detail || "";
  const long = detail.length > 320;
  const sources = s.refs?.sources ?? [];
  const [allSources, setAllSources] = useState(false);
  const shown = allSources ? sources : sources.slice(0, 6);
  return (
    <li className={`story-step k-${s.kind}`}>
      <div className="row-top">
        <time>{clock(s.ts)}</time>
        <span className="st">{s.kind.replace(/_/g, " ")}</span>
        {s.actor && s.actor !== "system" && (
          <span className="who-line">
            {s.actor_name || nameOf(state, s.actor)}
            {s.target && <> → {s.target_name || nameOf(state, s.target)}</>}
          </span>
        )}
      </div>
      {s.title && <p className="row-title">{s.title}</p>}
      {detail && (
        <p className="story-detail">
          {long && !more ? detail.slice(0, 300).trimEnd() + "…" : detail}
          {long && (
            <button className="linkish" onClick={() => setMore((v) => !v)}>
              {more ? " less" : " more"}
            </button>
          )}
        </p>
      )}
      {sources.length > 0 && (
        <ul className="sources">
          {shown.map((x) => (
            <li key={x}>
              <Icon name="doc" size={12} />
              <span title={x}>{x}</span>
            </li>
          ))}
          {sources.length > 6 && (
            <li>
              <button className="linkish" onClick={() => setAllSources((v) => !v)}>
                {allSources ? "fewer" : `${sources.length - 6} more sources`}
              </button>
            </li>
          )}
        </ul>
      )}
      <p className="story-links">
        {s.refs?.trace_url && (
          <a className="trace small" href={s.refs.trace_url} target="_blank" rel="noreferrer">
            <Icon name="link" size={12} />
            Trace
          </a>
        )}
        {s.refs?.thread_id != null && (
          <button className="linkish" onClick={() => onOpen({ kind: "mail", tab: "threads", threadId: s.refs!.thread_id! })}>
            Mail thread #{s.refs.thread_id}
          </button>
        )}
        {s.refs?.draft_id != null && (
          <button className="linkish" onClick={() => onOpen({ kind: "mail", draftId: s.refs!.draft_id! })}>
            Draft #{s.refs.draft_id}
          </button>
        )}
      </p>
    </li>
  );
}

export function CaseStory({ caseId, state, world, onOpen, onClose, beatHook }: {
  caseId: number;
  state: WorldState;
  world: World | null;
  onOpen: Open;
  onClose: () => void;
  beatHook: React.MutableRefObject<((i: number) => void) | null>;
}) {
  const [tl, setTl] = useState<CaseTimeline | null>(null);
  const [failed, setFailed] = useState(false);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const ac = new AbortController();
    setTl(null);
    setFailed(false);
    api.caseTimeline(caseId).then(
      (t) => !ac.signal.aborted && setTl(t),
      () => !ac.signal.aborted && setFailed(true),
    );
    return () => ac.abort();
  }, [caseId]);

  const beats: Beat[] = useMemo(() => {
    if (!tl) return [];
    const s = stateRef.current;
    const c = s.cases[caseId];
    const casePlace = c ? placeOfCase(s, c) : tl.places.find((p) => p.startsWith("customer:")) || "hq";
    return beatsOf(tl, casePlace, (id) => (id === "human" ? "you" : nameOf(s, id)));
  }, [tl, caseId]);

  // the world draws the path while this is open
  useEffect(() => {
    if (!world || !tl || !beats.length) return;
    const places = [...new Set([...tl.places, ...beats.map((b) => b.place)])];
    world.follow({ caseId, beats, places, participants: tl.participants });
    world.focusBeat(0, false);
    setIndex(0);
    return () => world.follow(null);
  }, [world, tl, beats, caseId]);

  const go = useCallback(
    (i: number, act = true) => {
      if (!beats.length) return;
      const k = Math.max(0, Math.min(beats.length - 1, i));
      setIndex(k);
      world?.focusBeat(k, act);
    },
    [beats, world],
  );

  useEffect(() => {
    beatHook.current = (i) => {
      setPlaying(false);
      go(i);
    };
    return () => {
      beatHook.current = null;
    };
  }, [go, beatHook]);

  // playing: one beat after another, outcomes held a little longer
  useEffect(() => {
    if (!playing || !beats.length) return;
    if (index >= beats.length - 1) {
      setPlaying(false);
      return;
    }
    const b = beats[index];
    const big = b.kind === "email_in" || b.kind === "discovered" || b.kind === "status";
    const t = window.setTimeout(() => go(index + 1), (BEAT_SECONDS + (big ? 1.4 : 0)) * 1000);
    return () => clearTimeout(t);
  }, [playing, index, beats, go]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input, textarea")) return;
      if (e.key === "ArrowRight") go(index + 1);
      else if (e.key === "ArrowLeft") go(index - 1);
      else if (e.key === " ") {
        e.preventDefault();
        setPlaying((v) => !v);
      } else return;
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, index]);

  const c = tl?.case;
  const b = beats[index];
  const prev = beats[index - 1];
  const title = c ? `Case ${c.id}` : `Case ${caseId}`;
  const sub = c ? `${c.status.replace(/_/g, " ")}${c.value_amount != null ? ` · ${money(c.value_amount, c.value_currency)}` : ""}` : failed ? "Could not load the story" : "Loading the story…";

  return (
    <>
      <Shell title={title} sub={sub} onClose={onClose} onBack={() => onOpen({ kind: "cases", caseId })}>
        {c && <section className="story-case"><p className="row-title">{c.title}</p></section>}
        {failed && <section><p>The backend has no story for this case yet.</p></section>}
        {b && (
          <section className="story-card">
            <div className="beat-head">
              <span className="beat-kind" style={{ background: BEAT_COLOR[b.kind] }}>{BEAT_LABEL[b.kind]}</span>
              <span className="beat-pos">
                {index + 1} of {beats.length}
              </span>
              <span className="beat-when">
                {when(b.start)}
                {prev && <em> · {gap(prev.end, b.start)}</em>}
              </span>
            </div>
            <h3 className="beat-title">{b.title}</h3>
            <p className="beat-meta">
              {placeName(state, b.place)}
              {b.steps.length > 1 && ` · ${b.steps.length} steps`}
            </p>
            <ol className="story-steps">
              {b.steps.map((s, i) => (
                <Step key={`${index}-${i}`} s={s} state={state} onOpen={onOpen} />
              ))}
            </ol>
          </section>
        )}
      </Shell>
      {beats.length > 0 && (
        <div className="story-strip label" role="group" aria-label="Play the case">
          <div className="story-controls">
            <button className="iconbtn" onClick={() => go(index - 1)} disabled={index === 0} aria-label="Previous step">
              <Icon name="back" />
            </button>
            <button className="iconbtn play" onClick={() => setPlaying((v) => !v)} aria-label={playing ? "Pause" : "Play"}>
              <Icon name={playing ? "pause" : "play"} />
            </button>
            <button className="iconbtn fwd" onClick={() => go(index + 1)} disabled={index >= beats.length - 1} aria-label="Next step">
              <Icon name="back" />
            </button>
          </div>
          <div className="story-track">
            <div className="ticks">
              {beats.map((x) => (
                <button
                  key={x.index}
                  className={`tick${x.index === index ? " on" : ""}${x.index < index ? " past" : ""}`}
                  style={{ background: BEAT_COLOR[x.kind] }}
                  onClick={() => {
                    setPlaying(false);
                    go(x.index);
                  }}
                  title={`${x.index + 1}. ${BEAT_LABEL[x.kind]}: ${x.title}`}
                  aria-label={`Step ${x.index + 1}: ${x.title}`}
                />
              ))}
            </div>
            <p className="story-now">
              <b>{BEAT_LABEL[b.kind]}</b> {b.title}
            </p>
          </div>
          <button className="btn exit" onClick={onClose}>
            Back to the company
          </button>
        </div>
      )}
    </>
  );
}
