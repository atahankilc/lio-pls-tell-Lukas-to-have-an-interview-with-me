/* The floating cards over the world: one in each top corner, each with tabs in its head. A card folds to
   its head so the world stays in view; clicking the open tab folds it, another tab switches to it. */
import { useState, type ReactNode } from "react";
import { director, type Snapshot } from "../director";
import { Icon } from "./Icon";
import "./hud.css";

export interface HudTab<K extends string> {
  key: K;
  label: string;
  icon: string;
  count?: number;
  hot?: boolean;
  title?: string;
}

export function HudCard<K extends string>({
  side,
  tabs,
  active,
  open,
  onChange,
  children,
  label,
}: {
  side: "left" | "right";
  tabs: HudTab<K>[];
  active: K;
  open: boolean;
  onChange: (active: K, open: boolean) => void;
  children: ReactNode;
  label: string;
}) {
  return (
    <section className={`hud-card hud-${side}${open ? " open" : ""}`} aria-label={label}>
      <header className="hud-head">
        <div className="hud-tabs" role="tablist">
          {tabs.map((t) => {
            const on = t.key === active && open;
            return (
              <button
                key={t.key}
                role="tab"
                aria-selected={on}
                className={`hud-tab${on ? " on" : ""}${t.hot ? " hot" : ""}`}
                onClick={() => onChange(t.key, !(t.key === active && open))}
                title={t.title}
              >
                <Icon name={t.icon} size={16} />
                <span>{t.label}</span>
                {t.count != null && t.count > 0 && <b className={`hud-count${t.hot ? " hot" : ""}`}>{t.count}</b>}
              </button>
            );
          })}
        </div>
        <button className="hud-fold" onClick={() => onChange(active, !open)} aria-label={open ? "Fold" : "Unfold"} aria-expanded={open} title={open ? "Fold" : "Unfold"}>
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
            <path d="M3 5.5 7 9.5 11 5.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </header>
      {open && (
        <div className="hud-body" role="tabpanel">
          {children}
        </div>
      )}
    </section>
  );
}

/** Whether the real company runs, on the timeline: agents taking turns cost money, so the switch sits by the clock. */
export function RunSwitch({ snap }: { snap: Snapshot }) {
  const running = snap.state.running;
  const [confirm, setConfirm] = useState(false);
  const link = snap.link;
  const word = link !== "open" ? (link === "connecting" ? "Connecting" : "Offline") : running === false ? "Stopped" : "Working";
  const can = running !== null && snap.ready && link === "open";
  return (
    <div className={`run-switch link-${link}${running === false ? " stopped" : ""}`}>
      <span className="run-state" role="status" title={running === false ? "The agents take no turns and spend nothing" : "The agents take turns as work comes in"}>
        <i aria-hidden="true" />
        {word}
      </span>
      {can && (
        <button
          className={`run-btn${running ? "" : " go"}`}
          onClick={() => (running ? void director.setRunning(false) : setConfirm((v) => !v))}
          title={running ? "Stop the agents: no more turns, no more spending" : "Let the agents work again"}
        >
          <Icon name={running ? "stop" : "play"} size={14} />
          {running ? "Stop" : "Start"}
        </button>
      )}
      {confirm && (
        <div className="run-confirm" role="alertdialog" aria-label="Start the company">
          <p>Starting spends real money: every turn is a paid model call.</p>
          <div className="row">
            <button
              className="btn solid signal"
              onClick={() => {
                setConfirm(false);
                void director.setRunning(true);
              }}
            >
              Start
            </button>
            <button className="btn" onClick={() => setConfirm(false)}>
              Stay stopped
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
