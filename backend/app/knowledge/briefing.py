"""What each turn sees (D-030, foundations §4.4): a capped customer card and the task context.

Replaces the recency briefing of notes. Returns the text and the ids it injected, so a turn can record
what it was shown and later evals can measure whether it was used.
"""
from sqlalchemy import func, or_, select

from app.core.db import session
from app.core.models import Case, now
from app.knowledge import company_model, store
from app.knowledge.models import AuthorityRule, DocRecord, Document, Position
from app.knowledge.tools import claim_line

CARD_CAP = 5000
TASK_CAP = 5000
CARD_MIN_CRITICALITY = 4


def _fit(lines: list[str], cap: int) -> tuple[list[str], int]:
    out, size = [], 0
    for ln in lines:
        if size + len(ln) + 1 > cap:
            return out, len(lines) - len(out)
        out.append(ln)
        size += len(ln) + 1
    return out, 0


def _rules(customer_id: str) -> list[str]:
    at = now()
    with session() as s:
        rules = list(s.scalars(select(AuthorityRule).where(
            AuthorityRule.customer_id == customer_id, AuthorityRule.superseded_by.is_(None),
            or_(AuthorityRule.valid_to.is_(None), AuthorityRule.valid_to > at)).order_by(
            AuthorityRule.action_type, AuthorityRule.min_amount.nulls_first())))
        titles = {p.id: p.title for p in s.scalars(select(Position).where(Position.customer_id == customer_id))}
    out = []
    for r in rules:
        band = ""
        if r.min_amount is not None or r.max_amount is not None:
            band = f" {r.min_amount or 0:g}–{r.max_amount:g}" if r.max_amount is not None else f" from {r.min_amount:g}"
            band += f" {r.currency}" if r.currency else ""
        who = titles.get(r.position_id, r.role_key)
        joint = f" jointly with {titles[r.joint_with_position_id]}" if r.joint_with_position_id in titles else ""
        tag = "EXCEPTION ROUTE: " if r.is_exception_route else ""
        out.append(f"- {tag}{r.action_type}{band}{f' ({r.category})' if r.category else ''}: {who}{joint}"
                   f" [{r.source}]")
    return out


def customer_card(customer_id: str) -> tuple[str, list[int]]:
    people = company_model.describe(customer_id)
    rules = _rules(customer_id)
    claims = [c for c in store.active_claims(customer_id) if c.criticality >= CARD_MIN_CRITICALITY]
    with session() as s:
        indexed = s.scalar(select(func.count()).select_from(Document).where(
            Document.customer_id == customer_id, Document.current.is_(True), Document.status == "indexed")) or 0
        records = s.scalar(select(func.count()).select_from(DocRecord).where(
            DocRecord.customer_id == customer_id, DocRecord.quote_verified.is_(True))) or 0
    from app.knowledge.ingest import pending
    left = len(pending(customer_id))
    head = (f"## What we know about this customer\nCoverage: {indexed} documents indexed, {records} records extracted "
            f"(SQL tables doc_<type>), {left} files not indexed yet"
            + (" (they are being read in the background; search_documents does not find them yet, but list_files "
               "and read_document work on any file now)." if left else "."))
    lines = []
    if people or rules:
        lines.append("Who decides (from the customer's own documents; who_decides gives the clause):")
        lines += rules
        lines += people.splitlines()
    else:
        lines.append("No org chart or approval rules indexed yet: who decides is not known from records.")
    claim_lines = [claim_line(c) for c in claims]
    if claim_lines:
        lines.append("Critical facts:")
    kept, dropped = _fit(lines + claim_lines, CARD_CAP - len(head))
    used_claims = [c.id for c, ln in zip(claims, claim_lines, strict=True) if ln in kept]
    body = "\n".join(kept) + (f"\n({dropped} more lines left out; use knowledge or company_people)" if dropped else "")
    return f"{head}\n{body}", used_claims


def _case_keys(case_ids: list[int]) -> tuple[set[str], set[str]]:
    """Entity keys on the cases (subject values, thread party keys) and the documents cited as evidence."""
    from app.mail.models import MailThread
    keys, paths = set(), set()
    with session() as s:
        for c in s.scalars(select(Case).where(Case.id.in_(case_ids))):
            for v in (c.subject or {}).values():
                for x in v if isinstance(v, list) else [v]:
                    if isinstance(x, (str, int)) and str(x).strip():
                        keys.add(str(x).strip().lower())
            for e in c.evidence or []:
                src = str((e or {}).get("source") or "")
                if src and ":" not in src.split("/")[0]:
                    paths.add(src.split("#")[0].split(" ")[0])
        for th in s.scalars(select(MailThread).where(MailThread.case_id.in_(case_ids))):
            if th.party_key:
                keys.add(th.party_key.strip().lower())
            if th.counterpart_address:  # what we learned about the person we write to (D-064)
                keys.add(th.counterpart_address.strip().lower())
    return keys, paths


def task_context(customer_id: str, case_ids: list[int]) -> tuple[str, list[int], list[int]]:
    if not case_ids:
        return "", [], []
    keys, paths = _case_keys(case_ids)
    from app.runtime import learning
    claims = [c for c in store.active_claims(customer_id) if c.subject_key in keys] if keys else []
    if not learning.SHOWN.get():
        claims = [c for c in claims if not learning.is_experience(c)]
    # What helps most when writing comes first, so the cap cuts the least useful: how this counterpart works
    # (learned patterns, D-064), what people told us, then by criticality, newest first.
    claims.sort(key=lambda c: (not learning.is_experience(c), c.kind != "guidance", -(c.criticality or 0),
                               -(c.id or 0)))
    with session() as s:
        docs = list(s.scalars(select(Document).where(Document.customer_id == customer_id, Document.current.is_(True),
                                                     Document.status == "indexed", Document.path.in_(paths)))) \
            if paths else []
    lines = [claim_line(c) for c in claims] + [f"- {d.path} [{d.doc_type}]: {d.summary_en}" for d in docs]
    if not lines:
        return "", [], []
    kept, dropped = _fit(lines, TASK_CAP)
    text = "## Known about the entities on these cases\n" + "\n".join(kept)
    if dropped:
        text += f"\n({dropped} more left out; use knowledge)"
    n = len(kept)
    return text, [c.id for c in claims][:n], [d.id for d in docs][: max(0, n - len(claims))]


def for_turn(customer_id: str | None, case_ids: list[int]) -> tuple[str, dict]:
    if not customer_id:
        return "", {}
    card, card_claims = customer_card(customer_id)
    task, task_claims, task_docs = task_context(customer_id, case_ids)
    refs = {"claims": sorted(set(card_claims + task_claims)), "documents": task_docs}
    return "\n\n".join(x for x in (card, task) if x), refs
