/* The jury, opened from its bench in the world: who scores the company's work, how each judge did on the
   labelled examples it was tested against, and which checks are plain code (D-033). Everything here comes
   from the eval endpoints; nothing is computed that they do not say. */
import { useCallback, useState } from "react";
import { api, type EvalStatus, type EvaluatorInfo, type EvaluatorRow, type LabelerRates } from "../api";
import { jurorName } from "../state";
import { clock } from "./describe";
import { Shell, useLive } from "./Panels";
import "./jury.css";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);

/** Label sources, in plain words (the backend's labels_note says the same at length). */
const SOURCE: Record<string, string> = {
  human: "a person's verdict on a draft",
  "dev-review": "a developer-side review by subagents",
  mutation: "made bad on purpose by code",
  outcome: "what happened afterwards",
};

const APPLIES: Record<string, string> = { turn: "every agent turn", case: "every case", email: "every outgoing mail" };

/** One rate against the bar: the measured share, its lower bound, and where the bar sits. */
function Meter({ label, value, low, bar, n }: { label: string; value: number | null; low?: number | null; bar: number; n: number }) {
  const ok = low != null ? low >= bar : value != null && value >= bar;
  return (
    <div className="jm">
      <div className="jm-head">
        <span>{label}</span>
        <b className={ok ? "ok" : ""}>{pct(value)}</b>
      </div>
      <div className="jm-track" aria-hidden="true">
        {low != null && value != null && <i className="jm-range" style={{ left: `${low * 100}%`, width: `${Math.max(0, value - low) * 100}%` }} />}
        {value != null && <i className={`jm-fill${ok ? " ok" : ""}`} style={{ width: `${value * 100}%` }} />}
        <i className="jm-bar" style={{ left: `${bar * 100}%` }} />
      </div>
      <div className="jm-foot">
        {low != null ? `at least ${pct(low)} with 95% confidence` : "no confidence bound"} · {n} example{n === 1 ? "" : "s"} · bar {pct(bar)}
      </div>
    </div>
  );
}

function Judge({ e, info, status }: { e: EvaluatorRow; info?: EvaluatorInfo; status: EvalStatus }) {
  const c = e.calibration;
  const bar = status.bar;
  const mail = e.kind.includes("mail checker");
  const recent = e.pass_rates?.last_24h;
  const before = e.pass_rates?.previous_24h;
  return (
    <article className="juror-card">
      <header>
        <h4>
          {jurorName(e.name)} <small>{typeof e.version === "number" ? `v${e.version}` : e.version}</small>
        </h4>
        <span className={`jpill ${c?.calibrated ? "ok" : "training"}`}>{c?.calibrated ? "trusted" : c ? "in training" : "not calibrated"}</span>
      </header>
      {info?.description && <p className="jdesc">{info.description}</p>}
      <p className="jmeta">
        Reads {APPLIES[info?.applies_to ?? ""] ?? info?.applies_to ?? "its work"}
        {mail ? " · also works the mail desk: every request is read before it leaves" : ""}
        {e.used ? " · its scores count" : " · its scores do not count yet"}
      </p>
      {e.alarm && <p className="jalarm">{e.alarm}</p>}
      {c ? (
        <>
          <Meter label="Catches bad work" value={c.tpr} low={c.tpr_low} bar={bar.tpr} n={c.n_fail} />
          <Meter label="Passes good work" value={c.tnr} low={c.tnr_low} bar={bar.tnr} n={c.n_pass} />
          <p className="jmeta">
            Tested on the {(c.split ?? status.reported_split ?? "heldout") === "heldout" ? "held-out" : c.split} half{c.at ? ` · ${clock(c.at)}` : ""}
          </p>
          {c.by_labeler && Object.keys(c.by_labeler).length > 0 && <BySource rows={c.by_labeler} />}
        </>
      ) : (
        <p className="jmeta">Not tested against labelled examples yet, so nothing it says counts.</p>
      )}
      {recent && (recent.judge_pass_rate != null || recent.threads_answered_rate != null) && (
        <dl className="jlive">
          <div>
            <dt>Passed, last 24 h</dt>
            <dd>
              {pct(recent.judge_pass_rate)}
              {before?.judge_pass_rate != null && <small> (before: {pct(before.judge_pass_rate)})</small>}
            </dd>
          </div>
          <div>
            <dt>Threads answered, last 24 h</dt>
            <dd>
              {pct(recent.threads_answered_rate)}
              {before?.threads_answered_rate != null && <small> (before: {pct(before.threads_answered_rate)})</small>}
            </dd>
          </div>
        </dl>
      )}
      {info?.prompt && (
        <details className="jprompt">
          <summary>What it is told</summary>
          <p>{info.prompt}</p>
        </details>
      )}
    </article>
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
            <td title={SOURCE[k] ?? k}>{k}</td>
            <td>{r.n_fail ? `${pct(r.tpr)} of ${r.n_fail}` : "—"}</td>
            <td>{r.n_pass ? `${pct(r.tnr)} of ${r.n_pass}` : "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A gold set: how many labelled examples, by half and by where the label came from. */
function GoldSet({ name, g }: { name: string; g: NonNullable<EvalStatus["gold"]>[string] }) {
  const by: Record<string, { pass: number; fail: number }> = {};
  for (const [key, n] of Object.entries(g.by_label)) {
    const [, verdict, source] = key.split("/");
    by[source] ??= { pass: 0, fail: 0 };
    if (verdict === "pass" || verdict === "fail") by[source][verdict] += n;
  }
  return (
    <div className="jgold">
      <div className="jgold-head">
        <b>{jurorName(name)}</b>
        <span>
          {g.items} examples{g.unlabelled ? ` · ${g.unlabelled} unlabelled` : ""}
        </span>
      </div>
      <ul>
        {Object.entries(by)
          .sort((a, b) => b[1].pass + b[1].fail - (a[1].pass + a[1].fail))
          .map(([src, v]) => (
            <li key={src} title={SOURCE[src] ?? src}>
              <span>{src}</span>
              <span>
                {v.fail} bad · {v.pass} good
              </span>
            </li>
          ))}
      </ul>
    </div>
  );
}

export function JuryPanel({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<EvalStatus | null>(null);
  const [infos, setInfos] = useState<Record<string, EvaluatorInfo>>({});
  const [failed, setFailed] = useState(false);
  const [showRetired, setShowRetired] = useState(false);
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

  const all = status?.evaluators ?? [];
  const judges = all.filter((e) => e.active && e.kind.startsWith("judge"));
  const codes = all.filter((e) => e.active && e.kind === "code");
  const retired = all.filter((e) => !e.active);
  const trusted = judges.filter((j) => j.calibration?.calibrated).length;
  const sub = status
    ? `${judges.length} judge${judges.length === 1 ? "" : "s"} (${trusted} trusted) · ${codes.length} code check${codes.length === 1 ? "" : "s"}`
    : failed
      ? "Could not load the jury"
      : "Loading…";

  return (
    <Shell title="The jury" sub={sub} onClose={onClose}>
      <section className="now-group">
        <p className="row-sub">
          The jury scores the company's work. A judge is a model with a written rule; it counts only once, on examples it
          has not seen, it catches at least {pct(status?.bar.tpr)} of bad work and passes at least {pct(status?.bar.tnr)} of
          good work, with {status?.bar.min_per_label ?? "enough"} or more examples of each. Code checks are rules in code and
          always count. Nobody they judge can change them.
        </p>
      </section>

      {judges.length > 0 && (
        <section className="now-group">
          <h3>Judges</h3>
          {judges.map((e) => (
            <Judge key={e.name} e={e} info={infos[e.name]} status={status!} />
          ))}
        </section>
      )}

      {codes.length > 0 && (
        <section className="now-group">
          <h3>Code checks · always trusted</h3>
          <ul className="jcodes">
            {codes.map((e) => {
              const i = infos[e.name];
              return (
                <li key={e.name}>
                  <div className="jcode-head">
                    <b>{jurorName(e.name)}</b>
                    <span>{APPLIES[i?.applies_to ?? ""] ?? i?.applies_to ?? ""}</span>
                  </div>
                  {i?.description && <p>{i.description}</p>}
                  {i?.recent && (
                    <p className="jmeta">
                      Passed {pct(i.recent.mean)} of {i.recent.n} in the last three days
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {status?.gold && Object.keys(status.gold).length > 0 && (
        <section className="now-group">
          <h3>What the judges are tested on</h3>
          {Object.entries(status.gold).map(([name, g]) => (
            <GoldSet key={name} name={name} g={g} />
          ))}
          {status.labels_note && <p className="row-sub jnote">{status.labels_note}</p>}
        </section>
      )}

      {retired.length > 0 && (
        <section className="now-group">
          <button className="btn" onClick={() => setShowRetired((v) => !v)}>
            {showRetired ? "Hide" : "Show"} {retired.length} retired
          </button>
          {showRetired && (
            <ul className="jcodes retired">
              {retired.map((e) => (
                <li key={e.name}>
                  <div className="jcode-head">
                    <b>{jurorName(e.name)}</b>
                    <span>{e.kind.startsWith("judge") ? "judge" : "code"}</span>
                  </div>
                  {infos[e.name]?.description && <p>{infos[e.name].description}</p>}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </Shell>
  );
}
