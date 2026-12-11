---
name: checkpoint
description: Bring the project context files up to date so a fresh session can continue from them. Use after a decision, after new facts from data or interviews, after finishing a chunk of work, before a break, and whenever the user says checkpoint, save state, or wrap up.
---

# Checkpoint

Update the context files from what happened in this session. Edit in place; do not
create new summary documents.

1. **`.claude/context/project-state.md`**: set the phase, move finished items to Done,
   refresh "Blocked on the user" and "Next", update the "Last updated" line with the
   current date and time (Europe/Berlin).
2. **`.claude/context/decisions.md`**: append one entry per decision made since the
   last checkpoint, next free `D-0XX` number, with who decided and why. Never edit old
   entries; a reversal is a new entry naming the one it replaces. Only record what the
   user actually decided or approved. Your own proposals are not decisions.
3. **`.claude/context/open-questions.md`**: move answered questions to "Answered" with
   the answer and its source; add new ones with the next free ID and who can answer.
4. **`docs/acme/`** and **`docs/interviews/`**: make sure new customer facts and any
   email exchange from this session are logged there.
5. **`CLAUDE.md`**: touch only if a rule, path or the tooling status changed.

Before saving, check the public-repo rule: no rows from `data/`, no real email
addresses, no keys.

Finish with a three-line summary to the user: what changed in the files, what is
blocked on them, what is next. Do not commit unless asked.
