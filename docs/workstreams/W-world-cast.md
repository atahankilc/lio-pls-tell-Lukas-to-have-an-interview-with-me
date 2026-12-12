# World cast: who works in the company, and how to show each one

For the UI session (`web/`). Goal: a person watching the world understands who does what, including the
parts that are code, not agents. Every figure below maps to events the backend already emits (WebSocket,
`app/core/events.py`); payload fields are in the emitting code named in brackets. Only the overseer does
not exist yet (foundations step 5); leave its place empty or show it as "not hired yet".

The rule behind the cast (D-024, D-033): few persistent agents, many short-lived workers, and checks that
are independent of the people they check. The world should make that separation visible: the jury sits in
its own room, and nobody who is judged walks into it.

| Figure | What it really is | Events | How to show it |
|---|---|---|---|
| **Account lead** (Nora) | The one persistent agent per customer; owns every case today | `agent.turn_started/finished`, `agent.activity`, `agent.moved`, `case.*`, `approval.requested`, `email.sent` | As now |
| **Workers** | Short-lived helpers a case owner spawns for parallel reading; they end after one task | `worker.started`, `worker.finished` (`app/detect/workers.py`) | Small balls that leave the owner, walk to the place they read (archive, a supplier), and fade out on `worker.finished` with its one-line result |
| **Document controller** (Ida) | Intake: reads every new file once | coverage poll, `document.indexed`, `table.loaded` | As now (D-031 persona) |
| **Auditors** (detectors) | 16 SQL checks run on every sync and daily | `detector.ran` (findings, new_cases, gone; `app/detect/detectors.py`), `case.opened` with `by` = `detector:<key>` | One auditor figure walks the data room shelves when `detector.ran` arrives, then drops a case card on the lead's desk per new case; "gone" findings: a card slides back |
| **Mail desk** (pre-send checker) | An independent model reads every outgoing request before it leaves; blocks or passes | `mail.checked` (verdict, reasons, intent; `app/runtime/autonomy.py`) | A clerk at the post room door stamping each envelope green or red; red sends the envelope back to its writer with the reason in a bubble |
| **Jury** (judges and code checks) | Evaluators that score finished work; judges count only once calibrated (D-033) | `eval.scored`, `eval.calibrated` (judge, version, tpr, tnr, calibrated; `app/evals/calibration.py`) | A bench of jurors in a separate room. A scoreboard per judge: version, "catches bad x %", "passes good y %", calibrated yes/no. Uncalibrated jurors sit with a grey badge ("still in training"). Code checks are jurors with a ruler: always trusted |
| **Overseer** ("god") | Step 5, not built: watches the funnel and the jury, hires case owners, retunes agents; may not change the evals | (later) `agent.hired`, `agent.fired`, `agent.updated`, `objective.updated` | An empty balcony above the office, labelled "overseer: not hired yet". Later: a figure that looks at the jury's scoreboard and the funnel, never walks into the jury room |
| **Customer's people** | Real Acme staff who answer decision requests | `approval.decided`, `email.received` | At the customer's plant, as now |
| **Suppliers** | Real supplier contacts | `email.sent/received` | At their sites, as now |

A small "company plan" panel helps too: the outcome funnel from `GET /api/evals/outcomes?customer_id=`
(detected → owned → first question → decision requested → decided → resolved), so the viewer sees where
cases stand, not only who is moving.

Paths: `web/` only. Do not change backend contracts; if an event lacks a field you need, write it down for
the main session.
