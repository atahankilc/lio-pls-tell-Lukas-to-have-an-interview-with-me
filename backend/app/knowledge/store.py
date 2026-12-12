"""The only write path into the knowledge layer, with its rules (docs/architecture.md, Knowledge layer).

- A write without a source is refused.
- Supplier content never becomes authority: a supplier-trust write may not add an `authority` claim
  and may not change persons, positions or authority rules.
- Nothing is deleted or edited in place. A claim on the same subject and kind is a no-op (same
  statement), a confirmation (adds its source) or a supersession (the old row is marked).
"""
from datetime import datetime

from sqlalchemy import or_, select

from app.core.db import session
from app.core.models import now
from app.knowledge.models import AuthorityRule, Claim, Person, Position

TRUST = ("system", "customer_staff", "supplier", "agent_inference")
CRITICALITY = {"authority": 5, "safety": 5, "contract_term": 4, "cost": 3, "availability": 3, "behaviour": 2, "note": 1,
               "guidance": 4}  # guidance: a rule a person at the customer set by correcting our work (D-054)
MASTER_TRUST = ("system", "customer_staff")


class KnowledgeRefused(ValueError):
    pass


def _need_source(source: str) -> None:
    if not (source or "").strip():
        raise KnowledgeRefused("a knowledge write needs a source (document path, email id, table row, or human)")


def _master(trust: str) -> None:
    if trust not in MASTER_TRUST:
        raise KnowledgeRefused(f"master data (persons, positions, authority) comes only from the customer's own "
                               f"records or staff, not from {trust!r}")


def _supersede(model, old_id: int, new_id: int) -> None:
    with session() as s:
        row = s.get(model, old_id)
        row.superseded_by = new_id
        if row.valid_to is None:
            row.valid_to = now()


def add_person(customer_id: str, name: str, *, source: str, trust: str = "system", email: str = "", phone: str = "",
               party_kind: str = "customer", party_key: str = "", org_unit: str = "", by: str = "",
               valid_from: datetime | None = None, supersedes: int | None = None) -> int:
    _need_source(source)
    if party_kind == "customer":
        _master(trust)
    with session() as s:
        p = Person(customer_id=customer_id, name=name.strip(), email=email.strip().lower(), phone=phone,
                   party_kind=party_kind, party_key=party_key, org_unit=org_unit, source=source, recorded_by=by,
                   valid_from=valid_from)
        s.add(p)
        s.flush()
        pid = p.id
    if supersedes:
        _supersede(Person, supersedes, pid)
    return pid


def add_position(customer_id: str, title: str, *, source: str, trust: str = "system", role_key: str = "",
                 holder_person_id: int | None = None, deputy_position_id: int | None = None,
                 reports_to_position_id: int | None = None, by: str = "", valid_from: datetime | None = None,
                 supersedes: int | None = None) -> int:
    _need_source(source)
    _master(trust)
    with session() as s:
        p = Position(customer_id=customer_id, title=title.strip(), role_key=role_key, holder_person_id=holder_person_id,
                     deputy_position_id=deputy_position_id, reports_to_position_id=reports_to_position_id,
                     source=source, recorded_by=by, valid_from=valid_from)
        s.add(p)
        s.flush()
        pid = p.id
    if supersedes:
        _supersede(Position, supersedes, pid)
    return pid


def add_authority_rule(customer_id: str, action_type: str, *, source: str, clause: str, trust: str = "system",
                       position_id: int | None = None, role_key: str = "", category: str = "",
                       min_amount: float | None = None, max_amount: float | None = None, currency: str = "",
                       joint_with_position_id: int | None = None, is_exception_route: bool = False, by: str = "",
                       supersedes: int | None = None) -> int:
    _need_source(source)
    _master(trust)
    if position_id is None and not role_key:
        raise KnowledgeRefused("an authority rule names a position or a role key")
    with session() as s:
        r = AuthorityRule(customer_id=customer_id, action_type=action_type, category=category, min_amount=min_amount,
                          max_amount=max_amount, currency=currency, position_id=position_id, role_key=role_key,
                          joint_with_position_id=joint_with_position_id, is_exception_route=is_exception_route,
                          clause=clause, source=source, recorded_by=by)
        s.add(r)
        s.flush()
        rid = r.id
    if supersedes:
        _supersede(AuthorityRule, supersedes, rid)
    return rid


def _norm(t: str) -> str:
    return " ".join((t or "").lower().split())


def add_claim(customer_id: str, subject_kind: str, subject_key: str, kind: str, statement: str, *, source: str,
              trust: str, source_kind: str = "", confidence: float | None = None, by: str = "",
              valid_from: datetime | None = None, valid_to: datetime | None = None,
              supersede: bool = False) -> tuple[str, int]:
    """Returns (operation, claim id); operation is "noop", "confirmed", "added" or "superseded"."""
    _need_source(source)
    if trust not in TRUST:
        raise KnowledgeRefused(f"trust must be one of {TRUST}")
    if kind not in CRITICALITY:
        raise KnowledgeRefused(f"kind must be one of {sorted(CRITICALITY)}")
    if kind == "authority" and trust not in MASTER_TRUST:
        raise KnowledgeRefused("who decides what comes only from the customer's own records or staff")
    if confidence is None:
        confidence = 0.5 if trust == "agent_inference" else 1.0
    key = subject_key.strip().lower()
    with session() as s:
        current = list(s.scalars(select(Claim).where(Claim.customer_id == customer_id, Claim.subject_kind == subject_kind,
                                                     Claim.subject_key == key, Claim.kind == kind,
                                                     Claim.status == "active")))
        same = next((c for c in current if _norm(c.statement) == _norm(statement)), None)
        if same is not None:
            if source in (same.source or "").split(" | "):
                return "noop", same.id
            same.source = f"{same.source} | {source}"[:500]
            return "confirmed", same.id
        c = Claim(customer_id=customer_id, subject_kind=subject_kind, subject_key=key, kind=kind,
                  statement=statement.strip(), criticality=CRITICALITY[kind], trust=trust, confidence=confidence,
                  source_kind=source_kind, source=source[:500], recorded_by=by, valid_from=valid_from,
                  valid_to=valid_to)
        s.add(c)
        s.flush()
        cid = c.id
        if supersede:
            for old in current:
                old.status, old.superseded_by = "superseded", cid
                old.valid_to = old.valid_to or now()
            return ("superseded" if current else "added"), cid
    return "added", cid


def active_claims(customer_id: str, subject_kind: str | None = None, subject_key: str | None = None) -> list[Claim]:
    at = now()
    with session() as s:
        q = select(Claim).where(Claim.customer_id == customer_id, Claim.status == "active",
                                or_(Claim.valid_to.is_(None), Claim.valid_to > at))
        if subject_kind:
            q = q.where(Claim.subject_kind == subject_kind)
        if subject_key:
            q = q.where(Claim.subject_key == subject_key.strip().lower())
        return list(s.scalars(q.order_by(Claim.criticality.desc(), Claim.confidence.desc(), Claim.recorded_at.desc())))


def authority_for(customer_id: str, action_type: str, amount: float | None = None, currency: str = "",
                  category: str = "") -> dict | None:
    """Who decides: position, holder (or vacancy and deputy), source clause; else the exception route."""
    at = now()

    def live(q, model):
        return q.where(model.superseded_by.is_(None), or_(model.valid_to.is_(None), model.valid_to > at))

    with session() as s:
        rules = list(s.scalars(live(select(AuthorityRule).where(AuthorityRule.customer_id == customer_id), AuthorityRule)))

        def fits(r: AuthorityRule) -> bool:
            if r.action_type != action_type:
                return False
            if r.category and r.category.strip().lower() != category.strip().lower():
                return False  # a category rule applies only when the question names that category
            if amount is not None and r.currency and currency and r.currency != currency:
                return False
            if amount is not None and r.min_amount is not None and amount < r.min_amount:
                return False
            return not (amount is not None and r.max_amount is not None and amount > r.max_amount)

        match = [r for r in rules if not r.is_exception_route and fits(r)]
        # the most specific rule: its category, then the tightest value band (lowest ceiling)
        match.sort(key=lambda r: (not r.category, r.max_amount if r.max_amount is not None else float("inf"),
                                  -(r.min_amount or 0)))
        rule = (match or [r for r in rules if r.is_exception_route] or [None])[0]
        if rule is None:
            return None
        pos = s.get(Position, rule.position_id) if rule.position_id else s.scalars(live(
            select(Position).where(Position.customer_id == customer_id, Position.role_key == rule.role_key),
            Position)).first()
        holder = s.get(Person, pos.holder_person_id) if pos and pos.holder_person_id else None
        deputy = s.get(Position, pos.deputy_position_id) if pos and pos.deputy_position_id else None
        deputy_holder = s.get(Person, deputy.holder_person_id) if deputy and deputy.holder_person_id else None
        return {
            "rule_id": rule.id, "exception_route": rule.is_exception_route and rule not in match,
            "clause": rule.clause, "source": rule.source, "role_key": rule.role_key or (pos.role_key if pos else ""),
            "position": pos.title if pos else None, "vacant": pos is not None and holder is None,
            "holder": {"name": holder.name, "email": holder.email} if holder else None,
            "deputy": {"position": deputy.title, "name": deputy_holder.name if deputy_holder else None,
                       "email": deputy_holder.email if deputy_holder else None} if deputy else None,
        }
