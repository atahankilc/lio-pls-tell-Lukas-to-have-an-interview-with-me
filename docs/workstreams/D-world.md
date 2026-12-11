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
