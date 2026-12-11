# Product

Scope of this file: the `web/` frontend only (workstream D). Inferred from
`docs/workstreams/D-world.md`, `.claude/context/vision.md` and `docs/architecture.md`;
no interview was held. Assumptions are marked.

## Platform

web (desktop browser, laptop screen and 1080p screen recording). Phones are not a target.

## Stack

Pinned by the brief: Vite, React, TypeScript, plain three.js. No react-three-fiber.

## Users

- The hackathon jury and pitch-video viewers: they watch without narration and must
  understand what the agents are doing.
- The founders (operators): they watch the company run, inspect an agent, talk to it.
- (Assumption) later: a procurement lead at a manufacturer who wants to see what the
  agent company is doing for them.

## Product Purpose

A live window into a company made of AI agents that runs procurement for a
manufacturer. Agents are small characters that walk between places, talk, visit the
customer and travel to suppliers. A CEO agent above the world hires, promotes, demotes
and fires them based on measured performance.

## Positioning

Not a dashboard on top of a spreadsheet. The organisation itself is the interface: you
see work happen, and every visible act corresponds to a real event from the backend.

## Operating Context

Runs next to a backend that emits an append-only event stream. The view is a pure
function of those events, live or replayed at up to 60x. It must look good empty and
fill as events arrive.

## Capabilities and Constraints

- Shows only what the event stream and API say. Nothing invented, nothing hardcoded to
  a customer, supplier or agent.
- Money is never summed across currencies.
- Smooth with 10 agents and a busy stream.

## Brand Commitments

- Character language from the user's earlier "Polier" mascot: a small round white
  body, two simple vertical eyes, exactly one accessory that shows the role.
- Startup name: not chosen yet. The UI carries no product name.

## Evidence on Hand

None that may be shown as a claim. Mock content is invented and dev-only.

## Product Principles

- Cause and effect are readable: who did what to whom.
- Charming enough to carry a pitch video, clear enough to need no narration.
- Restraint in the HUD; the world leads.

## Accessibility & Inclusion

Readable text contrast, keyboard-reachable inspector and chat, `prefers-reduced-motion`
honoured in the HTML layer.
