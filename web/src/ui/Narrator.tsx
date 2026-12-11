/* The narrator: one line at the bottom that says, in plain words, what just happened.
   An outcome stays up long enough to read; activity only fills the gaps; when nothing
   happens it says where the company stands. */
import { useEffect, useRef, useState } from "react";
import { director } from "../director";
import type { WorldTarget } from "../scene/World";
import type { WorldState } from "../state";
import { narrate, standing, type Line } from "./narrate";

const HOLD = [0, 2.2, 3.2, 4.2, 5, 6.5]; // seconds a line of each weight stays up, at 1x

export function Narrator({ state, onOpen, log, onLog }: { state: WorldState; onOpen: (t: WorldTarget) => void; log: boolean; onLog: () => void }) {
  const [line, setLine] = useState<(Line & { at: number; hold: number }) | null>(null);
  const cur = useRef(line);
  cur.current = line;
  const queue = useRef<(Line & { hold: number })[]>([]);

  useEffect(() => {
    const show = (l: Line & { hold: number }) => setLine({ ...l, at: performance.now() });
    const off = director.onShown((e, after, speed) => {
      const l = narrate(e, after);
      if (!l) return;
      const hold = (HOLD[l.weight] * 1000) / Math.max(1, Math.sqrt(speed));
      const c = cur.current;
      const age = c ? performance.now() - c.at : Infinity;
      if (!c || age > c.hold || l.weight > c.weight) {
        show({ ...l, hold });
        return;
      }
      if (l.weight <= 1) return; // activity never waits in line
      const q = queue.current;
      q.push({ ...l, hold });
      // keep the three that matter most, in arrival order
      while (q.length > 3) {
        let low = 0;
        q.forEach((x, i) => x.weight < q[low].weight && (low = i));
        q.splice(low, 1);
      }
    });
    const timer = window.setInterval(() => {
      const c = cur.current;
      if (!c) return;
      if (performance.now() - c.at < c.hold) return;
      const next = queue.current.shift();
      if (next) show(next);
      else if (performance.now() - c.at > c.hold + 14000) setLine(null); // long quiet: back to the standing line
    }, 250);
    return () => {
      off();
      clearInterval(timer);
    };
  }, []);

  const text = line?.text ?? standing(state);
  return (
    <div className={`narrator label tone-${line?.tone ?? "quiet"}`} aria-live="polite">
      {line?.target ? (
        <button key={line.id} className="say" onClick={() => onOpen(line.target!)} title="Open the whole story">
          {text}
        </button>
      ) : (
        <p key={line?.id ?? "standing"} className="say">
          {text}
        </p>
      )}
      <button className={`log-toggle${log ? " on" : ""}`} onClick={onLog} aria-pressed={log} title="Show the list of recent events">
        Log
      </button>
    </div>
  );
}
