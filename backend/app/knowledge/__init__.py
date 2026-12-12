"""Knowledge layer (D-020, D-021; foundations §4): records from ingestion, the company model as
master data, claims about entities. Step 1 holds the schema and the write rules; ingestion and the
agents' tools come in step 2. See docs/architecture.md (Knowledge layer: schema).
"""
from app.knowledge import models, store  # noqa: F401


def startup() -> None:
    models.create_search_index()
