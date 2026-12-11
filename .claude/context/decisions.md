# Decisions

Append-only log, newest last. A decision that is reversed gets a new entry that names
the one it replaces; old entries are not edited.

Format:

```
## D-00X  Title  (date, who decided)
Decision: ...
Why: ...
Consequence: ...
```

---

## D-001  We do the Lio track  (11 Dec 2026, user)
Decision: Our main challenge is Lio's "Keep the Line Running".
Why: User's choice.
Consequence: Deliverable is a real agentic product on Acme data plus a creative pitch video.

## D-002  We also enter the Langfuse challenge  (11 Dec 2026, user)
Decision: Langfuse is used for tracing and evals, and we aim for "best use of observability and evals".
Why: It has its own prize and fits an agent product.
Consequence: Tracing from the first LLM call. We need a visible, measured improvement
that came out of Langfuse data, not just traces that exist.

## D-003  Claude Code is the only coding agent  (11 Dec 2026, user)
Decision: Only Claude Code writes code in this repo. No other AI coding agents.
Why: User's choice.
Consequence: OpenAI is used only at application runtime, never as a coding tool.

## D-004  Two LLM providers at runtime  (11 Dec 2026, user)
Decision: The application may use both OpenAI (about $150 credits) and Anthropic
(about $100 credits). The user has no preference for the order.
Why: Both budgets are available.
Consequence: See `providers.md`. Which provider does what is still open (Q-010).

## D-005  Portal data stays out of git  (11 Dec 2026, Claude, follows from the rules)
Decision: `data/` and the source PDFs are gitignored. Docs describe data, they do not copy it.
Why: The GitHub repo is public and the Lio fine print says the data must not be shared
outside the team.
Consequence: Every machine syncs its own copy with `scripts/sync-portal.sh`.

## D-006  Product direction: a self-managing company of agents  (11 Dec 2026, user)
Decision: We build the vision in `vision.md`: an organisation of agents that grows
organically, with Langfuse as the management layer (CEO hires, reviews, retunes).
Why: User's idea. Fits the Langfuse challenge closely and gives "sell to everyone" a
natural form.
Consequence: Supersedes the open product question Q-040 at the level of concept; the
concrete first pain is still open.

## D-007  Build it as a vertical slice  (11 Dec 2026, user, on Claude's proposal)
Decision: One real Acme job with two or three worker agents; agent = config (role
prompt, model, tools, memory); a narrow but real CEO loop driven by Langfuse data;
sales and full swarm last or as roadmap.
Why: About 28 hours left and Lio judges real procurement work on real data.
Consequence: Anything that widens beyond the slice waits until the slice runs end to end.

## D-008  The first pain is chosen after data discovery  (11 Dec 2026, user)
Decision: We do not pick the Acme pain until the data has been explored.
Why: Evidence first.
Consequence: Three `data-explorer` runs started Fri evening; results go to `docs/acme/data-map.md`.

## D-009  Happy path over completeness; mock data or time-lapse allowed  (11 Dec 2026, user)
Decision: We pick a happy path and do not chase perfection. To make organisational
growth visible we may generate or find mock data, or replay history as a time-lapse.
Why: The point is to see the growth, not to end up with a 30-agent company.
Consequence: Mock or replayed runs must be kept visibly separate from the real-data
run, since "no mockups" is a Lio criterion (Claude's caveat).

## D-010  Parallel implementation across several Claude Code sessions  (11 Dec 2026, user)
Decision: Implementation is split into workstreams that separate Claude Code sessions
build in parallel. The main session tells the user when to open one and with what brief.
Why: Speed.
Consequence: Interfaces between workstreams are written down before sessions start;
each session works in its own git worktree or branch. Still Claude Code only (D-003).

## D-011  Frontend: a three.js agent world  (11 Dec 2026, user)
Decision: The UI is a three.js scene with Polier-style characters walking around,
visiting the customer or suppliers, a god-like CEO above, click to inspect or chat.
Why: User's vision; also serves "taste" and the pitch video.
Consequence: The backend must emit a live event stream (who does what, who talks to
whom, where). Frontend is not the first priority but can be built in parallel against
that stream.

## D-012  Stack  (11 Dec 2026, Claude, delegated by user: "whichever is better")
Decision: Backend Python 3.12 + FastAPI + SQLAlchemy + Postgres (Docker), managed with
`uv`. Frontend React + Vite + TypeScript + plain three.js. Anthropic and OpenAI SDKs
behind a thin provider layer, every call traced in Langfuse. No agent framework: our
own small agent loop, because agents are configs that the CEO changes at runtime.
Why: Fastest path to a working system for this team; Python has the best document and
data tooling; a custom loop keeps "agent = config" simple and fully traceable.
Consequence: The earlier hackathon project (`~/Documents/construction-hackathon`) may be
mined for ideas and the mascot style, but nothing is copied for convenience at the cost
of quality; this is a new build (user's instruction).

## D-013  Email through AgentMail  (11 Dec 2026, user)
Decision: The app sends and receives email through AgentMail inboxes on the shared
`@agentmail.to` domain. No new Google account, no own domain.
Why: Works without DNS; has threads, reply and polling. Resend would need a domain.
Consequence: Free plan limits (3 inboxes, 100 sends a day, a footer). Mail sits behind a
provider interface. The inbox address must be registered as a sender in the portal.

## D-014  First job: contract compliance. First hire trigger: the carton shortage  (11 Dec 2026, user, on Claude's proposal)
Decision: The company's first real job for Acme is contract compliance (prices and
orders against framework contracts, unclaimed penalties, expiring contracts), acting by
email and routing decisions to Acme's people. The shortage risk on a packaging part is
the second job and the event that makes the CEO hire a chaser.
Why: Largest and clearest money, clean business model (share of recovered money), real
actions by email, natural role split, and measurable evals because we know the answers.
Consequence: Books-versus-reality (receiving scans) is out of scope for now.

## D-015  Parallel sessions share one directory, split by path  (11 Dec 2026, Claude; refines D-010)
Decision: Sessions do not use worktrees or branches. Each owns a path
(`docs/architecture.md`, Layout and ownership), nobody but the main session commits.
Why: No merge work, no need for an initial commit before starting, and the code is
structured as independent modules loaded through `app/plugins.py`.
Consequence: Shared files are touched only through `uv add` and the main session.

## D-016: The startup is called "Atem" (Fri 11 Dec, evening)

The user: "Atem şirketin adı"; the site atem-lab.com (the user's real startup site) goes
at the bottom of mail signatures. The AgentMail inbox carries the
`atem-lab` name. Used from the first email to Acme onwards. Not yet decided: whether
agents state in their mail that they are AI agents (main session recommends yes), and
whether hired agents get generated personal names.

## D-017: Agents say they are AI agents in their mail; first real mail is sent by an agent (Fri 11 Dec, evening)

The user: "yazsın". Signature of agent mail: name, "<title> (AI agent), Atem", "on
behalf of <customer> Procurement", atem-lab.com. Hired agents get generated personal
names. The founder does not send mail by hand under their own name: the first real mail
to Acme is found, written and sent by a hired agent, with the user approving the first
ones before they go out.

## D-018: Outgoing mail is approved by the author's manager; approval can be delegated (Fri 11 Dec, evening)

The user: "o işle kim sorumluysa o onaylar. Bir şirkette her şeyi CEO mu onaylar ... şirket
büyüyünce onun da delegasyonu yapılır". A draft goes to the author's manager in the org
chart, who approves or rejects it with a note. A manager can let a report send without
review (`scope.mail_autonomy = "send"`) when the numbers support it, and take it back.
The founder reviews only mail by the top agent, and can still decide any draft.
Refined the same evening: "senior ... zaten o bilmeli neyi nasıl yapması gerektiğini, o gidip kimden izin
istesin". Default autonomy follows the tier: senior sends without review, mid and junior go to their
manager. An explicit setting from above overrides it both ways (block a senior, trust a junior).
Until this is live, the main session reviews drafts as the founder's stand-in ("sen araya giren kişi ol").
Consequence: replaces the founder-approves-everything default of D-017.
