/* The news bar above the timeline: what the agents did, newest first, in plain words.
   A new line slides in at the left and pushes the older ones right; the oldest fall off the end.
   It replays with the timeline: going back in time shows the news of that moment. */
import { useEffect, useState } from "react";
import { director } from "../director";
import type { WorldTarget } from "../scene/World";
import type { WorldState } from "../state";
import { narrate, standing, type Line } from "./narrate";

const KEEP = 40;
const FRESH = 8; // a line already among the newest few is not news again (agents repeat their status)

type Item = Line & { eventId: number; ts: string };

function clock(ts: string) {
  return new Date(ts).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

/** The latest lines worth reading, taken from the end of the history (on load, and after a jump in time). */
function recent(upTo: number, s: WorldState): Item[] {
  const { events } = director.getHistory();
  const out: Item[] = [];
  for (let i = events.length - 1; i >= 0 && out.length < KEEP; i--) {
    const e = events[i];
    if (e.id > upTo) continue;
    const l = narrate(e, s);
    // walking back in time: keep the newest copy of a line that repeats close together
    if (l && !out.slice(-FRESH).some((x) => x.text === l.text)) out.push({ ...l, eventId: e.id, ts: e.ts });
  }
  return out;
}

export function NewsBar({ state, onOpen }: { state: WorldState; onOpen: (t: WorldTarget) => void }) {
  const [items, setItems] = useState<Item[]>([]);

  useEffect(
    () =>
      director.onShown((e, after) => {
        const l = narrate(e, after);
        if (!l) return;
        // a repeat moves to the front with its new time instead of showing twice
        setItems((xs) => [{ ...l, eventId: e.id, ts: e.ts }, ...xs.filter((x, i) => i >= FRESH || x.text !== l.text)].slice(0, KEEP));
      }),
    [],
  );

  // a jump in time (or the first load): the news is what was new at that moment
  const upTo = state.lastId;
  useEffect(() => {
    setItems((xs) => {
      if (xs.length && xs[0].eventId <= upTo && upTo - xs[0].eventId < 50) return xs;
      return recent(upTo, state);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [upTo]);

  const shown = items.filter((x) => x.eventId <= upTo);
  return (
    <div className="newsbar" aria-live="polite" aria-label="What the agents did, newest first">
      <ol
        className="news"
        onWheel={(e) => {
          // the bar holds the last 40 lines; the wheel scrolls back through them
          const el = e.currentTarget;
          el.scrollLeft += Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
        }}
      >
        {shown.length === 0 && <li className="news-item quiet">{standing(state)}</li>}
        {shown.map((x, i) => (
          <li key={`${x.eventId}-${x.id}`} className={`news-item tone-${x.tone}${i === 0 ? " fresh" : ""}${x.weight >= 4 ? " big" : ""}`}>
            <time>{clock(x.ts)}</time>
            {x.target ? (
              <button onClick={() => onOpen(x.target!)} title="Open it">
                {x.text}
              </button>
            ) : (
              <span>{x.text}</span>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
