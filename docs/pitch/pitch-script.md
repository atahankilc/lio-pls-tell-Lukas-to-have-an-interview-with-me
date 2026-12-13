# Atem: pitch video script (v3, told on the product)

_Sat 12 Dec 2026, main session, refactor of Melike's v2 (D-068, D-069). v2 is in git history (commit 0f0fb80).
Length 5:00. Everything between the opening and the close is a screen recording of the running app on Acme's real
data, with voice over it. The opening and the close are a paper-cutout film of the two of us
(`docs/pitch/opening/story.html`), the only illustration in the film. Figures in brackets `[…]` are measured; refresh them
before recording (table at the end). About 140 spoken words a minute._

**One sentence:** Atem is a procurement team made of AI agents that starts from nothing at a new customer, grows
into the work, and gets better every day: about the customer, about its suppliers, and about how to run itself.

**The thread through the film:** time. We do not show a finished dashboard. We show a company being born on the
timeline and learning as the hours pass. Every scene is a moment on that timeline.

---

## 0. Opening (0:00–0:25): us, losing it

**Built:** `docs/pitch/opening/story.html?part=open`, rendered to `opening/out/story-open.mp4` (28 s, the last
2 s fade to the product's background colour and overlap section 1). README in `opening/`. Melike's first version
(`scene.html`, the office passing the problem to the lead) stays as the fallback.

**The idea:** the pain is ours, not a stock office's. A paper-cutout film: our own heads, cut from photos of
us (happy, shocked, sad, desperate), on drawn bodies in a drawn office. No narrator; we speak to each other.

| Time | On screen | Said (speech bubble and voice) |
|---|---|---|
| 0:00 | 9:00, sun in the window. Atahan at his desk, happy. Melike walks in with a coffee, happy. Plucked guitar, birds. | Melike: *"Morning! The pump housings for next week... we're all good, right?"* |
| 0:05 | Atahan, thumbs-up mood, starts typing. | Atahan: *"Totally. Let me just check."* |
| 0:07 | A card pops out of his laptop, big in the middle: **NOBODY'S TASK** · confirm delivery date · no owner. It gets taped to the wall. | Atahan: *"Hm. Who owns this one?"* Melike (shocked): *"...I thought you did."* |
| 0:11 | **FOLLOW-UP** · last chased 23 days ago · no reply. Atahan's face goes to hands-on-head. | Atahan: *"We never followed up?!"* |
| 0:13 | **CONTRACT § 7.2** · late-delivery penalty · never claimed. Melike sad. One strip of tape on the "ZERO DEFECTS · it starts with you" poster gives; it swings and hangs crooked (creak, thump). | Melike: *"There was a penalty clause?"* |
| 0:15 | **CONTRACT** · auto-renews in 4 days. Smoke rises from behind the laptop; Melike's coffee mug slips out of her hand and shatters, a puddle spreads. | Atahan: *"It renews in FOUR days?!"* |
| 0:16.5 | The rush: eighteen more cards fly onto the wall, faster and faster; the clock spins to night, coffee mugs pile up, paper stacks up, the phone rings, the room darkens and shakes. The paper stack on the desk catches fire, then the bin; late cards arrive already burning; the plant wilts. Melike pouts. | (sound only: ticking, pops, the phone, fire crackle, a rising drone) |
| 0:20 | **Freeze.** Hard cut of the sound, the frame goes grey; the camera pushes in on our two faces at their lowest. A heartbeat. | |
| 0:22 | Caption over the frozen faces. | Melike, quietly: *"Okay. Let's take a breath."* |
| 0:25 | An inhale and an exhale; the frame fades to the product's background colour, where section 1 starts. | |

The four hero cards are the three pains we heard most: work nobody owns, threads nobody follows up, contract
clauses nobody reads (the penalty and the renewal). Every card text is a generic example, never portal data.

**Voices:** generated scratch voices for now (ElevenLabs, a different voice for each of us,
`opening/story_voice.py`). Better: we record the lines ourselves on a phone and drop them in
`opening/vo_story/own/<id>.wav`; the mix picks them up (`story_audio.py`). Our own voices are the point.

## 1. Day zero: one agent, one customer, a pile of files (0:25–0:45)

**On screen:** Timeline at its very first event, Week scale, playhead at the left edge. The map is almost empty:
our building, the jury bench. The first hire drops in (crate, "Joined"); the first message to it reads *"You are
now the account lead for Acme Corporation."* It walks to the data room; "Syncing the customer's files": 408 files.

**Voice:**
> Day zero. Atem has one employee and one new customer: Acme, an automotive supplier in Hamburg. Twelve parts,
> six suppliers, five countries, two years of records. We tell one agent who the customer is and where its files
> are. That's the whole setup.

## 2. Time-lapse: the company grows into the work (0:45–1:30)

**On screen:** Press Play at 60x. In order, as they happen in the event log:
1. Papers fly from the customer's building into the data room; the shelves fill; the reader shows
   "<document type> · N records"; "Map redrawn · N kinds of record".
2. Supplier buildings appear one by one as they are discovered, roads unroll to them.
3. The auditor runs the checks: "N findings · M new"; case cards fly to desks; blocks rise in front of each company.
4. "Hired" stamps: the overseer hires case owners, one per supplier; desks fill on the work floor.
5. Letters start flying to suppliers and back; a portal sync drops a crate: "New data · N files".
Hold for a beat on the full world.

**Voice:**
> Here is the first day, fast-forwarded. Every file is read once, in any format and language, and mapped onto one
> common model of orders, receipts, contracts and stock. Nothing is built for Acme: the same checks run on every
> customer. Each time new data lands, they run again, and every problem becomes a case with an owner.
>
> Nobody designed this org chart. As the work grew, the overseer hired: one owner for each supplier. By the
> evening Atem had opened [73] cases.

## 3. One case, with a human in the loop (1:30–2:20)

**On screen:** Switch to **Cases** (top centre). In the list, filter **Your move** and pick a case with a clear arc
(a price above contract or a late confirmation, closed or worked without a founder hint). The case opens as a
flow chart: lanes **Data & detection**, **Our team**, **Checks**, **Customer**, **Suppliers**; time runs left to
right.
1. Press **← Start**, then follow the cards to the right: **Problem found** → **Case opened** → **Worked on it**
   → **Mail sent** to the supplier → **Reply received** minutes later. Click the **Problem found** card: the
   **Picked step** tab on the right shows the full text with the quoted source.
2. Click the supplier's name in the lane column: the chart shows only what involves them (click again to undo).
3. Right column, **Your move** tab (pulsing): the draft "Mail waiting for your OK". Edit one line, pick the reason
   under "What did you change?", type in "A line for the team", **Send my version**. The chart gains a
   **Draft review** card and a **Mail sent** card.
4. In the same tab, a "Decision for you" card: options, "Recommended by …", evidence. Hover the "After this one,
   stop asking me for" chips (case, supplier, person, agent, customer); the **The case** tab has
   **Stop asking me on this case**.
5. Back on the **Map**, click an agent; in the Inspector's chat type "What are you waiting on?" and let the answer
   come (live mode only).

**Voice:**
> Zoom into one case. The owner quotes its source, writes to the supplier from Atem's own inbox and chases until
> it has an answer. Suppliers answered [84] percent of our asks, in a median of [three] minutes.
>
> But nothing binding leaves without a person. When a step would commit Acme's money or a date, the draft waits
> here, with the whole case beside it. I change one line and say why: that edit becomes a rule every agent
> follows, and the mail checker checks for it. Decisions come as one question with a recommendation. When I trust
> The decision is always yours. Hand it over when you trust the team, or stay in every step. And I can ask any
> agent, any time, what it is doing.

## 4. It learns, all the time (2:20–3:15)

**On screen:**
1. **Learned from you** card: rules with their quotes, "from your edit of draft #N", "from replies".
2. A rulebook on a decider's desk thickens ("learned"); tooltip "<name>'s standing instructions".
3. An agent's Inspector, "What it knows": behaviour patterns about a supplier, each with the supplier's own words.
4. **Jury** tab: judges with "Catches bad" / "Passes good" gauges, "trusted" vs "in training", the label sources.
   On the map the jury bench and the mail desk ("N passed · M sent back").
5. Inspector of an agent: "Latest trace in Langfuse" → cut to Langfuse: the trace, its scores.
6. Inspector: "How it got here" (Up to / Down to) and "Changes tried, predicted against observed"; the
   "Experiment run" and "Review · verdict" stamps on the map.

**Voice:**
> While you watch, the agents keep working, and keep learning. They learn the customer: [98] standing
> instructions from the replies of Acme's people, so they stop asking what was already answered. They learn the
> suppliers: who answers fast, who promises Monday, who pushes back, each pattern backed by the supplier's own
> words. With those patterns, pointless questions fell by half in our first, small test.
>
> And they learn how to run our own company. Judges check every mail before it leaves and every finding against
> its source, and each judge is itself tested before it counts. All of it lands in Langfuse. That data trains the
> judges, and the overseer reads it to manage the team: it hires, moves agents between junior and senior models,
> and runs experiments that end in a computed verdict, not a guess.

## 5. What we built, honestly (3:15–3:35)

**On screen:** The brief's six directions as a card over the map, each with a mark: live / early / not built.

| Direction | Where Atem stands |
|---|---|
| Supplier Chaser | **Live.** Asks, follows up, respects the supplier's own date, watches goods already shipped. |
| Contract Guard | **Live.** Price against contract, unclaimed penalties, renewal deadlines. |
| Data Detective | **Live.** Delivery note against booking, receipt without order, drawing revision. |
| Shortage Radar | **Early.** Projects stock-outs from the plan; "Runs out first" card; still tuning (some false alarms). |
| Negotiator | **Built, no win yet.** Pushes back inside a ceiling the decider sets; every offer waits for a person. |
| Sourcing Scout | **Not built, by choice.** |

**Voice:**
> The brief named six directions. We run four, Negotiator has no win yet, and we chose not to build sourcing. We
> went deep instead of wide.

## 6. What hurts at Acme, and what changed (3:35–4:05)

**On screen:** The Now card: "Cases · from finding to an outcome" funnel, then the scorecard "What it is worth ·
beyond money". Then the vault in the overseer's office: at risk, claimed, recovered.

**Voice:**
> Asked how the work really runs, Acme's Head of Procurement told us: "I don't carry contract dates in my
> head." A key contract was four days from its deadline.
>
> Atem now flags problems a median of [17] days before the part is needed, for about [seventy] cents a case.
> [14] claims are out with suppliers. Recovered so far: zero. Money counts only when the supplier's own document
> says it came back.
>
> And yes, we wrote a lot of email. That was on purpose: in the pilot we were learning Acme's people and suppliers,
> and testing which way works. In production, Atem asks far less.

## 7. Business model (4:05–4:35)

**On screen:** One card, built row by row (D-051 to D-053; Acme's figures are illustrative, D-069).

| | **Starter** | **Growth** | **Scale** | **Enterprise** |
|---|---|---|---|---|
| Spend under management | up to €20M | €20–75M | €75–200M | above €200M |
| Active suppliers | up to 25 | up to 75 | up to 250 | more than 250 |
| **Per month, per plant** | **€2,000** | **€4,500** | **€8,000** | custom |
| Covers | Contract Guard: prices, receipts, penalties, renewals | Starter + Negotiator + Shortage Radar | Growth, for larger plants | custom |
| Success share | 15 % of money that actually comes back, capped at the annual fee | | | |

Small line under it: *Acme, Starter: about €18M spend → about €182k a year in value (leakage stopped, buyer time
back) for about €31k. Estimate.* Footer: *Free one-week scan on read-only exports → 60-day pilot paid by results
→ 12 months.*

**Voice:**
> Atem is hired like a team, not licensed like software. A monthly fee per plant, set by the spend and the
> suppliers we manage, plus fifteen percent of the money that actually comes back, billed only when it is in.
> For a plant like Acme that is about thirty thousand euros a year, less than half the cost of one buyer. The Head of
> Procurement buys it; the CFO signs, because it comes back as cash.

## 8. The next customer starts smarter (4:35–4:50)

**On screen:** Back on the full map, timeline at live. The overseer's office; the playbooks; the jury bench.

**Voice:**
> And the next customer starts smarter. The checks and the data model are built, every new hire inherits its
> role's playbook, and the judges come already trained. Every customer makes Atem better for the next.

## 9. Close (4:50–5:00): the same question, a calm answer

**Built:** `opening/story.html?part=close`, rendered to `opening/out/story-close.mp4` (15.8 s; over the 10 s slot,
see below).

| Time | On screen | Said |
|---|---|---|
| +0:00 | The same office, the next morning. The four cards from the opening are still on the wall; one after the other they turn green, **Handled**, and lift off. | (chimes) |
| +0:01 | Melike walks in with her coffee, happy. | Melike: *"The pump housings for next week... we're good?"* |
| +0:04.5 | Atahan, relaxed, thumbs up. A used fire extinguisher stands by the desk. | Atahan: *"We're good."* |
| +0:05.7 | The party: confetti bursts from both corners, Melike hops, Atahan throws both arms up, the plant blooms (pop, party horn). | Melike: *"Yesss!"* Atahan: *"Woo-hoo!"* |
| +0:07.5 | The office fades out; our two happy heads stay, dancing to the beat. | Narrator: *"Every manufacturer that buys its parts lives with this. Acme was the first."* |
| +0:12 | The heads lean in and bump (boing, a star burst, more confetti); **ATEM** · *Your procurement team, made of agents.* · *Keep your line breathing.* | Narrator: *"Atem. Keep your line breathing."* |

**Length:** 15.8 s against a 10 s slot. Either section 8 gives up 6 s, or the narrator's first sentence goes and
the close is about 11 s.

---

## Production notes

- **Real product, no mockups.** Sections 1 to 8 are screen recordings of the app on Acme's real data. Only the
  opening and close are illustration, and they must look like illustration. The six-directions card and the
  pricing card are text overlays, not product screens.
- **Never show:** email addresses (blur them in mail views and the Inspector), raw data rows, order or contract
  numbers, Acme's prices from its files.
- **Acme's business figures in section 7 are illustrative (D-069)**, from the method in
  `business-model-research.md`. Say "about" and keep them apart from the measured figures in sections 2, 3, 4, 6.
- **Acme's people and the suppliers are simulated** and answer in minutes. The reply speed shows the system, not
  a forecast of real people.
- **Founder hints (D-063):** pick the featured case among those closed without a hint (`by_state.steered` apart).
- **Section 8 says only what exists:** role playbooks inherited by new hires (D-067), portable checks and data
  model, judges trained on labels. Carrying supplier knowledge across customers is not built (knowledge is per
  customer today), so the voice does not claim it; it belongs in a Q&A answer as roadmap.
- **Shorter cut:** drop the last paragraph of section 3 (chat) and the judges' sentence in section 4.

## What the app needs before recording

1. **A "from the beginning" button on the timeline.** Today the time-lapse needs: Week scale, pan "‹" to the
   first event, click the far left of the track, Play. `director.startReplay()` exists but no button calls it.
2. **The live company must run** for sections 3 and 4 (chat works only in live mode, drafts and decisions must be
   waiting). It is paused on the OpenAI billing error since 22:10.
3. **Name the data-room reader.** The pitch says "every file is read"; the world calls the reader "Auditor". If
   we name it (Ida in v2), the UI must say so.
4. **Overseer experiments with a verdict (D-067)** are committed but not yet run live; section 4's "rejected five
   times" refers to the five earlier experiments that were kept as is. Rerun once the provider works.

## Refresh before recording

| Bracket | Source | Value (Sat 12 Dec, 23:xx, company paused) |
|---|---|---|
| Cases opened | `GET /api/runtime/outcomes` → cases.total | 73 |
| Supplier asks answered / median reply | `GET /api/runtime/scorecard` → supplier_responsiveness | 84 % / 3.4 min |
| Standing instructions read | D-056 backfill | 98 from 86 replies |
| Pointless asks with patterns | `app/evals/experience_ab.py` | 4/11 → 2/9 (n small) |
| Warning lead time | scorecard → warning_lead_time | 17.6 days |
| Time to resolution | scorecard → time_to_resolution | 7.6 h |
| Model cost per case | scorecard → buyer_effort.usd_per_case | USD 0.69 |
| Claims out / recovered | outcomes → money.cases | 14 / 0 |
