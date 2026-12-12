/* What the panels share: where a link points, the panel shell, and live reloading on events. */
import { useEffect, useRef, type ReactNode } from "react";
import { director } from "../director";
import { Icon } from "./Icon";

export type PanelState =
  | { kind: "story"; caseId: number }
  | { kind: "agent"; id: string }
  | { kind: "cases"; caseId?: number };

export type Open = (p: PanelState) => void;

/** Reload `load` now and again (debounced) whenever an event of interest arrives. */
export function useLive(load: (signal: AbortSignal) => void, interested: (type: string) => boolean) {
  useEffect(() => {
    const ac = new AbortController();
    load(ac.signal);
    let timer = 0;
    const off = director.onEvent((e) => {
      if (!interested(e.type)) return;
      clearTimeout(timer);
      timer = window.setTimeout(() => load(ac.signal), 400);
    });
    return () => {
      ac.abort();
      off();
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);
}

export function Shell({ title, sub, onClose, onBack, children, foot, mark }: { title: string; sub?: ReactNode; onClose: () => void; onBack?: () => void; children: ReactNode; foot?: ReactNode; mark?: ReactNode }) {
  const close = useRef<HTMLButtonElement>(null);
  useEffect(() => close.current?.focus({ preventScroll: true }), []);
  return (
    <aside className="inspector label" aria-label={title}>
      <header>
        {onBack && (
          <button className="iconbtn" onClick={onBack} aria-label="Back">
            <Icon name="back" size={16} />
          </button>
        )}
        {mark}
        <div className="who">
          <h2 className={title.length > 30 ? "long" : ""}>{title}</h2>
          {sub && <p>{sub}</p>}
        </div>
        <button ref={close} className="iconbtn" onClick={onClose} aria-label="Close">
          <Icon name="close" size={16} />
        </button>
      </header>
      <div className="scroll">{children}</div>
      {foot}
    </aside>
  );
}
