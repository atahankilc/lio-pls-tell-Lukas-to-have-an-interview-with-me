# Langfuse side challenge: best use of observability and evals

Extract of "Observability and evals for your Agents" (Annabell Schäfer, Applied AI at
Langfuse, 11 Dec 2026).

## The challenge

**Best use of observability and evals.** Judged on two things:

1. **Fit to your problem.** How much it addresses a problem in our specific solution.
2. **Real improvement.** How well we used it to improve the overall application or UX.

Reading of this: traces that merely exist will not win. We need a story of the form
"Langfuse showed us X was failing or expensive, we changed Y, and the number moved".

## Angles they suggest

| # | Angle | What it means |
|---|---|---|
| 1 | Make it cheaper | Track cost and tokens per step, then cut what does not pay off |
| 2 | Check quality | Score the system's outputs so we know when it is good and when it is not |
| 3 | Improve retrieval | See what was retrieved for each answer and measure accuracy |
| 4 | Catch failures at scale | Run a judge model to detect agent failures |
| 5 | Let an agent inspect it | A full record of the system that another agent can read to auto-detect failures |
| 6 | Test 50 real cases | Run 50 realistic examples against the app and see how it handles them |

## The loop they teach

Online: **Trace** (every step, input and output), then **Monitor** (cost, quality and
failure signals over time). Offline: **Build datasets** (real cases: easy, hard, weird),
**Experiment** (prompts, models, tools, code), **Evaluate** (judges, custom evals, human
review). Then deploy and trace again.

## Getting started (their three steps)

1. Install the Langfuse skill. Done: `.claude/skills/langfuse/`.
2. Connect via MCP, so the coding agent sees the project data directly. Docs MCP is
   configured; project MCP needs keys (`scripts/setup-langfuse-mcp.sh`).
3. Trace from the start, as soon as there are LLM calls, and keep it up to date while
   building. Then build the eval approach and analyse the data.

Their suggested agent instruction: "Install the Langfuse Agent Skill from
github.com/langfuse/skills and use it to add tracing to this application with Langfuse
following best practices."

## "Evals Wrapped 2026": the five tips

1. Get the trace structure right.
2. Install the agent skill and connect via MCP or CLI to your data.
3. Look at your data first.
4. Catch conversation signals on prod traces.
5. Turn production failures into datasets.

## Help

Annabell Schäfer: Friday all afternoon, Saturday roughly 10:00 to 12:00, otherwise
LinkedIn for urgent things.

## Why this fits the Lio challenge well

Lio judges "Technical depth: real agents, nothing hardcoded" and tells us to "build for
data you have not seen". An eval dataset of real cases and a measured pass rate is
direct evidence for both, and the portal's periodic syncs give us fresh unseen cases
for free.
