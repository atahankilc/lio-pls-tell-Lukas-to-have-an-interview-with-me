---
name: The company (web/)
description: A live architectural model of a company of AI agents doing procurement work.
colors:
  sky: "#f4f3ef"
  paper: "#ffffff"
  paper-2: "#f4f3ef"
  paper-3: "#e7e5df"
  wall: "#fbfaf7"
  road: "#dedad0"
  ink: "#1c1b18"
  ink-deep: "#000000"
  ink-2: "#514d44"
  ink-3: "#6f6a5f"
  line: "rgba(28, 27, 24, 0.09)"
  line-2: "rgba(28, 27, 24, 0.16)"
  signal: "#f0532d"
  signal-ink: "#b93512"
  signal-wash: "#fff0ea"
  good: "#14734c"
  good-wash: "#e5f3ec"
  gold: "#f5c542"
  gold-ink: "#7a5a06"
  gold-wash: "#fdf3d3"
  pen: "#2148b8"
  pen-wash: "#e6ecfa"
  ours-violet: "#7b61ff"
  violet-wash: "#eeeaff"
  violet-ink: "#5b43d6"
  customer-coral: "#ef6f5c"
  overseer-stone: "#1f1f23"
  brass: "#c9a227"
typography:
  caption:
    fontFamily: "Sofia Sans Condensed Variable, Arial Narrow, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.03em"
  ui:
    fontFamily: "Sofia Sans Condensed Variable, Arial Narrow, sans-serif"
    fontSize: "12px"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "0.06em"
  label:
    fontFamily: "Sofia Sans Condensed Variable, Arial Narrow, sans-serif"
    fontSize: "12.5px"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "0.06em"
  title:
    fontFamily: "Sofia Sans Condensed Variable, Arial Narrow, sans-serif"
    fontSize: "20px"
    fontWeight: 800
    lineHeight: 1.1
    letterSpacing: "0.02em"
  body:
    fontFamily: "Sofia Sans Variable, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 500
    lineHeight: 1.4
  lead:
    fontFamily: "Sofia Sans Variable, system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 600
    lineHeight: 1.35
  figure:
    fontFamily: "Sofia Sans Condensed Variable, Arial Narrow, sans-serif"
    fontSize: "20px"
    fontWeight: 800
    lineHeight: 1
    fontFeature: "\"tnum\""
rounded:
  chip: "4px"
  control: "8px"
  card: "10px"
  surface: "12px"
  pill: "999px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "0 13px"
  button-solid:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.control}"
    height: "32px"
  dock-item:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.surface}"
    width: "68px"
    padding: "11px 4px 9px"
  dock-item-on:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
  dock-item-for:
    backgroundColor: "{colors.signal-wash}"
    textColor: "{colors.signal-ink}"
  world-label:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.card}"
  stamp:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    padding: "3px 8px 2px"
  panel:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    width: "440px"
  narrator:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.surface}"
---

# Design System: The company (web/)

## Overview

**Creative North Star: "The Architect's Model"**

The company is a clean white architectural model on a pale table, lit softly from above, and alive: small round characters walk between open-topped rooms, carry envelopes, stamp mail and sit at desks. Every building is white with one strip of its own colour along the top edge, so the eye reads who is who before reading any word. The overseer's office is the one dark room: black stone, brass and a red rug, because that is where decisions are made.

The HUD is restraint. A narrow white dock on the left edge, panels that open beside it at full height, a single waybill card top right. The world keeps the stage; the HUD never floats over its middle. Labels in the world are white cards in the same family as the HUD, so the two read as one material.

The system rejects the dark dashboard with a 3D widget in a card, and the craft-prop look it replaced (cardboard, masking tape, cutting mat). Nothing is shown that the event stream did not say.

**Key Characteristics:**
- Warm off-white everywhere; colour only marks identity (a building) or state (waiting, good, money).
- One signal orange for anything waiting on a person.
- Condensed caps for names and verbs, plain sans for sentences.
- Background work is shown by objects (post office, vault, rulebooks, ships, lamp), not by more labels.
- Money is shown per currency, never summed or converted.

## Colors

A near-neutral warm paper palette with identity colours confined to buildings and one loud orange for human attention.

- **Sky / Paper 2** (`#f4f3ef`): the world's air and floor and the quiet panel background. There is no ground plane or horizon; the model floats in it.
- **Paper** (`#ffffff`): every card, label, panel and the dock.
- **Wall** (`#fbfaf7`): room walls in 3D, a touch warmer than the cards so labels lift off them.
- **Ink** (`#1c1b18`) with **Ink 2** and **Ink 3** for secondary and tertiary text.
- **Line / Line 2**: hairlines at 9% and 16% ink. All borders are hairlines.
- **Signal** (`#f0532d`): waiting on a person, risk, a stopped mail, an alarm. **Signal wash** (`#fff0ea`) is its quiet background.
- Each state colour has a wash for quiet backgrounds: **Good wash** (`#e5f3ec`), **Gold wash** (`#fdf3d3`), **Violet wash** (`#eeeaff`), **Pen wash** (`#e6ecfa`), **Signal wash** (`#fff0ea`) with **Violet ink** (`#5b43d6`) for text on it. **Ink deep** (`#000`) is only the hover of an ink-filled control.
- **Good** (`#14734c`), **Gold** (`#f5c542`) for money and counts, **Pen** (`#2148b8`) for links into evidence.
- **Ours violet** (`#7b61ff`): our company's building strip, post box and team identity.
- **Customer coral** (`#ef6f5c`) and a fixed list of supplier colours: assigned by order of appearance, never by a particular name.
- **Overseer stone** (`#1f1f23`) and **Brass** (`#c9a227`): only in the overseer's office and the vault.

**The One Loud Colour Rule.** Signal orange is the only saturated colour in the HUD. If something is orange, a person is needed or something went wrong.

**The Identity Strip Rule.** A building's colour appears once on the building (its top strip) and once on its label (the small square). It is not used as a fill for HUD surfaces.

## Typography

The ramp is 11 (caption, inside the 3D world only), 12 (UI), 12.5 (label), 13 (body), 15 (lead) and 20 (title and figures); nothing sits between steps. Two faces of one family: Sofia Sans Condensed for names, verbs, counts and buttons (uppercase, tracked 0.04 to 0.08em, weight 700 to 800); Sofia Sans for sentences.

**The 12px Floor Rule.** Outside the 3D world's labels no text is smaller than 12px. World labels may go to 10.5px for a secondary line only.

**The Figures Rule.** Amounts and counts use tabular figures in the condensed face, each followed by its currency code; different currencies sit side by side, separated by a middle dot.

## Layout

- The world fills the window. A left dock (84px) is always there; one panel at a time opens beside it at full height (440px, the case story wider: the window minus the dock minus a world strip of 26% of the width, at least 300px).
- The camera's view offset follows the open panel so the world centres in the space left over (`--inset`).
- Waybill top right. Along the bottom of the visible world: the timeline (the history on the calendar, a Day or Week window, moments as icons, play at 1x to 60x, Live at its end) and above it the news bar (what the agents did, newest first). Legend bottom right above them.
- In the world, our company sits left, the customer in the middle and suppliers in a two-column grid on the right, joined by grey roads; floor words name each group.

## Elevation & Depth

Flat surfaces with soft ambient shadows; no gradients, no glass.

- `--label-shadow`: `0 1px 0 rgba(28,27,24,.08), 0 6px 18px -6px rgba(28,27,24,.28)` for world labels and the waybill.
- `--panel-shadow`: `1px 0 0 var(--line), 18px 0 40px -24px rgba(28,27,24,.4)` for the dock and panels, casting to the right onto the world.
- World labels stay under the HUD (`.world` has z-index 0).

## Shapes

Rounded but not bubbly, on a five-step scale (4, 8, 10, 12, pill): 4px stamps, chips and tiny marks, 8px controls, 10px world labels, 12px dock items, waybill and narrator. Pills only for status (`.st`) and the case story's stamp. Characters are spheres; buildings are crisp boxes with small radii on furniture only.

## Components

- **Dock**: white column on the left edge. Items are icon over condensed caps label; on state is ink fill with white text; "For you" uses the signal wash, and signal fill when on. Foot holds Recenter, Replay, Pause/Resume with a confirm popover, and link status.
- **Panel**: white, full height, hairline-separated sections, slides in 24px from the left.
- **World label**: white card, colour square plus condensed caps name, plain lines below; a bubble above for speech; stamps above that for verbs ("Passed", "Case closed").
- **Stamp**: white chip, condensed caps, slight tilt, fades after a few seconds.
- **Waybill**: four figures (agents, open cases, at stake per currency, spent).
- **News bar**: an ink strip on top of the timeline, the only dark HUD surface; one line per thing the agents did, newest at the left, time in the state's colour.
- **Timeline**: white strip at the bottom; round ink play button, speed and Day/Week segmented controls, moments as small tinted icon tiles over an activity strip, an ink playhead (green while live) and a Live button.
- **Fixtures**: post office (white counter with an orange band, wooden stamp, held tray, violet post box), vault (steel, three compartments with coloured floors), rulebook chip at a decider's desk, ship on a supplier road, alarm lamp on the jury bench.

## Do's and Don'ts

- Do show a new kind of background work as an object in the world before adding another label.
- Do keep an empty state visible (an empty vault compartment, "No draft waits for you").
- Do keep every label in the white card family.
- Don't add side-tab stripes, eyebrow kickers above titles, gradient fills or glass.
- Don't sum or convert money across currencies, or rank currencies by stack height.
- Don't give a HUD surface a building's colour.
- Don't show an email address anywhere; people are shown by name.
- Don't invent anything the event stream or API did not say.
