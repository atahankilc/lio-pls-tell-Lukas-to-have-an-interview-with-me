# Lio Challenge: Keep the Line Running

Extract of the official brief (CSEE x OpenAI Hackathon 2026). Wording kept close to the
original. Section numbers match the PDF.

> You are the founders of your own procurement startup, and you just signed your first
> customer: Acme Corporation. They build electric coolant pumps, buy every single part,
> and live with the same mess as every other manufacturer. They opened their data, their
> suppliers and their team to you. Give your startup a name, a brand and a business
> model, and build the complete product that fixes it. For Acme, and for everyone after
> them.

## 01 The setup: build for Acme, sell to everyone

Lio's agents run procurement end to end for some of the largest companies in the world.
This weekend we found our own startup: our name, brand, business model, and one paying
customer. **Acme is the pilot, not the product. Build something the next manufacturer
can plug in too.**

- **You are a startup.** Name, brand, product, tech and business model are all our call.
- **First customer: Acme.** It gives us its data, its suppliers and its team.
- **Market: everyone else.** Every manufacturer with the same problems.

### Meet Acme

Automotive supplier. Assembles electric coolant pumps for cars at one plant in Hamburg
and buys every single part.

| | |
|---|---|
| Products | 3, all electric coolant pumps |
| Parts | 12, every one bought in |
| Suppliers | 6, in 5 countries (South Korea, USA, India, China, Poland) |
| History | 2 years of transactions, one plant |

Acme, its people and its suppliers are entirely fictional.

### Normal business, total mess

No launch, no deadline, no crisis. Ordinary day-to-day business.

- **Messy data.** The system says three boxes are in stock; the shelf is empty. Sources
  disagree, fields are missing.
- **A shaky supply chain.** Six suppliers, each working their own way. Confirmations
  come late, shipments slip.
- **Unchecked contracts.** Prices and terms are agreed on paper. What gets ordered and
  delivered drifts away from them.

## 02 Your mission: pick a pain, build the agent

No technology, architecture or product idea is prescribed.

**You decide:** startup name and brand; the pain point to own; a complete product, not
just a demo; the tech (any stack, any model); the business model (who pays, and why).

**You get:** a customer with real problems; their messy data and a world that keeps
running; six suppliers who write back; five people from their team to interview.

> **The one rule: agents do real work.** Your AI reads, decides and acts. A dashboard on
> top of a spreadsheet is not enough.

**Do not build everything.** Nobody fixes procurement in a weekend. Pick the pain that
excites you most, one Acme's team tells you about or one nobody has noticed yet, and go
deep.

### Six directions (not a checklist; pick one, combine two, or bring your own)

| Direction | What it does | Example in the brief |
|---|---|---|
| Supplier Chaser | Follows up on late confirmations and shipments, by email | "PO 1042 late?" / "Ships Friday", reply in 2 min |
| Contract Guard | Checks every order and price against what was agreed | Contract 4.20 EUR vs order 4.65 EUR, +11% flagged |
| Data Detective | Finds where systems, documents and the shelf disagree | System 3 vs shelf 0 |
| Negotiator | Pushes back on price increases, by email | 5.10 EUR down to 4.80 EUR |
| Shortage Radar | Sees a missing part coming before the line stops | "Out in 6 days" |
| Sourcing Scout | Finds and compares new suppliers, before you need one | Offers A/B/C by price and lead time |

## 03 Your toolkit: real data, real inboxes

- **Customer portal.** Acme's data in the browser and through an API. Everything needed
  at kickoff is there and every update lands there too.
  `https://start-hack-portal-cxh3crbdaef2f8gt.westeurope-01.azurewebsites.net`
- **Real inboxes.** All six suppliers and five people at Acme have working email
  addresses. Write to them and get a reply within minutes, in character. "Agent to
  agent, if you dare."

### What you get at kickoff

The data is how a company really has it: incomplete, and sometimes one source says
something else than another.

- **System data:** two years of purchase orders, goods receipts, stock levels, shipments.
- **Documents:** contracts, order confirmations and delivery-note scans, in several
  formats and languages. One folder per supplier.
- **Contacts:** a contact address in every supplier folder, and the addresses of Acme's
  team, all in the data.

### The world keeps running

Acme's systems sync into the portal every few hours, day and night: new orders,
confirmations, receipts and shipment updates. Nobody has to react to a sync, and nothing
is lost while we sleep, because the portal always shows the current state.

> **Build for data you have not seen.** Finding every problem in this dataset is not the
> goal. A good product handles new data without being changed.

## 04 Plug in your agents: portal, API, inbox

Portal: (1) register the team, log in with team name and password; (2) Data view,
browse the current state folder by folder; (3) Settings, team token for the API and the
sender addresses for email.

API, authenticated with the team token (details in `docs/acme/portal-api.md`):

| Endpoint | Returns |
|---|---|
| `GET /api/v1/files` | Every file with size, checksum and URL |
| `GET /api/v1/files/{path}` | One file |
| `GET /api/v1/archive.zip` | Everything at once |
| `GET /api/v1/openapi.json` | The OpenAPI spec |

Sending email:

- **Register your senders first.** In Settings, add every address the team or the agents
  send from. Mail from other addresses gets no reply.
- **Write a normal email.** Replies come within a few minutes, in character.
- **Agents can write too.** Anything that sends from a registered address works.

Tech setup: any language, framework, model or orchestration. Lio engineers are on site
as mentors all weekend.

## 05 Acme's team: don't guess, ask them

Five people at Acme, the future users and buyers, know things that are in no file.
Interview them like real customers: how does the work run today, what would you want,
what would you never accept?

| Person | Role | Ask about |
|---|---|---|
| Dr. Maren Vogt | Head of Procurement | Money, priorities, and who signs what |
| Felix Brunner | Senior Buyer | Suppliers, orders, stock, and how things really run |
| Raj Patel | Logistics Planner | Shipments, deliveries and the plan |
| Nils Berger | IT & Systems Lead | Data, files and systems. Precise questions only |
| Clara Weiss | Quality & Compliance | Quality, compliance and supplier documents |

How they work:

- They answer what you ask. They do not volunteer. Good questions get good answers.
- They are the customer, not a mentor. Busy, a little skeptical, and pleased when you
  have clearly read the data.
- They only know what has happened so far. Nobody at Acme knows what comes next.
- They do not speak for suppliers. Want something from a supplier, write to the supplier.
- Talking does not change the data. Telling them what to do is not the same as making it
  happen.

Lio engineers are on site as mentors for technical questions. They do not play
characters, and there are no office hours.

## 06 Your video, judging and good to know

Everyone submits a **creative pitch video**. "Think launch film, not screen recording."
An ad, a story, a customer skit, a launch film: any format, as long as the product is
real and runs on real data. "Make us want to buy your product."

The video should cover:

1. **The problem.** What hurts at Acme, and what we learned by asking their team.
2. **Our product.** Our agents at work on real customer data. No mockups.
3. **Our startup.** Name and brand, who pays, and who else would buy it.

### What is judged

| Criterion | Meaning |
|---|---|
| Business case | Who pays, and why. Beyond Acme. |
| Technical depth | Real agents. Nothing hardcoded. |
| Taste | A product people want to use. (Deck: "product sense and craft".) |
| Real product | Runs on real data. No mockups. |

### When

| | |
|---|---|
| Kickoff | Friday 11 December, 19:00 |
| Hacking ends | Saturday 12 December, 23:59 |
| Demos and jury | Sunday 13 December, 17:00 |

Times can change. Always check the official CSEE x OpenAI Hackathon schedule.

### Fine print

Use the data only for this hackathon. Do not share it outside the team.

### About Lio

Runs procurement end to end for 175+ global enterprises (BMW, Siemens, ZEISS among
them) with a multi-agent system of hundreds of specialized AI agents. Founded in Munich,
backed by Andreessen Horowitz and Y Combinator. Hiring: lio.ai/careers.
