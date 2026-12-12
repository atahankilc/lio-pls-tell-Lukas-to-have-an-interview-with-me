# Business model: research and pricing

_Main session, Sat 12 Dec 2026. Research from public sources (links at the end). Numbers
marked (est.) are our assumptions. The pricing in section 3 is the current pricing,
accepted by the user (D-051, refined in D-052 and D-053)._

## 1. What procurement costs a manufacturer

### People

| Role (Germany) | Average gross salary | Employer cost (+21–25%) |
|---|---|---|
| Operative buyer | about EUR 55k | about EUR 67–69k |
| Strategic buyer | about EUR 80k | about EUR 97–100k |
| Head of procurement | about EUR 114k | about EUR 138–143k |

- Salaries: Kloepfel salary report 2025 (1,146 procurement professionals in Germany).
  Job portals report lower averages (StepStone EUR 54k for strategic buyers), so treat
  the table as the upper-middle of the range.
- Employer cost: social contributions are about 21% of gross; most guides put total
  employer add-ons at 20–25% (Destatis puts it near 29% with a wider definition).
- People are scarce: operative buyers are the most sought-after procurement role in
  Hays' skills index (index 206%), strategic buyers second (141%).

### Time

- Surveys put administrative and routine purchasing work at roughly **20–40% of
  procurement time** (vendor-sponsored surveys; no large independent study found).
- APQC: processing one purchase order costs **USD 14 (25th percentile) to USD 54 (75th
  percentile)**; the gap is driven by manual work and exceptions. About 59% of
  procurement cost is personnel.
- Top-performing procurement teams process more than twice as many orders per employee
  (APQC); world-class organisations run procurement at 18–21% lower cost as a share of
  spend (Hackett).

### Leakage (money lost after the contract is signed)

- Hackett: companies believe **up to 16% of negotiated savings are lost** to off-contract
  buying; contract compliance is 91% at top performers versus 74% at typical peers.
- Ardent Partners (via Zycus): only about 62% of enterprise spend is contract compliant.
- A whole industry lives on this: recovery-audit firms (PRGX) find overpayments (pricing
  errors, missed rebates, duplicate payments) and are paid a contingent share of what
  they recover. That makes "pay a share of recovered money" a familiar model for CFOs.

### Supply risk

- Tier-1 automotive suppliers: an idle line costs about **USD 900–2,100 per minute**
  (TeepTrak, vendor estimate). OEM supply agreements charge line-stop penalties per hour,
  quoted at USD 10k–100k+ per hour for high-volume programmes (vendor sources, contracts
  are confidential). The kickoff deck: "the cost of a line stop is the business case."

### What tools cost today

- Coupa: median about **USD 93k per year** (Vendr, 105 deals); mid-market deployments
  quoted at USD 50–250k per year. SAP Ariba is usually more expensive.
- These are software licences: the customer's team still does the work.

## 2. Value for a typical customer (est.)

A mid-sized manufacturer with **EUR 100M revenue** (est.):

| Item | Assumption | Value per year |
|---|---|---|
| Spend on bought parts | about half of revenue (est.; German manufacturing has historically had a material share around 50%) | EUR 50M |
| Procurement team | 4 operative and 2 strategic buyers (est.) | EUR 470k employer cost |
| **Time** freed | 30% of the team's time is routine work | **about EUR 140k** |
| **Money**: leakage stopped or recovered | 0.5% of spend (est., conservative against the studies above) | **about EUR 250k** |
| **Risk**: one avoided hour of line stop | USD 900–2,100 per minute | EUR 50–120k per event |

**About EUR 390k a year in time and money, plus avoided line stops.** The leakage rate is
the number to prove per customer; the Acme pilot shows the patterns (below).

**How to read the two halves.** The money (leakage) is cash that comes back or stops going
out. The time is **capacity, not a cost cut**: nobody is let go, so a CFO will not count
it as savings. We sell it as "the next buyer you do not have to hire" (operative buyers
are the hardest procurement role to fill, Hays) and as buyers moving from routine work to
negotiation and sourcing. Both assumptions (0.5% leakage, 30% routine time) are
industry estimates from mostly vendor-sponsored surveys; in the pitch they are framed as
estimates, and the proof is what our agents actually found and closed at Acme.

## 3. The business model

**One line: a procurement team made of AI agents that a manufacturer hires like a
service firm. It pays a monthly fee for the work, plus a share of the money it gets
back.**

### Who pays

- **Buyer:** the head of procurement (owns the budget and the risk). The CFO signs off,
  because the value comes back as cash.
- **Daily users:** the buyers. They get finished cases (evidence, a drafted email, a
  decision to make) instead of another dashboard.
- **Market:** every manufacturer that assembles bought parts under framework contracts:
  automotive suppliers, machinery, electronics, medical devices. Germany's Mittelstand
  first (the pilot customer and the language of the data are there).

### How we charge

1. **Monthly fee per plant, tiered by spend under management, with a supplier limit:**

   | Tier | Spend under management | Active suppliers | Fee per month | Fee per year | Included |
   |---|---|---|---|---|---|
   | Starter | up to EUR 20M | up to 25 | EUR 2,000 | EUR 24k | Contract Guard: contracts, prices, receipts, penalties, renewals |
   | Growth | EUR 20–75M | up to 75 | EUR 4,500 | EUR 54k | Starter plus Negotiator and **Shortage Radar** (line risk) |
   | Scale | EUR 75–200M | up to 250 | EUR 8,000 | EUR 96k | Everything in Growth, for larger plants |
   | Enterprise | above EUR 200M | more than 250 | custom | custom | |

   Covers continuous monitoring and the case work: contract and price checks, supplier
   chasing, decision requests to the customer's people.
   Spend measures the value at stake; the supplier count measures the work. A plant with
   EUR 20M spread over 300 suppliers is far more work than one with 6, so whichever limit
   is reached first sets the tier. The number of agents is our cost and our internal
   choice; the customer should not have to think about it. Line risk (Shortage Radar) is
   included from Growth up and not billed per event: a line stop that did not happen
   cannot be proven.

2. **Success share: 15%, on two kinds of money, together capped at the annual fee** (the
   CFO can budget the worst case: at most twice the fee):
   - **Recoveries:** overpayments credited, penalties claimed. Billed only when the money
     is real: the supplier's credit note, corrected invoice or payment is in. A decision
     by the customer's people is not enough; it starts the case's billing, the cash ends it.
   - **Negotiated savings:** a price the Negotiator holds or brings down, measured against
     the contract price on the quantities actually ordered, for the first 12 months.
     Recoveries are one-off and shrink as suppliers stop overcharging; negotiated savings
     come back with every new price round.

3. **Entry: a free one-week leakage scan** on read-only exports (no write access to the
   customer's systems, which keeps the IT security review short), then a **60-day pilot
   paid only by the success share (20% during the pilot)**, then a **12-month contract**.
   The agents' memory of a customer (people, suppliers, habits) is what makes them good;
   a yearly term protects that investment for both sides. The scan costs us about
   EUR 50–100 in model spend plus onboarding time.

### The calculation behind the prices

Assumptions (est.): spend on bought parts is about half of revenue; 30% of buyer time is
routine work; leakage is 0.5% of spend, of which half can be recovered as cash and half
is avoided going forward; employer cost EUR 68k per operative buyer, EUR 98k per
strategic buyer, EUR 140k for a head of procurement.

### Annual gain per tier

One representative customer per tier. Enterprise is priced custom; the column assumes
EUR 15k per month as an example. Negotiated savings are not counted (conservative).

**For the customer:**

| | Starter | Growth | Scale | Enterprise (example) |
|---|---|---|---|---|
| Revenue | EUR 40M | EUR 100M | EUR 300M | EUR 600M |
| Spend under management | EUR 20M | EUR 50M | EUR 150M | EUR 300M |
| Procurement team | 2 operative, 1 strategic | 4 operative, 2 strategic | 8 operative, 4 strategic, 1 head | 16 operative, 8 strategic, 1 head |
| Team cost per year | EUR 234k | EUR 468k | EUR 1.08M | EUR 2.01M |
| Time as capacity (30%) | EUR 70k | EUR 140k | EUR 323k | EUR 604k |
| Money: leakage (0.5% of spend) | EUR 100k | EUR 250k | EUR 750k | EUR 1.5M |
| **Value per year** | **EUR 170k** | **EUR 390k** | **EUR 1.07M** | **EUR 2.1M** |
| Annual fee | EUR 24k | EUR 54k | EUR 96k | EUR 180k |
| Success share (15% of the recovered half) | EUR 7.5k | EUR 19k | EUR 56k | EUR 113k |
| **Customer pays per year** | **EUR 31.5k** | **EUR 73k** | **EUR 152k** | **EUR 293k** |
| **Customer's net gain per year** | **EUR 139k** | **EUR 317k** | **EUR 921k** | **EUR 1.81M** |
| Value per EUR 1 paid | EUR 5.4 | EUR 5.4 | EUR 7.0 | EUR 7.2 |
| Share of value we capture | 19% | 19% | 14% | 14% |
| Payback | about 2.2 months | about 2.2 months | about 1.7 months | about 1.7 months |
| Leakage at which the fee pays for itself | 0.12% of spend | 0.11% | 0.064% | 0.06% |

**For us:**

| | Starter | Growth | Scale | Enterprise (example) |
|---|---|---|---|---|
| Revenue per year | EUR 31.5k | EUR 73k | EUR 152k | EUR 293k |
| Model spend (est.) | EUR 3.6k (EUR 300 a month) | EUR 7.2k (EUR 600) | EUR 12k (EUR 1,000) | EUR 24k (EUR 2,000) |
| **Gross profit** | **EUR 28k** | **EUR 66k** | **EUR 140k** | **EUR 269k** |
| Gross margin | 89% | 90% | 92% | 92% |

Support and onboarding are not in these margins.

**Year two:** recoveries shrink as suppliers stop overcharging, so the success share falls.
The avoided leakage still covers the fee, and negotiated savings (not counted above) become
the new source of the success share.

Checks:
- **The fee pays for itself at very low leakage:** the Growth fee is covered if we stop
  only 0.11% of spend from leaking, before counting a single saved hour.
- **Below one hire:** every tier costs less per year than one strategic buyer
  (EUR 98k) and works on all suppliers, every day.
- **Against software:** the Scale tier costs about what a Coupa licence costs (median
  about USD 93k), but includes the work, not only the tool.
- **Capturing 15–20% of value** leaves the customer about a 5:1 return on what they pay.

### Why this shape

- **It prices the value we create.** The fee pays for the capacity we give back, the
  share pays for the money we recover or save. For the EUR 100M example: EUR 54k fee plus
  about EUR 19k share is about **19% of the value** created, and below the cost of one
  strategic buyer (about EUR 98k).
- **It is cheaper than the alternatives.** A Coupa licence costs about USD 93k a year and
  still needs people to do the work. A new buyer costs EUR 70–100k a year and is hard to
  find.
- **The success share alone would be the wrong model.** As we work, suppliers stop
  overcharging and recoveries shrink. Line stops that never happened are hard to bill.
  The fee carries the business; the share makes the first purchase easy and keeps us on
  the CFO's side, and negotiated savings keep it alive after the first clean-up.
- **The price stays where it is.** About 15–20% of the value and a two-month payback is
  a fair ask for a new vendor; going lower buys no trust and makes us look like a cheap
  tool.
- **Seats are the wrong unit.** The agents do the work, so the customer needs fewer
  seats, not more.

### Unit economics (est.)

- Model spend measured in our live run: about USD 1.23 for 20 agent turns and about
  USD 11 for the company's first full day on the pilot. A plant should cost about
  EUR 300–1,000 a month in model spend, including reading new data drops (est.).
- Gross margin on the Growth tier: 78% at EUR 1,000 model spend, 93% at EUR 300 (est.),
  before support and onboarding. The success share is almost pure margin.
- **Langfuse makes the margin manageable:** every agent's cost and quality is traced, and
  the overseer moves work to cheaper models when quality holds. Cost per customer is
  known, not guessed.

### Onboarding without code

The agents map each customer's tables and documents onto a common data model
themselves and pick up new data drops without a code change. A second customer is
onboarding work, not a software project.

## 4. How Acme fits in the pitch

Acme is the proof for each part of the model (patterns, not data):

- **Money:** on the first evening the agents found order prices above the signed
  contract at two suppliers, and a receipt booked at ten times the quantity on the
  corrected delivery note.
- **Time:** the Head of Procurement, asked about a contract about to expire: "i'd have
  to check the actual status, i don't carry contract dates in my head." Our agents do.
- **Risk:** a framework contract with a large open order book that was expiring in days.
- **Work, not a dashboard:** the agents email suppliers, ask Acme's people for decisions
  by email, and close cases with proof.

## 5. Pitch order (user's choice, Sat 12 Dec)

**Open with money and time savings.** Line-stop risk comes after, as the upside and the
reason to stay.

1. Money: what leaks after the contract is signed (Hackett: up to 16% of negotiated
   savings), and what our agents found at Acme on the first evening.
2. Time as capacity: buyers lose 20–40% of their time to routine work, and buyers are
   hard to hire. The Head of Procurement does not carry contract dates in her head; our
   agents do the routine work and hand over decisions. "The next buyer you do not have
   to hire."
3. Price: one fee per plant plus 15% of what we recover or save, paid when the money is
   real; about EUR 73k a year for a EUR 100M manufacturer against about EUR 390k of value.
4. Upside: Shortage Radar watches the line from the Growth tier up; one avoided hour of
   line stop is worth EUR 50–120k.

Industry numbers are presented as estimates; the evidence is Acme.

## 6. Still open

- The Head of Procurement's own number for what the last price drift or missed renewal
  cost. Not asked: the user decided not to send that email. The pitch uses the
  researched benchmarks above.
- Market size: the number of German manufacturers with 50–499 employees is in Destatis
  GENESIS table 42251-0001; not pulled yet.

## Sources

- [Kloepfel salary report 2025 (logistik-heute)](https://logistik-heute.de/news/gehaltsreport-2025-so-viel-verdienen-einkaeufer-und-supply-chain-manager-deutschland-233848.html)
- [StepStone: strategic buyer salaries](https://www.stepstone.de/gehalt/Strategische-r-Einkaeufer-in.html)
- [Lexware: employer add-on costs](https://www.lexware.de/wissen/mitarbeiter-gehalt/lohnnebenkosten/)
- [finanz.de: employer contribution calculator](https://www.finanz.de/gehalt/lohnnebenkosten/)
- [Hays skills index, procurement](https://www.hays.de/personaldienstleistung-aktuell/fachkraefte-index-procurement)
- [APQC: procurement efficiency benchmarks](https://www.apqc.org/resource-library/resource/how-efficient-your-procurement-process-benchmarks-reveal-wide-performance)
- [APQC: total cost of procurement](https://www.apqc.org/resource-library/resource/benchmarking-total-cost-procurement)
- [Hackett via SCMR: world-class procurement](https://www.scmr.com/article/how_world_class_procurement_organizations_outperform)
- [Hackett: maverick spend study (Coupa PDF)](https://get.coupa.com/rs/950-OLU-185/images/19-Maverick-Spend-Report.pdf)
- [McKinsey: procurement value leakage and generative AI](https://www.mckinsey.com/~/media/mckinsey/business%20functions/operations/our%20insights/mitigating%20procurement%20value%20leakage%20with%20generative%20ai/mitigating-procurement-value-leakage-with-generative-ai.ashx)
- [Zycus: contract compliance](https://www.zycus.com/?p=246482)
- [PRGX 10-K: contingent fee model](https://www.sec.gov/Archives/edgar/data/0001007330/000100733015000002/a201410kprgx.htm)
- [Ramp: 2025 state of procurement](https://ramp.com/reports/2025-state-of-procurement)
- [Altium: hidden cost of transactional work](https://resources.altium.com/p/hidden-costs-of-transactional-work-in-procurement)
- [TeepTrak: Tier-1 downtime cost](https://teeptrak.com/en/?p=87789)
- [Tractian: OEM penalties and downtime](https://tractian.com/en/who-we-serve/vp-of-operations/automotive/challenges)
- [Vendr: Coupa pricing](https://www.vendr.com/marketplace/coupa)
- [Vertice: buying AI procurement](https://www.vertice.one/reports/buying-ai-procurement-playbook)
