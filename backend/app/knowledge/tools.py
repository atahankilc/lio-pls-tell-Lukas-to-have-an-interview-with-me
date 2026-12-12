"""Agents' tools on the knowledge layer (D-030): claims, the company model, indexed documents.

Agents read through these tools and write claims only through `note`, whose trust is set here from the
source, never by the agent.
"""
import re

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.core import events
from app.core.db import engine, session
from app.core.tools import ToolContext, ToolError, tool
from app.knowledge import company_model, store
from app.knowledge.models import Document, DocType

SUBJECT_KINDS = ("supplier", "person", "part", "contract", "order", "customer")
NOTE_KINDS = ("contract_term", "availability", "behaviour", "safety", "cost", "note")


def _customer(ctx: ToolContext) -> str:
    if not ctx.customer_id:
        raise ToolError("this works on a customer; you are not scoped to one")
    return ctx.customer_id


def trust_of(customer_id: str, source: str) -> tuple[str, str]:
    """(trust, source_kind) from the source string. Agents never choose trust."""
    s = source.strip()
    if s.startswith(("file:", "row:")):
        return "system", "document" if s.startswith("file:") else "data"
    m = re.match(r"email:(\d+)$", s)
    if m:
        from app.mail.models import MailMessage, MailThread
        with session() as db:
            msg = db.get(MailMessage, int(m.group(1)))
            th = db.get(MailThread, msg.thread_id) if msg else None
        if msg is None or th is None or th.customer_id != customer_id:
            raise ToolError(f"no email {m.group(1)} for this customer")
        if msg.direction != "in":
            return "agent_inference", "mail"
        return ("customer_staff" if th.kind == "customer" else "supplier" if th.kind == "supplier"
                else "agent_inference"), "mail"
    return "agent_inference", "trace"


class NoteArgs(BaseModel):
    subject_kind: str = Field(description="supplier | person | part | contract | order | customer")
    subject_key: str = Field(description="The identifier as the data writes it: supplier id or name, person's email, "
                                         "part number, contract number, order number, or the customer id")
    kind: str = Field(description="contract_term | availability | behaviour | safety | cost | note")
    statement: str = Field(description="One self-contained sentence a colleague can act on without context")
    source: str = Field(description="Where it comes from: file:<path>, row:<table:key>, email:<message id>, or "
                                    "case:<id> for your own conclusion. Trust follows from this.")
    supersedes: bool = Field(default=False, description="True when this replaces what is known about the same "
                                                        "subject and kind (for example a new return date)")


@tool("note", "Write down a fact about a supplier, person, part, contract or order so that you and colleagues know it "
      "next time. It is checked against what is already known: the same statement adds a source, a changed one "
      "supersedes. Who decides what is not written here: it comes from the customer's own documents.", NoteArgs)
async def note(ctx: ToolContext, args: NoteArgs) -> str:
    cid = _customer(ctx)
    if args.subject_kind not in SUBJECT_KINDS:
        raise ToolError(f"subject_kind must be one of {', '.join(SUBJECT_KINDS)}")
    if args.kind not in NOTE_KINDS:
        raise ToolError(f"kind must be one of {', '.join(NOTE_KINDS)}; authority comes only from the company model")
    trust, source_kind = trust_of(cid, args.source)
    if ctx.dry_run:
        return f"(dry run) would note with trust {trust}"
    try:
        op, claim_id = store.add_claim(cid, args.subject_kind, args.subject_key, args.kind, args.statement,
                                       source=args.source, trust=trust, source_kind=source_kind, by=ctx.agent_id,
                                       supersede=args.supersedes)
    except store.KnowledgeRefused as e:
        raise ToolError(str(e)) from e
    events.emit("knowledge.updated", customer_id=cid, what="claim", op=op, subject=f"{args.subject_kind}:{args.subject_key}",
                source=args.source)
    return f"{op} (claim #{claim_id}, trust {trust})"


def claim_line(c) -> str:
    return (f"#{c.id} [{c.subject_kind}:{c.subject_key}] {c.kind}: {c.statement} "
            f"(trust {c.trust}, source {c.source})")


class KnowledgeArgs(BaseModel):
    query: str = Field(default="", description="Words to look for in what is known")
    subject_key: str | None = Field(default=None, description="Only claims about this identifier")


@tool("knowledge", "What is known about this customer: active claims (with trust and source) and the summaries of "
      "indexed documents that match.", KnowledgeArgs)
async def knowledge(ctx: ToolContext, args: KnowledgeArgs) -> str:
    cid = _customer(ctx)
    claims = store.active_claims(cid, subject_key=args.subject_key)
    q = args.query.strip().lower()
    if q:
        words = q.split()
        claims = [c for c in claims if all(w in f"{c.subject_key} {c.statement}".lower() for w in words)]
    out = []
    if claims:
        out.append("Claims:\n" + "\n".join(claim_line(c) for c in claims[:40]))
    if q:
        docs = search(cid, args.query, limit=8)
        if docs:
            out.append("Documents:\n" + "\n".join(f"- {d['path']} [{d['doc_type']}]: {d['summary']}" for d in docs))
    return "\n\n".join(out) or "nothing known yet"


class WhoDecidesArgs(BaseModel):
    action_type: str = Field(description="order_approval | price_change | contract | supplier_release | "
                                         "quality_release | claim | expedite | quantity_change | new_supplier | exception")
    amount: float | None = Field(default=None, description="Value at stake, if the rule depends on it")
    currency: str = Field(default="", description="Currency of the amount")
    category: str = Field(default="", description="Purchasing category, if the rule depends on it")


@tool("who_decides", "Who at the customer decides this kind of action, from the customer's own approval rules and "
      "org chart: position, holder or vacancy and deputy, the clause it rests on, or the exception route when no rule "
      "covers it. Quote the result as the basis of a decision request.", WhoDecidesArgs)
async def who_decides(ctx: ToolContext, args: WhoDecidesArgs) -> str:
    cid = _customer(ctx)
    r = store.authority_for(cid, args.action_type, args.amount, args.currency, args.category)
    if r is None:
        return ("No approval rule is on record for this customer yet (the company model comes from its org chart and "
                "policy documents once they are indexed). Use company_people and the customer's documents.")
    who = (f"{r['holder']['name']} <{r['holder']['email'] or 'no email'}>" if r["holder"]
           else "VACANT" if r["vacant"] else "no holder on record")
    lines = [f"Position: {r['position'] or r['role_key']}: {who}"]
    if r["deputy"]:
        lines.append(f"Deputy: {r['deputy']['position']}: {r['deputy']['name'] or 'vacant'} "
                     f"<{r['deputy']['email'] or 'no email'}>")
    from app.runtime import delegation
    if r["holder"]:
        lines.append(delegation.describe(cid, r["holder"]["email"] or ""))
    if r["exception_route"]:
        lines.append("No rule covers this action; this is the exception route. An exception is a deviation from the "
                     "customer's rules or contracts: holding a contract, or asking a supplier for something that "
                     "commits nothing, is not one.")
    if r["deputy"] and r["deputy"]["email"]:
        lines.append(delegation.describe(cid, r["deputy"]["email"]))
    lines.append(f"Basis: {r['clause']} (source {r['source']})")
    return "\n".join(x for x in lines if x)


class PeopleArgs(BaseModel):
    query: str = Field(default="", description="A name, role or department; empty for everyone")


@tool("company_people", "The customer's people and positions as its own documents give them: holders, vacancies, "
      "deputies, reporting lines, with sources.", PeopleArgs)
async def company_people(ctx: ToolContext, args: PeopleArgs) -> str:
    return company_model.describe(_customer(ctx), args.query) or "no people on record yet"


def search(customer_id: str, query: str, doc_type: str | None = None, limit: int = 10) -> list[dict]:
    """Full-text search over current documents (Postgres), with a plain substring fallback."""
    query = query.strip()
    if not query:
        return []
    with session() as s:
        base = select(Document).where(Document.customer_id == customer_id, Document.current.is_(True),
                                      Document.status == "indexed")
        if doc_type:
            base = base.where(Document.doc_type == doc_type)
        if engine.dialect.name == "postgresql":
            vec = func.to_tsvector("simple", func.coalesce(Document.summary_en, "") + " " + func.coalesce(Document.text, ""))
            tsq = func.websearch_to_tsquery("simple", query)
            rows = list(s.scalars(base.where(vec.op("@@")(tsq)).order_by(func.ts_rank(vec, tsq).desc()).limit(limit)))
            if not rows:
                words = [w for w in re.split(r"\W+", query) if len(w) > 2]
                if words:
                    rows = list(s.scalars(base.where(vec.op("@@")(func.to_tsquery(
                        "simple", " | ".join(words)))).order_by(func.ts_rank(vec, func.to_tsquery(
                            "simple", " | ".join(words))).desc()).limit(limit)))
        else:
            like = f"%{query.lower()}%"
            rows = list(s.scalars(base.where(or_(func.lower(Document.text).like(like),
                                                 func.lower(Document.summary_en).like(like))).limit(limit)))
    out = []
    for d in rows:
        hay = d.text or ""
        i = hay.lower().find(query.lower().split()[0]) if query.split() else -1
        snippet = hay[max(0, i - 120): i + 200].replace("\n", " ") if i >= 0 else ""
        out.append({"id": d.id, "path": d.path, "doc_type": d.doc_type, "summary": d.summary_en, "snippet": snippet})
    return out


class SearchArgs(BaseModel):
    query: str = Field(description="Words, identifiers or a phrase, e.g. a part number, an order number, 'penalty'")
    doc_type: str | None = Field(default=None, description="Only documents of this type")


@tool("search_documents", "Search every indexed document of this customer (transcripts and summaries, scans included): "
      "path, type, summary and a snippet. Use it before reading documents one by one; records extracted from documents "
      "are also SQL tables named doc_<type>.", SearchArgs)
async def search_documents(ctx: ToolContext, args: SearchArgs) -> str:
    hits = search(_customer(ctx), args.query, args.doc_type)
    if not hits:
        return "no indexed document matches"
    return "\n".join(f"- {h['path']} [{h['doc_type']}]: {h['summary']}" + (f"\n  …{h['snippet']}…" if h["snippet"] else "")
                     for h in hits)


class ProposeDocTypeArgs(BaseModel):
    key: str = Field(description="snake_case name")
    description: str = Field(description="What documents of this type are")
    record: str = Field(description="What one record is, e.g. 'one per line'")
    fields: list[str] = Field(description="Field names in snake_case")


@tool("propose_doc_type", "Add a document type when documents keep landing in 'other'. It is used from the next "
      "ingestion on.", ProposeDocTypeArgs)
async def propose_doc_type(ctx: ToolContext, args: ProposeDocTypeArgs) -> str:
    cid = _customer(ctx)
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,40}", args.key):
        raise ToolError("key must be snake_case, 3 to 41 characters")
    fields = [f for f in args.fields if re.fullmatch(r"[a-z][a-z0-9_]{0,40}", f)]
    with session() as s:
        if s.get(DocType, args.key):
            raise ToolError(f"type {args.key} exists")
        s.add(DocType(key=args.key, customer_id=cid, description=args.description, record=args.record,
                      fields=fields, status="proposed", created_by=ctx.agent_id or "agent"))
    return f"document type {args.key} added; it applies from the next ingestion"


def coverage(customer_id: str) -> dict:
    from app.knowledge.ingest import pending
    from app.knowledge.models import AuthorityRule, Claim, DocRecord, Person, Position
    with session() as s:
        docs = s.execute(select(Document.doc_type, Document.status, func.count(), func.sum(Document.cost_usd))
                         .where(Document.customer_id == customer_id, Document.current.is_(True))
                         .group_by(Document.doc_type, Document.status)).all()
        recs = s.execute(select(DocRecord.doc_type, DocRecord.quote_verified, func.count())
                         .where(DocRecord.customer_id == customer_id)
                         .group_by(DocRecord.doc_type, DocRecord.quote_verified)).all()
        live = lambda m: s.scalar(select(func.count()).select_from(m).where(  # noqa: E731
            m.customer_id == customer_id, m.valid_to.is_(None), m.superseded_by.is_(None)))
        vacancies = s.scalar(select(func.count()).select_from(Position).where(
            Position.customer_id == customer_id, Position.valid_to.is_(None), Position.superseded_by.is_(None),
            Position.holder_person_id.is_(None)))
        claims = s.execute(select(Claim.kind, Claim.trust, func.count()).where(
            Claim.customer_id == customer_id, Claim.status == "active").group_by(Claim.kind, Claim.trust)).all()
        counts = {"persons": live(Person), "positions": live(Position), "vacancies": vacancies,
                  "authority_rules": live(AuthorityRule)}
    by_type: dict = {}
    for t, st, n, cost in docs:
        e = by_type.setdefault(t or "(failed)", {"documents": 0, "failed": 0, "records": 0, "unverified": 0, "cost": 0.0})
        e["failed" if st == "failed" else "documents"] += n
        e["cost"] = round(e["cost"] + float(cost or 0), 4)
    for t, ok, n in recs:
        e = by_type.setdefault(t, {"documents": 0, "failed": 0, "records": 0, "unverified": 0, "cost": 0.0})
        e["records" if ok else "unverified"] += n
    return {
        "indexed": sum(e["documents"] for e in by_type.values()),
        "failed": sum(e["failed"] for e in by_type.values()),
        "pending": len(pending(customer_id)),
        "cost_usd": round(sum(e["cost"] for e in by_type.values()), 4),
        "by_type": by_type,
        "company_model": counts,
        "claims": [{"kind": k, "trust": t, "count": n} for k, t, n in claims],
    }

