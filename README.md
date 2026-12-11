# Lio Challenge: Keep the Line Running

Our entry for the Lio track of the CSEE x OpenAI Hackathon 2026 (Munich, 11 to 13
December 2026), also competing in the Langfuse observability and evals challenge.

The task: found a procurement startup, take the fictional manufacturer Acme Corporation
as first customer, and build a real agentic product on its data. Product, name and stack
are not chosen yet.

## Layout

```
CLAUDE.md                 Rules and map for the coding agent
.claude/context/          Project state, decisions, open questions, LLM provider policy
.claude/agents/           Subagents: data-explorer, jury-reviewer, langfuse-analyst
.claude/skills/           langfuse (official skill), checkpoint
docs/challenge/           What the organisers told us
docs/acme/                What we know about the customer, portal and API
docs/interviews/          Log of conversations with Acme's team and suppliers
scripts/                  Portal sync, Langfuse MCP setup
data/                     Local portal data (gitignored, confidential)
```

## Setup

```bash
cp .env.example .env            # then fill in tokens and keys
scripts/sync-portal.sh          # download Acme's data into data/
scripts/setup-langfuse-mcp.sh   # connect Claude Code to the Langfuse project
```

The Acme data is confidential and for this hackathon only. It is not in this repository.

The Langfuse skill in `.claude/skills/langfuse/` is from
[langfuse/skills](https://github.com/langfuse/skills) (MIT, see the LICENSE file there).
