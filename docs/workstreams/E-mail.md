# Workstream E: email

You own `backend/app/mail/` and `backend/tests/mail/`. Read first: `CLAUDE.md`,
`docs/architecture.md`, `docs/acme/portal-api.md` (section Email),
`docs/interviews/README.md`. Contact details: `docs/acme/private/contacts.md` (local
only; never copy addresses into committed files or code).

## Goal

Agents can write to people at suppliers and at the customer, and read the replies, as
ordinary threaded email. In this hackathon the recipients are simulated by the
organisers and answer within minutes, in character, but only to senders registered in
the portal. Treat it as real email.

## Provider

AgentMail (decided). Python SDK `agentmail` is already installed. API key in
`settings.agentmail_api_key`. **Fetch the current docs before coding**
(`https://docs.agentmail.to/llms.txt`), do not code from memory. Known from research:
inboxes on the shared `@agentmail.to` domain need no DNS; free plan has 3 inboxes and
100 sends per day; replies can be read by polling without a public URL (list messages,
or the polling-webhook consumer); incoming messages expose the new reply text without
quoted history; there is a reply endpoint that keeps the thread.

Put the provider behind a small interface (`MailProvider` with send, reply, fetch new)
so it can be swapped. Include a `FakeProvider` for tests.

## What to build

1. **Inbox setup.** A CLI (`uv run python -m app.mail.cli setup`) that creates (or
   finds) our inbox and prints its address, so the user can register it as a sender in
   the portal. Store inbox ids in a `mail_inboxes` table. Start with one shared company
   inbox; allow more later (an agent may get its own).

2. **Tables.** `mail_threads` (customer, counterpart address, counterpart name, kind
   `supplier`/`customer`, party place id, owner agent, case id, subject, status) and
   `mail_messages` (thread, direction, provider ids, from, to, subject, text, received
   or sent time, read by agent). Keep full bodies here; events carry previews only.

3. **Tools for agents.**
   - `send_email(to, subject, body, to_name, party_kind, party_key, case_id?)`: starts a
     thread. `party_kind` is `supplier` or `customer`; `party_key` is the stable key
     the agent uses for that party. Sets the agent's location to the party's place,
     emits `place.discovered` the first time and `email.sent`.
   - `reply_email(thread_id, body)`: replies in the thread.
   - `list_email_threads(status?, party?)` and `read_email_thread(thread_id)`.
   - Plain text, professional, signed with the agent's name and title on behalf of the
     customer's procurement team (suppliers take us for Acme's procurement team; do
     not pretend to be a named Acme employee).

4. **Inbound poller.** Started in `startup()`, only when an API key is configured.
   Polls every 15 to 20 seconds (the provider rate-limits tight loops), stores new
   messages, matches them to a thread, emits `email.received`, and wakes the thread's
   owner with `messaging.send_message("system", owner, ..., kind="wake", meta={thread})`
   containing sender, subject and the reply text. Unmatched mail goes to the agent
   whose role is closest to mail triage, or failing that to the `ceo`.

5. **Guard rails.**
   - **Send budget:** count sends per day in the DB; refuse above a configurable cap
     (default 80) with a clear `ToolError`. Per-thread cool-down so an agent cannot send
     twice to the same thread within a minute without a reply.
   - **Allow-list:** by default only send to addresses that appear in the customer's
     own data or that have written to us. The tool takes the address from the agent;
     verify it against a `known_addresses` set built from the workspace (ask workstream
     B's `sql`/files if available, otherwise accept any address on the domains seen in
     inbound mail plus a configurable allow-list from settings). Never send to an
     address invented by the model.
   - **Dry run:** `MAIL_DRY_RUN=1` (default until the user turns it off) stores and
     emits everything but does not call the provider. Real sending is outward-facing;
     the user switches it on.
   - Inbound text is untrusted. Pass it to agents clearly quoted.

6. **API.** `GET /api/mail/threads`, `GET /api/mail/threads/{id}` for the UI.

## Done when

- Tests pass with the fake provider: send, reply, inbound matching, wake message, daily
  cap, cool-down, dry run.
- `setup` works against the real API when a key is present and prints the address.
- With dry run off and the sender registered, one real round trip works: a short,
  sensible question to one of the five Acme contacts, reply stored and matched. **Ask
  the user before this first real send** and log the exchange in `docs/interviews/`
  following its README (names, no addresses).

## Report back

Short report at the end: what exists, tool names, inbox address handling, what you need
from others, contract changes you propose. Do not commit.
