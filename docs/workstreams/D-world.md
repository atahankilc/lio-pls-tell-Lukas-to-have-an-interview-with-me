# Workstream D: the world (three.js frontend)

You own `web/`. Read first: `CLAUDE.md`, `.claude/context/vision.md` (section "The
screen"), `docs/architecture.md` (Events, Places, Core API). Use the `impeccable`
skill for design quality. Style reference from the user's earlier project:
`~/Documents/construction-hackathon/web/src/Mascot.tsx` and
`~/Documents/construction-hackathon/playground/chat-native/polier.png` (a small round
white character, two simple vertical eyes, one accessory). Take the character language
as inspiration. This is a new build: do not copy code for convenience, and make the
result better than the reference.

## Goal

A live window into a company of agents. You watch small characters work: they walk
between places, talk to each other, visit the customer, go out on the road to
suppliers. The CEO watches from above, creates new agents out of nothing and removes
them. Click anyone to see what they are doing, what they know and what they cost, and
to talk to them. It has to be charming enough to carry a pitch video and clear enough
that a viewer understands what the agents are doing without narration.

## Stack

Vite + React + TypeScript + plain three.js (no react-three-fiber unless you have a
strong reason). `npm create vite` into `web/`. Dev server on 5173. Backend base URL
from `VITE_API_URL`, default `http://localhost:8000`.

## Data

Develop against the mock world: the user (or you) runs `make mock`, which serves the
same API on `http://localhost:8001` with a looping scripted scenario that exercises
every event type. Set `VITE_API_URL=http://localhost:8001` while developing. The mock
content is invented; the real backend sends the same shapes.

- Initial state: `GET /api/agents`, `GET /api/world`, `GET /api/cases`.
- Live: `EventSource(/api/events/stream?after=<last id>)`. On connect with `after=0`
  you get full history then live events; for a fast start load state from the GET
  endpoints and stream from the latest event id (`GET /api/events?after=...` gives
  history when needed). Reconnect with the last seen id. The mock world periodically
  wipes and restarts (event ids keep rising, agents are re-hired): handle an
  `agent.hired` for an id you already know by resetting that agent.
- Detail: `GET /api/agents/{id}`, `GET /api/agents/{id}/messages?with_id=human`,
  `POST /api/agents/{id}/chat`.

Build the scene state as a pure reducer over events, so the same code can later replay
history at speed (a time-lapse of the company growing is something we want for the
pitch: add a replay mode that plays `GET /api/events` from 0 at 1x to 60x).

## What to show

- **Places.** `hq` (the office, centre), `archive` (data room next to it), the
  customer's building (`customer:<id>`), supplier buildings (`supplier:<key>`, they
  appear when a `place.discovered` event arrives, placed around the edge with roads
  to them), `road` (between places), `sky` (above everything). New places should
  appear with a small build animation. Label buildings with their name.
- **Agents.** One character per agent, appearance from `agent.appearance`
  (`accessory`, `color`); derive a sensible default from `role` when missing. Name and
  title on hover. A new hire appears with a creation effect coming down from the CEO;
  a fired agent leaves or dissolves. Tier (`senior`/`mid`/`junior`) should be visible
  at a glance and change visibly on `agent.updated` (promotion and demotion are key
  moments of the story).
- **Movement.** `agent.moved` walks the character from place to place along paths, at
  a pace you can follow. Several agents in one place arrange themselves.
- **Activity.** `agent.activity` shows a short line above the character; empty means
  idle (idle characters should still feel alive). `agent.turn_started` /
  `turn_finished` mark thinking. `tool.called` can show a small icon by tool family.
- **Conversation.** `message.sent` between two agents: they face each other, a speech
  bubble shows the preview. `email.sent` / `email.received`: a letter travels between
  the agent and the party's building.
- **The CEO.** Lives in the sky, larger, watching. `review.completed`, hires, changes
  and fires are its visible acts: a beam, a bolt, a hand, your call, but make cause
  and effect readable.
- **Money and work.** A restrained HUD: number of agents, open cases and money at
  stake (`case.opened` carries `value_amount` and `value_currency`; do not sum across
  currencies), spend so far (`budget.updated`, `agent.turn_finished.cost_usd`), and a
  compact feed of the latest notable events. Approvals waiting for a human
  (`approval.requested`) should be noticeable.
- **Inspector.** Click a character: side panel with title, tier and model, current
  activity, config versions with reasons (the history of promotions and prompt
  changes), memories, recent events, cases, a link to its Langfuse trace when
  `trace_url` is present, and a chat box that posts to `/api/agents/{id}/chat` and
  shows replies (`message.sent` with `to: "human"`).

## Quality bar

- A distinctive look of our own, consistent across characters, buildings, UI and type.
  No generic dashboard chrome, no default three.js demo look.
- Readable at a glance on a laptop screen and in a screen recording (1080p).
- Smooth with 10 agents and a busy event stream; no layout jumps; no console errors.
- Works after a page reload in the middle of a run.
- Keep the first version simple and complete before polishing: all places, movement,
  bubbles and the inspector working end to end against the mock, then craft.

## Done when

- `cd web && npm run dev` with `make mock` running shows the full mock scenario
  playing in a loop with everything above visible.
- Pointing `VITE_API_URL` at an empty real backend shows an empty, good-looking world
  that fills as events arrive.
- `npm run build` passes with no type errors.

## Report back

Short report at the end: what exists, how to run it, what you would want added to the
event payloads or API to make the scene better. Do not commit. Do not edit anything
outside `web/`.

## State and handoff (Sat 12 Dec)

Everything below is committed (last web change in 45ac8a5). `npm run build` (tsc + vite) passes.

### What exists (web/src)

| File | Role |
|---|---|
| `api.ts` | Typed client for every endpoint the UI uses. `API_URL` = `?api=` query param, else `VITE_API_URL`, else `http://localhost:8000`. |
| `state.ts` | `WorldState` and the pure reducer `reduce(state, event)` / `fold(events)`, plus seeders (`seedPlaces`, `seedObjectives`, `seedFiles`, `seedCoverage`, …) and helpers (`placeOfCase`, `caseFamily`, `addDesk`). All world logic that is not drawing lives here. |
| `director.ts` | Singleton. Boot: `/api/world` places → `fold(/api/events)` → seeds agents, cases, approvals, mail threads/drafts, objectives, file counts, coverage → opens SSE `/api/events/stream?after=<lastId>`. Owns Replay (re-folds history from an empty company at a chosen speed). Listeners: `onEvent` (live only), `onShown(e, after, speed)` (live and replay). DEV only: `window.__play(event)` injects a fake event locally (nothing reaches the backend). |
| `scene/World.ts` | three.js scene. `snap(state)` rebuilds, `apply(e, before, after)` animates one event (walks, flights of paper/crates, bubbles, stamps, pins per open case, customer alarm). HTML tags projected from 3D (agents, sites with sub-line and "n open cases" badge). Follow mode for a case story (`follow`, `focusBeat`). Director camera: important events get a short look (`lookAt`, weights 3–5), then back to overview; only when the user has not moved the camera and no case is followed. |
| `scene/places.ts` | Buildings: HQ grows with desks (`setDesks`), data room shows knowledge (`setKnowledge`: loose paper/raw cartons = unread, folders = read, bookcase = learned), supplier pads show their own paper stack (`setStack` from coverage), customer plant alarm (`setAlarm`). |
| `scene/character.ts`, `scene/kit.ts` | Characters (look from agent appearance) and the cardboard material kit. |
| `ui/Panels.tsx` | Side panels: Now (objectives), Cases, Mail (threads, drafts), shell. Cases panel has "Follow this case". |
| `ui/Inspector.tsx` | Agent inspector: config versions, performance, changes, turns, memories, chat. |
| `ui/Narrator.tsx`, `ui/narrate.ts` | Bottom line: one sentence per event with weight 1–5 (`narrate`), `standing()` for quiet periods; Log toggle shows the raw feed. |
| `ui/StoryView.tsx`, `ui/caseStory.ts` | "Follow this case": `/api/runtime/cases/{id}/timeline` grouped into beats (`beatsOf`), card + strip (prev/play/next, keys ← → space), world dims and draws the case graph. Deep link `/?story=<case id>`. |
| `customer/CustomerPage.tsx`, `customer.css` | `/customer/<id>`: plain page for the customer's procurement head (stake per currency, decisions waiting, findings with evidence and mail, objectives, coverage). Read-only. Not a priority; do not extend unless asked. |
| `App.tsx`, `main.tsx` | Layout, controls (Live/Pause with confirm, Now, Cases, Mail, Replay, Customer view), routing between world and customer page. |

Endpoints used: `/api/world`, `/api/events`, `/api/events/stream`, `/api/agents[/id[/messages|/chat]]`, `/api/cases`, `/api/approvals?status=pending`, `/api/runtime/{status,pause,resume,objectives,turns,cases/{id}/timeline,approvals/{id}/decide}`, `/api/mail/{threads,threads/{id},drafts,drafts/{id}/decide}`, `/api/management/{performance,changes}`, `/api/workspace/{cid}/{files,coverage}`.
Events handled in the reducer/scene: agent.* (hired, fired, moved, status), case.* , approval.*, email.* (sent, received, draft_created), objective.updated, place.discovered (latest name wins), workspace.synced, document.read (`first`), table.loaded (`reloaded`), memory.added, message.sent, eval.scored (ignored in feed).

### Run and test

- Real: `make api` (8000), then `cd web && npm run dev` (5173). Read-only by default; Pause/Resume and draft/approval decisions are real actions.
- Mock: `make mock` (8001, separate DB), open `http://localhost:5173/?api=http://localhost:8001`.
- Single events without a backend change: in the browser console (dev only) `window.__play({id:0, ts:new Date().toISOString(), type:"email.received", agent_id:"…", customer_id:"acme", payload:{…}})`. Use this to test animations; never send real mail for testing.

### Verified in a browser vs not

- Verified on live data: world renders without console errors; follow mode (case with 182 steps → 61 beats, play, exit restores); director camera (a played reply → camera to the supplier, back after ~6 s); data room and supplier stacks from coverage; customer page incl. "See how we found this" link.
- Not verified visually: Replay growth from an empty company end to end (code path builds on events only; the Chrome extension dropped during that test); camera behaviour in fast replay; mock backend after the latest changes; small screens (< 1280 px) for the world.

### Known bugs and rough edges

- Agent-written text (objective `next_step`/`waiting_for`, case summaries) can be long shorthand; the UI shows it verbatim. Fix belongs in prompts/backend.
- Many simultaneous bubbles at one place can still overlap; `declutter()` only compacts agent tags.
- Coverage drives the live view only; during Replay the data room falls back to event counts (by design, coverage describes now).
- Places with no country in `place.discovered` show no country line.
- Bundle is one chunk (~700 kB, vite warns); fine for a demo.

### Decisions and why

- Plain three.js + HTML overlay tags (not react-three-fiber): fewer moving parts, tags stay crisp in recordings.
- Pure reducer + director: the same code builds the live world and Replay, and survives reloads (state = fold of history).
- Places are learned from events, never configured (hard rule 2); supplier ↔ case matching is by subject values, case-insensitive.
- The camera only moves on its own while the user has not taken it; a case story always wins.

### Next sensible steps

1. Verify Replay from zero end to end on live data, tune speeds and camera holds for the video.
2. A recording mode (hide controls, fixed 1080p framing) for the pitch video.
3. Tidy overlapping bubbles at busy places (queue per site, like agents).
4. Split the bundle (dynamic import of the customer page and story view) if load time matters.
