# Product vision

The user's idea, as told on Fri 11 Dec 2026. This is the target we steer towards. It is
built step by step along a happy path; see "How we cut it down" for what is actually in
scope first. Startup name: not chosen yet.

## The idea in one line

Not one procurement agent, but **a company made of agents** that runs procurement for
manufacturers, grows its own org chart, and manages itself with Langfuse.

## The parts

**An organisation that grows organically.** It starts with a CEO agent. Roles are hired
as the work demands: customer relations, procurement, a contract specialist, someone who
scouts new suppliers, a sales agent. One agent may own a whole customer, another a single
supplier. Nobody designs the org chart up front.

**Always at work.** Agents are not request-response. They work like employees on shift,
but without breaks: one analyses the customer's data, one handles the email, one is the
contract expert.

**Expertise comes from memory.** Each agent has its own memory. They talk to each other,
and there is a shared company knowledge base. Over time they learn the customers they
serve, how to talk to which person, how each supplier behaves, which new suppliers
exist. Seniority is accumulated memory, not a bigger prompt.

**Langfuse is the management layer, at the core.** The CEO (and an HR-like function)
runs performance reviews from Langfuse traces and evals, and acts on them:

- downgrade an agent to a cheaper model or lower effort when quality holds ("the senior
  is needlessly expensive, a junior will do"), or upgrade when it does not;
- rewrite an agent's system prompt;
- hire: configure and create a new agent, including one whose job is to fix a gap;
- decide the current metrics are the wrong ones and add a new eval, or hire someone to
  write evals; someone else checks whether an eval is itself any good.

**Sales owns the business model.** A sales agent decides whom to sell to and at what
price, keeps looking for the best model, and adjusts: if a customer needs many tokens to
be served well, pricing for that customer changes.

**Shape.** Closer to a swarm than a pipeline: everyone can talk to everyone, propose
things, and supervisors watch the system.

## The screen

A three.js world, in the style of the "Polier" mascot from the user's earlier hackathon
project (`~/Documents/construction-hackathon`, `web/src/Mascot.tsx`): small, cute,
self-designed characters (round white body, two simple eyes, one accessory that shows
the role).

- Agents walk around a space. When two talk, you see it live.
- Talking to the customer means walking to the customer's office. Scouting suppliers
  means going out on the road.
- The CEO is above the world like a god: watches from on high, punishes, and creates
  agents out of nothing.
- Click an agent to see what it is doing and what it knows, or to chat with it.

## How we cut it down (agreed)

1. **One real job first.** The company solves one Acme pain end to end with two or three
   worker agents. Which pain: decided after data discovery.
2. **An agent is a config**: role prompt, model, tools, memory. Hiring is creating a
   config; promotion or demotion is changing the model field.
3. **A narrow but real management loop.** The CEO makes one or two real decisions from
   Langfuse data that we can show with a before and after number.
4. **Sales and the full swarm come last**, or go into the pitch as roadmap.
5. **Happy path, not perfection.** Nobody expects a 30-agent company out of Acme's data;
   the point is to *see the growth*. If the real data cannot show it in time, we may use
   generated or public mock data, or a time-lapse (replaying history fast).

## Tensions to keep in view

- Lio judges procurement work on Acme's real data ("agents do real work", "do not build
  everything"). The org simulation is the vehicle; the work it does is the result. Any
  mock data or time-lapse must be clearly separate from the real-data run, because "no
  mockups" is a judging criterion.
- Organic growth needs history. One day of traces is thin; replaying the two years of
  Acme data is the natural accelerator and is still real data.
- A free-for-all swarm burns the roughly $250 budget fast. Conversation needs a reason.
