# Pitch video and live demo (draft)

_Draft by the main session, Sat 12 Dec, 00:15. For the user to cut and rewrite. The
brief asks for "a launch film, not a screen recording" that covers the problem (and what
we learned by asking), the product on real data, and the startup (name, who pays, who
else buys). Target length 2:30–3:00._

## The one sentence

**Atem is a procurement team you hire, made of AI agents: they read your records, find
where money and supply leak, talk to your people and suppliers, and their CEO manages
them on measured results.**

## Structure

### 1. Cold open (0:00–0:20): the pain, in the customer's words

- Black screen, a phone buzz. Text of the real reply from Acme's Head of Procurement,
  typed out: "i'd have to check the actual status, i don't carry contract dates in my head."
- Voice: "Four days before a contract with millions in open orders runs out, nobody at
  Acme knew whether it was renewed. They had the contract. They had the orders. Nobody
  had read them together."

### 2. Meet the company (0:20–0:50): the world grows

- Replay from the event log: an empty plot, the CEO alone in the sky. The founder's
  one-paragraph brief arrives. The CEO hires an analyst, then a liaison; desks appear;
  the customer's factory appears; supplier buildings appear as they are discovered, with
  their countries.
- Voice: "Atem started this evening with one employee: Ada, the CEO. Everything you see
  was built by the agents themselves, from one brief and Acme's real data."

### 3. One case, end to end (0:50–1:40): follow the case

- Pick the case with the clearest arc (candidate: the Karton receipt, or the price
  overpayment at the Chinese supplier). Use "Follow this case".
- Beats: Mira reads the contract at the supplier's building (sources visible) → opens the
  case with the money → Ada hands it to Lea → Lea drafts a mail → Ada reviews it (one
  rejected with a note, one approved) → the letter flies → the reply speaks from the
  building, minutes later → the case updates.
- On screen, small: the Langfuse trace for one step, showing the tool calls.
- Voice: "Every step is real: real documents, real email to Acme's people, real answers
  minutes later. A junior agent's mail is reviewed by its manager, like in any company."

### 4. The company manages itself (1:40–2:20): Langfuse as the management layer

- Agent inspector: cost per turn, scores, draft approval rate, change history with
  predicted vs observed.
- The measured improvement (from session C): "We measured our analyst against a hidden
  answer set: 9 of 20 issues found, no false findings. The CEO found the bottleneck in the
  traces (turns ending at the step limit), changed it, predicted the effect, and the next
  runs found X of 20 at Y dollars per finding." (Fill in only with measured numbers.)
- A new data drop arrives (truck at the data room): agents wake and open new cases, with
  no code change.
- Voice: "Ada doesn't guess. She reads the traces and scores in Langfuse, runs
  experiments, and changes models, budgets and autonomy only when the numbers say so."

### 5. The startup (2:20–2:50)

- Customer view page: money at stake, decisions waiting, findings with evidence.
- Voice: "Atem charges a monthly fee per plant plus a share of what it recovers. Our cost:
  about a dollar of model time per case. Every manufacturer that buys parts under
  framework contracts is a customer. Onboarding is pointing us at the data." (Show the
  second-customer onboarding if session B's flow is ready.)
- End card: Atem · atem-lab.com · "Your procurement team. Made of agents."

## Live demo backup (if the jury asks to see it run)

1. Open the world, the Now panel: what the company is doing and waiting for.
2. Follow a case; click through to its Langfuse trace.
3. Open an agent: performance, mail autonomy, change history.
4. Customer view.
5. If time: onboard the demo second customer and watch the CEO staff it.

## What to film or capture (Saturday afternoon)

- Screen captures at 1440p of: replay of the growth, one case story, the reply arriving,
  the inspector, Langfuse trace and experiment comparison, the customer page.
- Voice-over recorded separately; music bed.
- Do not show: email addresses, raw data rows; blur the email field in mail views.

## Open for the user

- Which case to feature; who records the voice; film style (pure screen with motion
  graphics, or a short skit of a buyer opening the customer page).
