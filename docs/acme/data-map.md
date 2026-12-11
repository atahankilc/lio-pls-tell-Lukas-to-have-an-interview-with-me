# Data map

What the kickoff dataset (400 files, Fri 11 Dec 2026) contains and what kinds of
problems are in it. Written from three `data-explorer` runs.

This file is committed to a public repo, so it stays at the level of structure and
patterns. Record IDs, prices, names and counts per supplier are in
`docs/acme/private/findings/` (local only): `erp-and-master.md`,
`supplier-documents.md`, `receiving-and-context.md`.

**Reminder:** nothing learned here may be coded as a constant. These findings are for
choosing what to build and for eval ground truth. The product has to rediscover them.

## What exists

| Area | Content | Form |
|---|---|---|
| Master data | Products, components, BOM, site, ports, routes, carriers | Small clean CSVs |
| Purchase orders | Two years, in **two exports with different layouts** (the interface changed mid-2025): delimiter, decimal mark, date format, field names, ID formats and status codes all differ | CSV |
| Goods receipts | One row per received line, with delivery-note number, inspector, free-text remark | CSV |
| Stock | Snapshot per batch with safety stock and days of cover. Book stock, not counted. No stock-status field | CSV |
| Shipments | An ERP export of open shipments, and a hand-kept logistics spreadsheet covering the same thing | CSV, XLSX |
| Context | Company profile, contacts, approval policy, org chart, weekly production plan | MD, CSV, PDF, XLSX |
| Receiving | Scanned delivery notes for the last ten weeks only, plus one quality inspection report | JPG, PNG, PDF |
| Per supplier | Profile, parts list with master prices, one framework contract, order confirmations for the newer PO file only, a few notices (price lists, one downtime notice) | CSV, PDF, XLSX |

## How it joins

- Clean: product > BOM > component > supplier; PO line > goods receipt; stock batch >
  goods receipt; shipment > PO; order confirmation > PO (PO number is in the file name
  and header); delivery-note scan > goods receipt (note number is in the file name).
- Needs normalising: everything in the legacy PO export; the logistics spreadsheet
  (supplier by name, different separators and status words); carrier mode vocabulary.
- One supplier uses its own part numbers on all its documents; the cross-reference
  exists only in an annex of its contract.
- Not derivable: which PO line travels on which shipment when a shipment carries several.

## Document extraction difficulty

| Family | Difficulty |
|---|---|
| Order confirmations | Easy. Text layer, one layout. But the facts that matter are often in footnotes |
| Contracts | Four have a text layer; two are scans with stamps and signatures and need vision |
| Notices | Spreadsheets with the reason in a free-text cell; one urgent notice in the supplier's language only |
| Delivery-note scans | Moderate. Five languages, locale-specific number and date formats (a dot can be a thousands separator), stamps over cells, one handwritten correction. Plain OCR is not reliable; vision plus an ERP cross-check is |

No prompt-injection text was found. The traps are about **trust**: supplier documents
assert things (their own approval status, a drawing revision, delivery terms) that
Acme's records do not support.

## Problem patterns

**Contracts vs what is actually paid and delivered**
- Price increases applied to orders that the contract does not allow as done: one
  needed written agreement that is not on file, one broke a fixed-for-the-year clause,
  one was allowed with notice. The supplier master still shows the old prices, so
  nobody is comparing.
- Late deliveries are frequent at some suppliers and contracts define penalties, but
  nothing suggests penalties are ever claimed.
- Delivery terms in the ERP contradict the contract and every confirmation for one
  supplier.
- A framework contract expires within weeks with a renewal deadline days away and no
  amendment on file; open orders run past the expiry.
- A contractual notice that a supplier owed by a certain date is missing.

**Supply risk**
- More than half the parts are single-sourced. Several are below safety stock while the
  weekly plan marks them "ok", because its status ignores safety stock.
- One packaging part has about four days of cover and the week only works if one
  specific truck arrives; that order has no confirmation, and the supplier has announced
  downtime with a rush-order cut-off.
- Inbound visibility is split between the ERP and a stale spreadsheet that lacks the
  newest shipments. Shipment positions in the ERP are interpolated, not tracked.
- Open orders without an order confirmation still carry a promised date in the ERP, so
  that field does not prove a confirmation.

**Books vs reality**
- "Receiving books what is on the paper": one handwritten correction on a delivery note
  was not booked, inflating one part's stock tenfold.
- A lot that failed incoming inspection sits in stock as usable; the export has no
  status to show it. It comes from a new supplier whose conditional approval appears to
  have lapsed, and the role that must sign the concession is vacant.
- Material that is not in the BOM arrives monthly without a PO and is booked to consumables.
- A share of receipts in the scan period has no scan. A share of notes is unsigned
  although the ERP names an inspector.
- Orders closed as delivered with a few percent less than ordered and no follow-up.
  Cancellation lines that mirror lines which were in fact received.

**Master data**
- A drawing revision differs between the component master, one supplier's
  confirmations and the second source for the same part.
- A BOM line for a part that is never bought (it comes inside an assembly).

## Organisational facts that shape the product

- The approval policy assigns every approval to a named human role by order value, and
  adds rules for dock slots, unplanned air freight and new-supplier release. It is
  silent on price deviations, quantity tolerances and delegation to software. An agent
  can detect, match, draft, route and track deadlines; it cannot approve, release or book.
- One category lead position is vacant, and none of the five reachable people owns that
  category or packaging day to day. Buyers for those suppliers exist but do not answer mail.
- Limits are in EUR while orders are in four currencies; the data has no exchange rates.
