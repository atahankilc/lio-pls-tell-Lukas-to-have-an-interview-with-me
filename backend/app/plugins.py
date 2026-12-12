"""Modules the app loads at startup. Each is optional: if the package does not exist
yet, it is skipped. A module may expose:

- `router`: a FastAPI APIRouter, mounted as is (use the prefix /api/<module>).
- `startup()`: sync or async, called once after tables exist (start pollers here).
- tools: registered on import via `@tool` (import them in the package __init__).
- models: imported in the package __init__ so their tables get created.

To add a module, add its dotted name here. This is the only shared file a
workstream needs to touch, and only to add one line.
"""
MODULES = [
    "app.runtime",      # agent loop, LLM layer, memory, messaging, scheduler
    "app.knowledge",    # knowledge layer: documents, company model, claims (D-020, D-021)
    "app.workspace",    # customer data: files, tables, documents
    "app.detect",       # common data model, detectors, short-lived workers (D-032)
    "app.mail",         # email in and out
    "app.management",   # CEO loop: reviews, hiring, retuning, evals
    "app.evals",        # hard checks, gold sets, calibrated judges, outcome funnel (D-033)
    "app.overseer",     # load, case owners per supplier, the forced loop (D-037)
    "app.dev.mock_world",  # dev only, active when MOCK_WORLD=1
]
