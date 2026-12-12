# World cast: who works in the company, and how to show each one

For the UI session (`web/`). Goal: a person watching the world understands who does what, including the
parts that are code, not agents. Every figure below maps to events the backend already emits (WebSocket,
`app/core/events.py`); payload fields are in the emitting code named in brackets. The overseer and the
per-supplier case owners exist since foundations step 5 (D-037, `docs/architecture.md`, "Overseer: step 5").

The rule behind the cast (D-024, D-033): few persistent agents, many short-lived workers, and checks that
are independent of the people they check. The world should make that separation visible: the jury sits in
its own room, and nobody who is judged walks into it.

| Figure | What it really is | Events | How to show it |
|---|---|---|---|
| **Account lead** (Nora) | The persistent agent per customer; owns every case that has no supplier owner, and is the manager of the case owners | `agent.turn_started/finished`, `agent.activity`, `agent.moved`, `case.*`, `approval.requested`, `email.sent` | As now |
| **Case owners** (one per customer and supplier) | Persistent agents the overseer hires from the `case_owner` template when one supplier's cases pile up; that supplier's open cases and mail threads move to them, and new detector cases and supplier mail for that supplier go straight to them. Released owners hand everything back to the lead | `agent.hired` (`agent.scope` = customer, supplier; `by` = overseer), `case.updated` with `owner` and `by` = `overseer` (`app/overseer/staffing.py`), `agent.fired`, plus the same turn, case and mail events as the lead | A desk per supplier next to the lead's, labelled with the supplier. On hire the figure walks in; the lead's case cards for that supplier fly over to the new desk, one per `case.updated`. On release the cards fly back and the desk empties |
| **Workers** | Short-lived helpers a case owner spawns for parallel reading; they end after one task | `worker.started`, `worker.finished` (`app/detect/workers.py`) | Small balls that leave the owner, walk to the place they read (archive, a supplier), and fade out on `worker.finished` with its one-line result |
| **Document controller** (Ida) | Intake: reads every new file once | coverage poll, `document.indexed`, `table.loaded` | As now (D-031 persona) |
| **Auditors** (detectors) | SQL checks stored as data rows (the set grows; do not hard-code a count), run on every sync and daily | `detector.ran` (findings, new_cases, gone; `app/detect/detectors.py`), `case.opened` with `by` = `detector:<key>` | One auditor figure walks the data room shelves when `detector.ran` arrives, then drops a case card per new case on the desk of its owner (the supplier's case owner if there is one, else the lead); "gone" findings: a card slides back |
| **Mail desk** (pre-send checker) | An independent model reads every outgoing request before it leaves; blocks or passes | `mail.checked` (verdict, reasons, intent; `app/runtime/autonomy.py`) | A clerk at the post room door stamping each envelope green or red; red sends the envelope back to its writer with the reason in a bubble |
| **Jury** (judges and code checks) | Evaluators that score finished work; judges count only once calibrated (D-033) | `eval.scored`, `eval.calibrated` (judge, version, tpr, tnr, calibrated; `app/evals/calibration.py`) | A bench of jurors in a separate room. A scoreboard per judge: version, "catches bad x %", "passes good y %", calibrated yes/no. Uncalibrated jurors sit with a grey badge ("still in training"). Code checks are jurors with a ruler: always trusted |
| **Overseer** ("god") | One company-wide agent, woken by code (owner overload, stalled cases, eval alarm, idle owner, periodic review). Staffs within code caps (hires and releases case owners), changes an agent's config only after an experiment of exactly that change; may not create, change or run evaluators | `overseer.woke` (`reasons`; `app/overseer/clock.py`), `overseer.note` (`text`, a note to the founder; `app/overseer/tools.py`), `agent.hired`, `agent.fired`, `agent.updated` with `by` = overseer, `case.updated` with `by` = `overseer`. Snapshot: `GET /api/overseer/status` (load per owner and supplier, wakes in 24 h, recent changes) | A balcony above the office. The figure sits still until `overseer.woke`, then shows the wake reasons in a bubble, looks at the funnel and the jury's scoreboard, and acts (hire, release, retune). `overseer.note` appears as a note pinned for the founder. It never walks into the jury room |
| **Customer's people** | Real Acme staff who answer decision requests | `approval.decided`, `email.received` | At the customer's plant, as now |
| **Suppliers** | Real supplier contacts | `email.sent/received` | At their sites, as now |

A small "company plan" panel helps too: the outcome funnel from `GET /api/evals/outcomes?customer_id=`
(detected → owned → first question → decision requested → decided → resolved), so the viewer sees where
cases stand, not only who is moving.

Paths: `web/` only. Do not change backend contracts; if an event lacks a field you need, write it down for
the main session.

## State and handoff (Sat 12 Dec)

**Done and pushed** (`2073018`, `facbf8c`; `web/src` only):

- **Jury room** (`places.ts` `buildJury`): a closed tray at the front left, with no door and no road. There
  is one juror per active evaluator from `GET /api/evals/status`, which loads at boot (`director.loadJury`)
  and is updated by `eval.calibrated`:
  - judges: top hat, grey while in training, green once calibrated;
  - code checks: glasses, gold, always trusted.

  The room's label is the scoreboard (`World.syncScoreboard`).
- **Stand-ins** (`World.standIns`): figures for parts of the company that are code, not agents. Their ids
  start with `~`, so clicking one only makes it hop.
  - **Auditor** in the data room: on `detector.ran` it stamps the run; a `case.opened` with
    `by=detector:*` flies a card to the case's owner; findings that are gone fly back.
  - **Mail desk** at `POST_DOOR`, outside the office's right door: `mail.checked` stamps the envelope green
    or red; a red one goes back to its writer with the reasons in a bubble.
- **Overseer**: `role=overseer` is drawn in the sky (`homeOf` in `state.ts`). `overseer.woke` and
  `overseer.note` show as bubbles.
- **Case hand-overs**: the reducer now reads `owner` on `case.updated`. Main has since made every
  `case.updated` carry `owner`, and the hand-over animation only plays when the owner really changes.
  The card flies between desks.
- **Now panel**: Company plan (funnel from `GET /api/evals/outcomes`), Shortage radar, The jury.
- **Shortage Radar (D-043)**: `shortages()` in `state.ts` lists open cases whose type reads as stock or
  shortage and that have a `deadline_at`, counted in calendar days.
  - The plant label shows "Line at risk · <part> short in N days"; it turns red at 7 days or less, and a
    click opens the case story.
  - A new shortage case stamps the plant and moves the camera there.
  - The date is either the day the part runs out or the day it falls below safety stock, hence "short".

**Open**:

- Juror name tags overlap.
- The overseer has no balcony mesh; it uses the sky slot's cloud.
- Negotiator (D-043 part 2) is not visible in the world. There is no event carrying `offer` or
  `price_ceiling`, and the saving appears only in outcomes. To show a mandate or a saving, ask main for
  fields first.

**Next**:

- Show the Negotiator once fields exist: ceiling and offer on a price case, and the saving in the company
  plan.
- When the case valuation fix lands (exposure instead of order value; routed to H), check the HUD
  "at stake" and the radar amounts.

**Testing tip**: to play a fake event locally, import the director with the same `?t=` URL the app loaded
it from (see `performance.getEntriesByType('resource')`), then call `director.play(event)`. A bare
`/src/director.ts` import makes a second instance that the app does not see.
