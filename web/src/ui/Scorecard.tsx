import { useCallback, useState } from "react";
import { API_URL } from "../api";
import { useLive } from "./Panels";

/** One measure of the value scorecard, from GET /api/runtime/scorecard (D-049). */
interface Measure {
  key: string;
  label: string;
  unit: "days" | "share" | "hours" | "count" | "mails" | "money";
  value: number | null;
  n: number;
  detail: Record<string, unknown>;
  means: string;
  baseline: number | null;
  needs: string | null;
}

interface Scorecard {
  cases: { total: number; closed: number; ended_real: number };
  measures: Measure[];
}

const num = (v: unknown) => (typeof v === "number" ? v : null);

function shown(m: Measure): string {
  if (m.value === null) return "—";
  switch (m.unit) {
    case "days":
      return `${m.value} d`;
    case "hours":
      return `${m.value} h`;
    case "share":
      return `${Math.round(m.value * 100)} %`;
    case "mails":
      return `${m.value} mails`;
    default:
      return String(m.value);
  }
}

/** The second line of a measure: the parts that explain the headline figure. */
function aside(m: Measure): string {
  const d = m.detail;
  switch (m.key) {
    case "warning_lead_time":
      return `median of ${m.n} · ${num(d.already_overdue_when_found) ?? 0} already overdue when found`;
    case "detection_precision":
      return `${m.n} detector findings ended`;
    case "time_to_resolution":
      return `first mail ${num(d.minutes_to_first_mail) ?? "—"} min · decision ${num(d.minutes_to_decision) ?? "—"} min · p90 ${num(d.p90_hours) ?? "—"} h`;
    case "supplier_responsiveness":
      return `${m.n} asks · median reply ${num(d.median_reply_minutes) ?? "—"} min`;
    case "outcome_mix": {
      const parts: [string, string][] = [
        ["supplier_evidence", "supplier confirmed"],
        ["enforced", "enforced with notice"],
        ["decided", "decided"],
        ["no_action", "chose no action"],
        ["dropped", "dropped"],
      ];
      return parts
        .filter(([k]) => num(d[k]))
        .map(([k, l]) => `${d[k]} ${l}`)
        .join(" · ");
    }
    case "buyer_effort":
      return `per case that ended · model USD ${num(d.usd_per_case) ?? "—"} a case, ${num(d.usd_per_outcome) ?? "—"} an outcome`;
    default:
      return "";
  }
}

/** What the work is worth beyond money: the measures automotive buyers already use (docs/value-scorecard.md),
    as small tiles: the figure, what it measures, and the parts behind it. */
export function ScorecardTiles({ customerId, name, many }: { customerId: string; name: string; many?: boolean }) {
  const [sc, setSc] = useState<Scorecard | null>(null);
  const load = useCallback(
    (signal: AbortSignal) => {
      fetch(`${API_URL}/api/runtime/scorecard?customer_id=${encodeURIComponent(customerId)}`, { signal })
        .then((r) => (r.ok ? r.json() : null))
        .then((r) => !signal.aborted && setSc(r), () => {});
    },
    [customerId],
  );
  useLive(load, (t) => t === "case.closed" || t.startsWith("approval.") || t === "email.received");
  if (!sc || !sc.cases.total) return null;
  return (
    <section className="hud-sec">
      <h3>
        What it is worth{many ? ` · ${name}` : ""} <small>beyond money</small>
      </h3>
      <ul className="sc-tiles">
        {sc.measures.map((m) => {
          const missing = m.value === null;
          const sub = missing && m.needs ? `needs ${m.needs}` : aside(m);
          return (
            <li key={m.key} className={missing ? "missing" : ""} title={[m.means, sub].filter(Boolean).join("\n\n")}>
              <b>{shown(m)}</b>
              <span>{m.label}</span>
              {sub && <small>{sub}</small>}
            </li>
          );
        })}
      </ul>
      {sc.measures.every((m) => m.baseline === null) && <p className="hud-note">No baseline from the customer yet, so these are our own figures, not a before and after.</p>}
    </section>
  );
}
