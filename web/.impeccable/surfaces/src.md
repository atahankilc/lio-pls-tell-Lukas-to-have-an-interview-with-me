---
version: 2
slug: "src"
primary_target: "src"
related_targets: []
---

# Surface brief: the world (web/)

Mode: Experience. Audience: jury and pitch-video viewers, founders operating the company.
Job: watch a company of agents work, understand cause and effect without narration, inspect and talk to any agent.
Constraints: plain three.js, view is a pure function of the event stream, nothing invented. Money is never summed across currencies.

## Direction contract

THESIS: The company is a clean architectural model on a pale table: white rooms, one colour per building, small round characters at work. Refuses the dark dashboard with a 3D widget in a card, and refuses craft props (no cardboard, tape or cutting mat).

OWN-WORLD: Warm off-white sky and floor (#f4f3ef), no ground plane or horizon. Buildings are open-topped rectangular rooms with white walls and one strip of the building's colour along the top: our company in violet, the customer in coral, each supplier in its own colour. White round characters with two vertical eyes and one role accessory. Every world label is a white rounded card (10px radius, soft shadow) with a colour square for its building, condensed caps for names, plain text below. One signal orange (#f0532d) for anything waiting on a person; green for good, gold for money.

STORY: The viewer sees who works where, who talks to whom, what the overseer decides, what the checks let through, and what is at stake.

FIRST VIEWPORT: Full-bleed world shifted right of the HUD. Our company on the left as one building (the overseer's white office with a violet rug, the data room, the team's desks, the post office at its front, the jury room raised above on a column); the customer's building in the middle; suppliers in a two-column grid on the right, joined by grey roads. Floor words under each group ("OUR COMPANY", "CUSTOMER", "SUPPLIERS"). Waybill card top right.

HUD: A narrow dock on the left edge (For you, Now, Cases, Mail, Jury; Recenter and the company's Working/Stopped switch at its foot). Panels open beside the dock at full height (440px; the case story wider), and the camera's view offset follows so the world stays centred in what is left. Panels are white with hairline borders, no side-tab stripes, no eyebrow kickers; text never below 12px outside the world. Along the bottom of the visible world: the news bar (what the agents did, newest first) over a tabbed strip, the timeline (Day or Week on the calendar, moments as icons, 1x to 60x, Live at its end) or the waiting chart (one row per waiting case, from when it started waiting to now and on to the owner's next look).

FIXTURES: Background work is shown by objects, not by more labels: the post office (checker's stamp, tray of drafts held for a person, decision box emptied by batches), a rulebook chip on each decider's desk, the vault with one coin stack per currency in three compartments (at risk, claimed, recovered; an empty compartment stays visible), a ship per watched order on its supplier's road, an alarm lamp on the jury bench.

FINISH: unreviewed and undocumented is unfinished; a build ends with the finish review and an updated DESIGN.md.
