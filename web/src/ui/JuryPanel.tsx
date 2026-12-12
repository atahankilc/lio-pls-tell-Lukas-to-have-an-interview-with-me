/* The jury, in the top-left card: who checks the company's work and whether each check can be trusted
   yet (D-033). A judge is a model with a written rule; it counts once, on examples it has not seen, it
   clears two bars: it catches enough bad work and passes enough good work. Each judge is one row with
   those two rates drawn against the bar; the rest opens on a click. Everything comes from the eval
   endpoints; nothing is computed that they do not say. */
import { useCallback, useState } from "react";
import { api, type EvalStatus, type EvaluatorInfo, type EvaluatorRow, type LabelerRates } from "../api";
import { jurorName } from "../state";
import { clock } from "./describe";
import { useLive } from "./Panels";
import "./jury.css";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);

/** Label sources, in plain words (the backend's labels_note says the same at length). */
const SOURCE: Record<string, string> = {
  human: "your verdicts",
  "dev-review": "developer review",
  mutation: "broken on purpose",
  outcome: "what happened after",
};
const SOURCE_LONG: Record<string, string> = {
  human: "a person's verdict on a draft",
  "dev-review": "a developer-side review by subagents",
  mutation: "made bad on purpose by code",
  outcome: "what happened afterwards",
};

const APPLIES: Record<string, string> = { turn: "every agent turn", case: "every case", email: "every outgoing mail" };

export interface JuryData {
  status: EvalStatus | null;
  infos: Record<string, EvaluatorInfo>;
  failed: boolean;
}

/** The jury, live: reloaded when an eval event arrives. */
export function useJury(): JuryData {
  const [status, setStatus] = useState<EvalStatus | null>(null);
  const [infos, setInfos] = useState<Record<string, EvaluatorInfo>>({});
  const [failed, setFailed] = useState(false);
  const load = useCallback((signal: AbortSignal) => {
    Promise.all([api.evalStatus(signal), api.evaluators(signal).catch(() => [] as EvaluatorInfo[])])
      .then(([s, list]) => {
        setStatus(s);
        setInfos(Object.fromEntries(list.map((i) => [i.name, i])));
        setFailed(false);
      })
      .catch((err) => {
        if (!signal.aborted) setFailed(!!err);
      });
  }, []);
  useLive(load, (t) => t.startsWith("eval."));
  return { status, infos, failed };
}

const judgesOf = (s: EvalStatus | null) => (s?.evaluators ?? []).filter((e) => e.active && e.kind.startsWith("judge"));

/** "2/3": trusted judges of all active judges, for the tab's head. */
export function juryCount(d: JuryData): { trusted: number; judges: number; alarm: boolean } {
  const j = judgesOf(d.status);
  return { trusted: j.filter((x) => x.calibration?.calibrated).length, judges: j.length, alarm: j.some((x) => !!x.alarm) };
}

/** One rate drawn against the bar: the fill is the measured share, the shaded band down to its lower bound, the tick the bar. */
function Gauge({ label, value, low, bar, n }: { label: string; value: number | null; low?: number | null; bar: number; n: number }) {
  const ok = low != null ? low >= bar : value != null && value >= bar;
  return (
    <div className={`jg${ok ? " ok" : ""}`} title={`${label}: ${pct(value)} of ${n} example${n === 1 ? "" : "s"}${low != null ? `, at least ${pct(low)} with 95% confidence` : ""}. The bar is ${pct(bar)}.`}>
      <div className="jg-head">
        <span>{label}</span>
        <b>{pct(value)}</b>
      </div>
      <div className="jg-track" aria-hidden="true">
        {value != null && <i className="jg-fill" style={{ width: `${value * 100}%` }} />}
        {low != null && value != null && <i className="jg-range" style={{ left: `${low * 100}%`, width: `${Math.max(0, value - low) * 100}%` }} />}
        <i className="jg-bar" style={{ left: `${bar * 100}%` }} />
      </div>
      <small>of {n}</small>
    </div>
  );
}

function Judge({ e, info, status }: { e: EvaluatorRow; info?: EvaluatorInfo; status: EvalStatus }) {
  const [open, setOpen] = useState(false);
  const c = e.calibration;
  const mail = e.kind.includes("mail checker");
  const recent = e.pass_rates?.last_24h;
  const before = e.pass_rates?.previous_24h;
  const state = c?.calibrated ? "trusted" : c ? "in training" : "untested";
  return (
    <li className={`jrow${open ? " open" : ""}`}>
      <button className="jrow-head" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <span className="jrow-name">
          <b>{jurorName(e.name)}</b>
          <small>
            {typeof e.version === "number" ? `v${e.version}` : e.version} · reads {APPLIES[info?.applies_to ?? ""] ?? info?.applies_to ?? "its work"}
          </small>
        </span>
        <span className={`jpill ${c?.calibrated ? "ok" : "training"}`}>{state}</span>
      </button>
      {e.alarm && <p className="jalarm">{e.alarm}</p>}
      {c ? (
        <div className="jrow-gauges">
          <Gauge label="Catches bad" value={c.tpr} low={c.tpr_low} bar={status.bar.tpr} n={c.n_fail} />
          <Gauge label="Passes good" value={c.tnr} low={c.tnr_low} bar={status.bar.tnr} n={c.n_pass} />
        </div>
      ) : (
        <p className="jmeta">Not tested on labelled examples yet, so nothing it says counts.</p>
      )}
      {open && (
        <div className="jrow-more">
          {info?.description && <p className="jdesc">{info.description}</p>}
          <p className="jmeta">
            {e.used ? "Its scores count" : "Its scores do not count yet"}
            {mail ? " · works the mail desk: reads every request before it leaves" : ""}
            {c ? ` · tested on the ${(c.split ?? status.reported_split ?? "heldout") === "heldout" ? "held-out" : c.split} half${c.at ? `, ${clock(c.at)}` : ""}` : ""}
          </p>
          {recent && (recent.judge_pass_rate != null || recent.threads_answered_rate != null) && (
            <dl className="jlive">
              <div>
                <dt>Passed, 24 h</dt>
                <dd>
                  {pct(recent.judge_pass_rate)}
                  {before?.judge_pass_rate != null && <small> was {pct(before.judge_pass_rate)}</small>}
                </dd>
              </div>
              <div>
                <dt>Threads answered, 24 h</dt>
                <dd>
                  {pct(recent.threads_answered_rate)}
                  {before?.threads_answered_rate != null && <small> was {pct(before.threads_answered_rate)}</small>}
                </dd>
              </div>
            </dl>
          )}
          {c?.by_labeler && Object.keys(c.by_labeler).length > 0 && <BySource rows={c.by_labeler} />}
          {info?.prompt && (
            <details className="jprompt">
              <summary>What it is told</summary>
              <p>{info.prompt}</p>
            </details>
          )}
        </div>
      )}
    </li>
  );
}

function BySource({ rows }: { rows: Record<string, LabelerRates> }) {
  return (
    <table className="jsrc">
      <thead>
        <tr>
          <th>Labels from</th>
          <th>Catches bad</th>
          <th>Passes good</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(rows).map(([k, r]) => (
          <tr key={k}>
            <td title={SOURCE_LONG[k] ?? k}>{SOURCE[k] ?? k}</td>
            <td>{r.n_fail ? `${pct(r.tpr)} of ${r.n_fail}` : "—"}</td>
            <td>{r.n_pass ? `${pct(r.tnr)} of ${r.n_pass}` : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A gold set as one bar: bad and good examples, split by where the label came from. */
function GoldSet({ name, g }: { name: string; g: NonNullable<EvalStatus["gold"]>[string] }) {
  const by: Record<string, { pass: number; fail: number }> = {};
  for (const [key, n] of Object.entries(g.by_label)) {
    const [, verdict, source] = key.split("/");
    by[source] ??= { pass: 0, fail: 0 };
    if (verdict === "pass" || verdict === "fail") by[source][verdict] += n;
  }
  const fail = Object.values(by).reduce((a, v) => a + v.fail, 0);
  const pass = Object.values(by).reduce((a, v) => a + v.pass, 0);
  const total = Math.max(1, fail + pass);
  const sources = Object.entries(by).sort((a, b) => b[1].pass + b[1].fail - (a[1].pass + a[1].fail));
  return (
    <li className="jgold">
      <div className="jgold-head">
        <b>{jurorName(name)}</b>
        <span>
          {g.items} examples{g.unlabelled ? ` · ${g.unlabelled} unlabelled` : ""}
        </span>
      </div>
      <div className="jgold-bar" aria-hidden="true">
        <i className="bad" style={{ width: `${(fail / total) * 100}%` }} />
        <i className="good" style={{ width: `${(pass / total) * 100}%` }} />
      </div>
      <div className="jgold-legend">
        <span>
          <i className="bad" /> {fail} bad
        </span>
        <span>
          <i className="good" /> {pass} good
        </span>
        <span className="jgold-src">{sources.map(([src, v]) => `${SOURCE[src] ?? src} ${v.fail + v.pass}`).join(" · ")}</span>
      </div>
    </li>
  );
}

export function JuryBody({ data }: { data: JuryData }) {
  const { status, infos, failed } = data;
  const [showRetired, setShowRetired] = useState(false);
  if (!status) return <p className="hud-empty">{failed ? "The jury did not answer. The eval endpoints may not run on this backend." : "Loading the jury…"}</p>;
  const all = status.evaluators;
  const judges = judgesOf(status);
  const codes = all.filter((e) => e.active && e.kind === "code");
  const retired = all.filter((e) => !e.active);
  const trusted = judges.filter((j) => j.calibration?.calibrated).length;
  return (
    <>
      <section className="hud-sec jury-intro">
        <p className="jury-lead">
          <b>{trusted}</b> of {judges.length} judges trusted · <b>{codes.length}</b> code checks
        </p>
        <div className="jury-key" aria-label="How to read a judge">
          <div className="jg ok">
            <div className="jg-track" aria-hidden="true">
              <i className="jg-fill" style={{ width: "88%" }} />
              <i className="jg-range" style={{ left: "80%", width: "8%" }} />
              <i className="jg-bar" style={{ left: `${status.bar.tpr * 100}%` }} />
            </div>
          </div>
          <p>
            Fill: what it got right on examples it never saw. Shade: how sure we are. Tick: the bar, {pct(status.bar.tpr)} of bad work caught and {pct(status.bar.tnr)} of good work passed, with{" "}
            {status.bar.min_per_label}+ examples each. Nobody it judges can change it.
          </p>
        </div>
      </section>

      {judges.length > 0 && (
        <section className="hud-sec">
          <h3>
            Judges <small>models with a written rule</small>
          </h3>
          <ul className="jrows">
            {judges.map((e) => (
              <Judge key={e.name} e={e} info={infos[e.name]} status={status} />
            ))}
          </ul>
        </section>
      )}

      {codes.length > 0 && (
        <section className="hud-sec">
          <h3>
            Code checks <small>rules in code, always trusted</small>
          </h3>
          <ul className="jcodes">
            {codes.map((e) => {
              const i = infos[e.name];
              const rate = i?.recent?.mean ?? null;
              return (
                <li key={e.name} title={i?.description}>
                  <span className="jcode-name">
                    <b>{jurorName(e.name)}</b>
                    <small>{APPLIES[i?.applies_to ?? ""] ?? i?.applies_to ?? ""}</small>
                  </span>
                  {rate != null ? (
                    <span className="jcode-rate" title={`Passed ${pct(rate)} of ${i!.recent!.n} in the last three days`}>
                      <span className="jcode-track" aria-hidden="true">
                        <i style={{ width: `${rate * 100}%` }} />
                      </span>
                      <b>{pct(rate)}</b>
                    </span>
                  ) : (
                    <small className="jcode-none">no runs lately</small>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {status.gold && Object.keys(status.gold).length > 0 && (
        <section className="hud-sec">
          <h3>
            What they are tested on <small>labelled examples</small>
          </h3>
          <ul className="jgolds">
            {Object.entries(status.gold).map(([name, g]) => (
              <GoldSet key={name} name={name} g={g} />
            ))}
          </ul>
          {status.labels_note && (
            <details className="jprompt">
              <summary>Where the labels come from</summary>
              <p>{status.labels_note}</p>
            </details>
          )}
        </section>
      )}

      {retired.length > 0 && (
        <section className="hud-sec">
          <button className="hud-link" onClick={() => setShowRetired((v) => !v)}>
            {showRetired ? "Hide" : "Show"} {retired.length} retired
          </button>
          {showRetired && (
            <ul className="jcodes retired">
              {retired.map((e) => (
                <li key={e.name} title={infos[e.name]?.description}>
                  <span className="jcode-name">
                    <b>{jurorName(e.name)}</b>
                    <small>{e.kind.startsWith("judge") ? "judge" : "code"}</small>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </>
  );
}
