"""Knowledge layer (D-020, D-021, D-029; foundations §4): records from ingestion, the company model as
master data, claims about entities, and the briefing each turn sees. See docs/architecture.md.
"""
from app.knowledge import models, store, tools  # noqa: F401
from app.knowledge.api import router  # noqa: F401


def startup() -> None:
    from app.knowledge import ingest
    models.create_search_index()
    ingest.seed_doc_types()
    ingest.start_background()
