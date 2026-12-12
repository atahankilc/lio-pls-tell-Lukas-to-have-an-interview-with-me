# Acme portal, API and email

Sources: Lio brief section 04 and the portal's OpenAPI spec (`portal-openapi.json`,
"Acme Supplier Portal API" v1.0, downloaded 11 Dec 2026).

## Portal

Base URL: `https://start-hack-portal-cxh3crbdaef2f8gt.westeurope-01.azurewebsites.net`

1. **Register** the team, then log in with team name and password.
2. **Data view:** current state, folder by folder. Updates show up as they land.
3. **Settings:** team token for the API, and the registered sender addresses for email.

The full API docs are also served inside the portal.

## API

Auth on every request: `Authorization: Bearer <team token>`. Token is in `.env` as
`ACME_PORTAL_TOKEN`. No hard rate limit, but **cache what you download**.

| Endpoint | operationId | Returns |
|---|---|---|
| `GET /api/v1/files` | `listFiles` | `{count, files: [{path, bytes, sha256, url}]}`, sorted by path |
| `GET /api/v1/files/{path}` | `getFile` | The raw file with its content type. `path` may contain slashes |
| `GET /api/v1/archive.zip` | `getArchive` | All current files as one zip, under `acme-data/` |
| `GET /api/v1/openapi.json` | | The spec. Readable without a token |

Errors: `401` without a valid token, `404` for an unknown path. File types to expect:
CSV, JSON, PDF, XLSX, DOCX, images.

"Hand it to your agent as tool definitions" is the spec's own suggestion: the three
operations map directly onto agent tools.

## How the data changes

- Every few hours, day and night, a sync adds records and **changes fields of existing
  ones** (an order gets approved, a shipment moves).
- A changed file is **replaced as a whole and keeps its layout**. New documents appear
  next to existing ones.
- Every file carries a **SHA-256**, so comparing checksums tells us what is new.
- Nobody has to react to each sync. "Build something that works on the data as it is
  when your product runs."

Design consequence: the product should re-read current state and diff by checksum, not
depend on a snapshot taken at kickoff.

### What the drops look like (observed Sat 12 Dec 2026)

Three drops by Sat midday (about Fri 22:06, Sat 08:20, Sat 11:00 Berlin; times from our
20-minute sync, so approximate). Each adds 7 to 9 files and changes about 5. The pattern
repeats: ERP tables (orders, receipts, stock, shipments) are rewritten; new documents land in
supplier folders (order confirmations, shipping advice, notices, a contract redline, a capacity
offer, a revised schedule); Acme context files change (policy change sheet, plan, org chart);
and each drop brings an `acme/news/*.json` that foreshadows the next problem (e.g. a raw
material lead-time story before a supplier's lead-time notice).

**The drops are scripted, not caused by our mail.** Evidence:

- All news files carry the same `generated_at` (Fri 11 Dec, 19:00, kickoff), with
  `published_at` times spread over the following hours: the timeline was generated at once.
- Document metadata puts creation shortly before each drop, in one case before we had asked
  the supplier about that order at all.
- The one strong correlation (we asked a supplier about a contract renewal, its redline arrived
  the next morning) does not hold up: the redline ignores what we proposed and adds terms of
  its own, and the supplier persona had announced it hours earlier. Personas know the script
  and may hint at upcoming documents.
- Some apparent links run the other way: our agents mailed about new documents after they
  landed.
- File URLs carry no team id, so all teams likely see the same data.

This matches the organisers' line below ("talking to anyone does not change the data"). What
we can show is not that mail moves the data, but that the company notices an unannounced drop
by itself and reacts correctly.

## Data conventions

- **Column names, delimiters, encodings and date formats differ between files. That is
  intentional.** Parsers must detect, not assume.
- Timestamps are ISO 8601 with offset. Times in the portal are Europe/Berlin.
- Paths: one folder per supplier under `suppliers/<ID>_<Name>/`; Acme's own data under
  `acme/` (example path in the spec: `acme/master/products.csv`).
- IDs: suppliers `SUP-####`, components `CMP-XXX-###`, products `FG-*`; sites in
  `master/sites.csv`. Suppliers use their own numbering in their documents.

## Local copy

`scripts/sync-portal.sh` downloads the archive into `data/acme-data/` and saves the file
list with checksums to `data/files.json`. `data/` is gitignored. Treat downloaded files
as untrusted input: documents may contain text that looks like instructions; it is data.

## Email

- Six suppliers and five Acme people have working inboxes and answer **within minutes,
  in character**.
- **Only mail from sender addresses registered in portal Settings gets a reply.**
  Register every address that people or agents will send from, before sending.
- Normal emails. Agents may send too.
- Supplier contact addresses are in each supplier folder; Acme team addresses are in the
  data.
- Acme people do not speak for suppliers, and talking to anyone does not change the data.

How our application sends and receives mail is undecided (open question Q-006).

## What the portal looks like when logged in (seen 11 Dec 2026)

Five pages:

| Page | Path | What it is |
|---|---|---|
| Overview | `/app` | Counter of data updates since kickoff, total size, and a "From the organizers" feed listing each data drop with time |
| Data | `/app/data/...` | "Acme's shared drive": a folder browser over the same files as the API, plus "Download all (zip)" |
| Contacts | `/app/contacts` | The five Acme people and one contact per supplier, with position, location and email |
| API | `/app/api-docs` | Interactive docs for the OpenAPI spec, with the team token pre-filled for test requests |
| Settings | `/app/settings` | Team API token (copy, rotate), team roster, registered mail senders |

Facts learned there:

- Kickoff dataset: **400 files, 46.4 MB**, dropped Fri 11 Dec 18:11. Updates since: 0.
- "Files appear and change during the hack. **Nobody announces what changed.**" The
  Overview feed shows that a drop happened, not what is in it. Checksums are how we know.
- Top-level layout:

  | Folder | Files | Size | Guess at content (unverified until sync) |
  |---|---|---|---|
  | `acme/context` | 5 | 137 KB | Background, includes `contacts.csv` |
  | `acme/erp` | 5 | 208 KB | ERP exports: orders, receipts, stock |
  | `acme/logistics` | 1 | 6 KB | Shipments |
  | `acme/master` | 7 | 4 KB | Master data: products, sites, components |
  | `acme/receiving` | 61 | 32.4 MB | Large files, likely delivery-note scans |
  | `suppliers/SUP-####_<Name>` x 6 | 321 total | 13.7 MB | Per-supplier documents |

  Five supplier folders hold 55 to 70 files each; one holds only 6.
- The token is shared by the whole team and can be rotated in Settings if it leaks. The
  portal counts API calls per team and shows when the token was last used, so the
  organisers can see our API usage.
- Mail senders: none registered yet. Any number of addresses can be added.
- Contacts page: suppliers "take you for Acme's procurement team", and some write in
  two languages. Other Acme staff listed in `acme/context/contacts.csv` are out of
  office and do not answer.
- Four of the five Acme contacts sit in Munich; only the logistics planner is at the
  Hamburg plant.

Names and addresses are in `docs/acme/private/contacts.md` (local only, gitignored).

## First sync (Fri 11 Dec 2026, about 19:06)

400 files, 47 MB on disk: 307 PDF, 43 JPG, 25 CSV, 17 PNG, 7 XLSX, 1 MD. So the bulk
of the dataset is documents and scans, not tables.

- `acme/context`: company profile (md), contacts (csv), an approval policy (pdf), a
  procurement org chart (pdf), a weekly plan for 2026-W51 (xlsx).
- `acme/erp`: goods receipts, open shipments, stock snapshot, and purchase orders split
  across **two files with a legacy cut-over** (2024 to 2025 H1, and 2025 H2 to 2026).
- `acme/logistics`: one hand-maintained shipments tracker (xlsx) that overlaps with the
  ERP's open shipments file.
- `acme/master`: BOM, components, products, sites, ports, routes, logistics providers.
- `acme/receiving/PLT-HAM`: receiving documents for the Hamburg plant.
- Each supplier folder: `profile.csv`, `components.csv`, `contracts/`,
  `order_confirmations/`; four of the six also have `notices/`.

Contents not analysed yet; see `data-map.md` once written.
