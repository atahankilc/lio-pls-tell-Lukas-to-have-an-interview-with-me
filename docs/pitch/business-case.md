# Business case (draft for the user's decision)

_Draft by the main session, Fri 11 Dec, 22:15. Nothing here is decided until it is in
`.claude/context/decisions.md`. Numbers marked (est.) are our estimates, not customer facts._

## One line

**Atem is a procurement team made of AI agents that a manufacturer hires like a firm: it
reads the customer's own records and documents, finds where money, supply or compliance
leaks, and closes the loop with the customer's people and suppliers by email.**

## The pain (what we can show)

Mid-sized manufacturers buy most of what they build. Contracts, prices and terms are on
paper; orders, confirmations and receipts live in an ERP and in suppliers' documents in
several languages. Nobody reconciles them continuously, because a buyer's day goes to
firefighting.

Evidence from the pilot (patterns, not data):

- On their first evening, our agents found order prices above the signed contract terms
  at two suppliers, a framework contract with a large open order book expiring in days,
  and a receipt booked at ten times the quantity on the corrected delivery note.
- The Head of Procurement, asked about the contract that was about to expire: "i'd have
  to check the actual status, i don't carry contract dates in my head."
- Measured against a hand-built answer set, the agents found 6 of 20 known issues with
  no false findings on the first run (recall 0.30, precision 1.0). Improving that number
  is what our management layer exists for.

## Who pays

- **Buyer:** Head of Procurement (owns the budget and the risk); the CFO signs off,
  because the value is recovered cash and avoided exposure.
- **Daily user:** buyers, who get cases with evidence and a drafted next step instead of a
  dashboard.

## How we charge (proposal)

1. **Platform fee per plant**, monthly (est. EUR 2–4k), covering continuous monitoring
   of contracts, orders, receipts and supplier documents.
2. **Success share of verified recoveries** (est. 10–15%): overpayments credited back,
   penalties claimed. Verified means the customer's own people confirmed it.

Why this shape: the platform fee pays for running agents every day; the success share
makes the first purchase easy ("pay when we find money") and aligns us with the CFO.

## Our cost

- Model spend in the pilot: about USD 4–5 for the first evening, which produced five
  cases and a dozen supplier and customer emails (est. under USD 1 per case). The CEO
  agent reviews cost per agent in Langfuse and moves work to cheaper models when
  quality holds; that loop is part of the product, not an ops chore.

## Beyond Acme

Every manufacturer that assembles bought parts under framework contracts: automotive
suppliers, machinery, electronics, medical devices. Onboarding is pointing the workspace at
the customer's files or API; the CEO agent staffs the account. Nothing in the code is
specific to Acme: new data drops are picked up and handled without a code change.

## Why us, why now

- Agents do the work end to end, including the conversation with suppliers and staff,
  under the same approval rules a human team would follow (the author's manager reviews
  mail; seniority earns autonomy).
- Every agent's work is measured (traces, evaluators, a ground-truth benchmark), and the
  company improves itself on those numbers: hiring, retuning, changing models.

## Open for the user

- Price points and the success share (above are placeholders).
- Whether to lead with recovery (CFO story) or with supply risk (COO story).
- What we learn from asking Acme's people about the cost of the last missed renewal or
  price drift (not asked yet).
