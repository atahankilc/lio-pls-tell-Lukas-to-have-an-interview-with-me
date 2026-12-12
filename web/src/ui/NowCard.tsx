/* Now, in the top-left card: what the company is doing at this moment, in the order a buyer asks.
   What runs out first, what the team is working on and waiting for, where the cases stand, and what the
   work is worth. Everything comes from the world state and the outcome and scorecard endpoints. */
import { useCallback, useState } from "react";
import { api, type Funnel } from "../api";
import { resolveLook } from "../scene/character";
import { OBJECTIVE_ORDER, isLiveObjective, money, nameOf, shortages, type ObjectiveState, type WorldState } from "../state";
import { useLive, type Open } from "./Panels";
import { ScorecardTiles } from "./Scorecard";

function Owner({ id, s, onOpen }: { id: string | null; s: WorldState; onOpen: Open }) {
  if (!id) return <span className="now-owner none">no owner yet</span>;
  const a = s.agents[id];
  const color = a ? resolveLook(a.role, a.accessory, a.color).color : "var(--paper-3)";
  return (
    <button className="now-owner" onClick={() => a && onOpen({ kind: "agent", id })} disabled={!a}>
      <i style={{ background: color }} aria-hidden="true" />
      {nameOf(s, id)}
    </button>
  );
}

/* ---------- what runs out first ---------- */

function RunningOut({ state, onOpen }: { state: WorldState; onOpen: Open }) {
  const list = shortages(state);
  if (!list.length) return null;
  const shown = list.slice(0, 5);
  return (
    <section className="hud-sec">
      <h3>
        Runs out first <small>{list.length} part{list.length === 1 ? "" : "s"} short in the plan</small>
      </h3>
      <ul className="now-out">
        {shown.map((x) => (
          <li key={x.c.id}>
            <button className={x.days <= 7 ? "urgent" : ""} onClick={() => onOpen({ kind: "story", caseId: x.c.id })} title="Open the case">
              <span className="now-days">
                <b>{x.days < 0 ? "now" : x.days}</b>
                {x.days >= 0 && <small>day{x.days === 1 ? "" : "s"}</small>}
              </span>
              <span className="now-part">
                <b>{x.part || x.c.title}</b>
                <small>{[x.supplier, nameOf(state, x.c.ownerId)].filter(Boolean).join(" · ")}</small>
              </span>
              {!!x.c.amount && <span className="now-amt">{money(x.c.amount, x.c.currency)}</span>}
            </button>
          </li>
        ))}
      </ul>
      {list.length > shown.length && <p className="hud-more">and {list.length - shown.length} more on the radar in the world</p>}
    </section>
  );
}

/* ---------- what the team is working on ---------- */

const STATUS_WORD: Record<string, string> = { active: "working", waiting: "waiting", proposed: "proposed", done: "done", dropped: "dropped" };

function Objective({ o, s, onOpen }: { o: ObjectiveState; s: WorldState; onOpen: Open }) {
  const live = isLiveObjective(o.status);
  return (
    <li className={`now-obj o-${o.status}`}>
      <div className="now-obj-top">
        <span className={`now-dot d-${o.status}`} aria-hidden="true" />
        <span className="now-obj-st">{STATUS_WORD[o.status] ?? o.status}</span>
        <Owner id={o.owner} s={s} onOpen={onOpen} />
      </div>
      <p className="now-obj-title">{o.title}</p>
      {o.waitingFor && live && (
        <p className="now-wait">
          <b>Waits for</b> {o.waitingFor}
        </p>
      )}
      {!o.waitingFor && o.nextStep && live && (
        <p className="now-next" title={o.nextStep}>
          <b>Next</b> {o.nextStep}
        </p>
      )}
      {o.caseIds.length > 0 && (
        <p className="now-cases">
          {o.caseIds.slice(0, 6).map((id) => (
            <button key={id} onClick={() => onOpen({ kind: "story", caseId: id })}>
              #{id}
            </button>
          ))}
          {o.caseIds.length > 6 && <small>+{o.caseIds.length - 6}</small>}
        </p>
      )}
    </li>
  );
}

function UnderWay({ state, onOpen }: { state: WorldState; onOpen: Open }) {
  const [showClosed, setShowClosed] = useState(false);
  const all = Object.values(state.objectives);
  const order = (a: ObjectiveState, b: ObjectiveState) => OBJECTIVE_ORDER.indexOf(a.status) - OBJECTIVE_ORDER.indexOf(b.status) || a.id - b.id;
  const live = all.filter((o) => isLiveObjective(o.status)).sort(order);
  const closed = all.filter((o) => !isLiveObjective(o.status)).sort(order);
  const waiting = live.filter((o) => o.status === "waiting").length;
  return (
    <section className="hud-sec">
      <h3>
        Under way <small>{live.length ? `${live.length} objective${live.length === 1 ? "" : "s"}${waiting ? `, ${waiting} waiting` : ""}` : "nothing set"}</small>
      </h3>
      {!all.length && <p className="hud-empty">The CEO has not set objectives yet. Each appears here with its owner and what it waits for.</p>}
      <ul className="now-objs">
        {[...live, ...(showClosed ? closed : [])].map((o) => (
          <Objective key={o.id} o={o} s={state} onOpen={onOpen} />
        ))}
      </ul>
      {closed.length > 0 && (
        <button className="hud-link" onClick={() => setShowClosed((v) => !v)}>
          {showClosed ? "Hide done and dropped" : `Show done and dropped (${closed.length})`}
        </button>
      )}
    </section>
  );
}

/* ---------- where the cases stand ---------- */

const STEPS: [string, string][] = [
  ["detected", "Found"],
  ["owned", "Owned"],
  ["first_question", "Asked"],
  ["decision_requested", "To decide"],
  ["decided", "Decided"],
  ["resolved", "Closed"],
];

function Pipeline({ customerId, name, many }: { customerId: string; name: string; many: boolean }) {
  const [f, setF] = useState<Funnel | null>(null);
  const load = useCallback(
    (signal: AbortSignal) => {
      api.outcomes(customerId).then(
        (r) => !signal.aborted && setF(r?.now ?? null),
        () => {},
      );
    },
    [customerId],
  );
  useLive(load, (t) => t.startsWith("case.") || t.startsWith("approval.") || t === "email.sent");
  if (!f || !f.cases) return null;
  const top = Math.max(1, f.reached.detected ?? f.cases);
  const st = f.by_state;
  const recovered = Object.entries(f.money?.recovered || {})
    .filter(([, a]) => a > 0)
    .map(([c, a]) => money(a, c))
    .join(" · ");
  const waitingSum = st ? st.waiting.customer + st.waiting.supplier + st.waiting.data : 0;
  const closedSum = st ? st.closed.supplier + st.closed.enforced + st.closed.decision + st.closed.no_action + st.closed.dropped : 0;
  return (
    <section className="hud-sec">
      <h3>
        Cases{many ? ` · ${name}` : ""} <small>from finding to an outcome</small>
      </h3>
      <ol className="now-pipe">
        {STEPS.map(([k, label]) => {
          const n = f.reached[k] ?? 0;
          return (
            <li key={k} title={`${n} of ${top} cases reached “${label}”`}>
              <b>{n}</b>
              <span className="now-pipe-bar">
                <i style={{ height: `${Math.max(4, (n / top) * 100)}%` }} />
              </span>
              <small>{label}</small>
            </li>
          );
        })}
      </ol>
      {st && (
        <dl className="now-states">
          <div>
            <dt>Being worked</dt>
            <dd>{st.open}</dd>
          </div>
          <div title={`customer ${st.waiting.customer} · supplier ${st.waiting.supplier} · data ${st.waiting.data}`}>
            <dt>Waiting</dt>
            <dd>
              {waitingSum}
              <small>
                {st.waiting.supplier} supplier · {st.waiting.customer} you
              </small>
            </dd>
          </div>
          <div
            title={`supplier confirmed ${st.closed.supplier} · our position ${st.closed.enforced} · decided ${st.closed.decision} · do nothing ${st.closed.no_action} · dropped ${st.closed.dropped}`}
          >
            <dt>Closed</dt>
            <dd>
              {closedSum}
              <small>{st.closed.supplier} supplier confirmed</small>
            </dd>
          </div>
        </dl>
      )}
      {recovered && (
        <p className="now-recovered" title="Only what the supplier's own evidence shows coming back">
          Recovered, supplier confirmed: <b>{recovered}</b>
        </p>
      )}
    </section>
  );
}

export function NowBody({ state, onOpen }: { state: WorldState; onOpen: Open }) {
  const customers = Object.values(state.places).filter((p) => p.kind === "customer");
  return (
    <>
      <RunningOut state={state} onOpen={onOpen} />
      <UnderWay state={state} onOpen={onOpen} />
      {customers.map((p) => {
        const cid = p.id.slice("customer:".length);
        return (
          <div key={p.id}>
            <Pipeline customerId={cid} name={p.name} many={customers.length > 1} />
            <ScorecardTiles customerId={cid} name={p.name} many={customers.length > 1} />
          </div>
        );
      })}
    </>
  );
}

/** The figures on the Now tab's head: objectives under way, and whether one waits. */
export function nowCounts(state: WorldState): { underWay: number; waiting: number } {
  const objs = Object.values(state.objectives);
  return { underWay: objs.filter((o) => isLiveObjective(o.status)).length, waiting: objs.filter((o) => o.status === "waiting").length };
}
