# Acme Corporation

Fictional. Source for this page: Lio brief, unless noted.

## Facts

- Automotive supplier. Assembles **electric coolant pumps** for cars.
- **One plant, in Hamburg.**
- Buys every single part: **12 parts** for **3 products**, from **6 suppliers** in
  **5 countries**: South Korea, USA, India, China, Poland.
- Two years of procurement transactions are open to us.
- Situation: no launch, no deadline, no crisis. Ordinary daily business.

## Known problem areas

| Area | What the brief says |
|---|---|
| Messy data | System stock and the physical shelf disagree. Sources contradict each other. Fields are missing. |
| Shaky supply chain | Each supplier works its own way. Confirmations come late. Shipments slip. |
| Unchecked contracts | Prices and terms are on paper. Orders and deliveries drift away from them. |

## People (our future users and buyers)

| Initials | Name | Role | Knows about | Note |
|---|---|---|---|---|
| MV | Dr. Maren Vogt | Head of Procurement | Money, priorities, who signs what | Likely economic buyer |
| FB | Felix Brunner | Senior Buyer | Suppliers, orders, stock, how things really run | Likely daily user |
| RP | Raj Patel | Logistics Planner | Shipments, deliveries, the plan | |
| NB | Nils Berger | IT & Systems Lead | Data, files, systems | "Precise questions only" |
| CW | Clara Weiss | Quality & Compliance | Quality, compliance, supplier documents | |

"Likely" notes are our guess, not from the brief. Confirm in interviews.

Their email addresses are in `docs/acme/private/contacts.md` (local only). Do not copy
them into committed files. Per the portal, four of them sit in Munich and only Raj Patel
is at the Hamburg plant; Felix Brunner's title is Senior Buyer (Electronics).

Behaviour to plan for: they answer only what is asked, are busy and a little skeptical,
like it when we have read the data, know only the past, do not speak for suppliers, and
telling them something does not change any data.

How decisions reach them (from their replies to our decision requests, Sat 12 Dec; D-056):
- Policy PP-07 gives value limits per role and sends every action without a rule to the Head of Procurement as an
  exception, so MV received about three in four of our decision requests. She answers in minutes but writes the
  same guardrails again and again.
- Her standing pattern: no-cost supplier chases (earlier or split delivery, holds) may go ahead without asking; any
  spend, booking, accepted date, charge, settlement or notice comes back to her, in writing and documented under
  PP-07. She names owners: quality and drawings to CW, physical movement and shipment checks to RP, supplier
  messages and planning to FB (with RP), contract wording to Legal.
- FB wants to see supplier messages before they go out in his name and routes contract and formal-claim questions
  to the category lead and Legal with MV.
- The learned instructions live as `guidance` claims per person in the live database, with their quotes.

## Suppliers

Six, one folder each in the portal under `suppliers/<ID>_<Name>/`, IDs of the form
`SUP-####` (source: API spec). Each folder has a contact address. Suppliers use their
own numbering in their documents, so their references will not match Acme's IDs
directly. Documents come in several formats and languages.

| ID | Name | Country | Parts | Behaviour notes |
|---|---|---|---|---|
| _see `private/contacts.md` for names; fill parts and behaviour from data_ | | | | |

## ID conventions (source: API spec)

| Thing | Pattern |
|---|---|
| Supplier | `SUP-####` |
| Component | `CMP-XXX-###` |
| Product (finished good) | `FG-*` |
| Sites | listed in `master/sites.csv` |

## Glossary (general procurement terms, for agents new to the domain)

| Term | Meaning |
|---|---|
| PO | Purchase order: Acme's order to a supplier |
| Order confirmation (OC) | Supplier's acknowledgement of a PO with confirmed price, quantity and date |
| Goods receipt (GR) | Record that a delivery physically arrived at the plant |
| Delivery note | Paper that travels with the shipment and lists what was sent |
| Lead time | Time from order to delivery |
| Three-way match | Comparing PO, goods receipt and invoice (here: also contract and confirmation) |
| Line stop | Production halts because a part is missing. The expensive event this challenge is named after |
