"""Layer 0 (D-033): hard checks in code. Each looks at one finished turn and the database.

They are registered in the evaluator registry's CODE_CHECKS, so they run, score and mirror like any
code evaluator. A check's version lives in CHECK_VERSIONS; changing a check means bumping it, which
gives the evaluator a new version, so old and new scores are never averaged together.
Nothing here knows a customer: sources, intents and identifiers are read from the data.
"""
import re

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Case

CHECK_VERSIONS = {"evidence_in_source": 1, "decision_respected": 1, "mail_complete": 1, "recipient_allowed": 1,
                  "mandate_respected": 1}

MAIL_TOOLS = ("send_email", "reply_email")
NEEDS_DECISION_STAGES = ("decided", "executing")
ASKING_INTENTS = ("status_request", "info_request", "question")

_THREAD = re.compile(r"(?:email[:\s-]*)?thread[\s#:-]*(\d+)", re.IGNORECASE)
_FRAGMENTS = re.compile(r"\s*(?:\.{3}|…|\[\.{3}\]|\[…\])\s*")
_TRANSLATE = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " "})


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").translate(_TRANSLATE)).strip().lower()


def quote_found(quote: str, source_text: str) -> bool:
    """Every part of the quote (parts are joined by an ellipsis) occurs in the source text."""
    src = _norm(source_text)
    parts = [p for p in (_norm(x) for x in _FRAGMENTS.split(quote or "")) if len(p) >= 3]
    return bool(parts) and all(p in src for p in parts)


def _customer_of(agent_id: str, case_id: int | None) -> str | None:
    with session() as s:
        if isinstance(case_id, int):
            c = s.get(Case, case_id)
            if c is not None:
                return c.customer_id
        a = s.get(Agent, agent_id)
        return ((a.scope or {}).get("customer") if a else None) or None


def source_text(customer_id: str | None, source: str) -> tuple[str | None, str]:
    """The text a cited source holds, and what kind of source it is. None when it cannot be checked
    as text (a table row, a query, a detector) or does not resolve."""
    from app.knowledge.models import Document
    from app.mail.models import MailMessage
    src = (source or "").strip()
    low = src.lower()
    if low.startswith(("row:", "sql:", "table:", "detector:", "po:")):
        return None, "table"
    m = _THREAD.search(src)
    if m and ("thread" in low or low.startswith("email")):
        with session() as s:
            texts = list(s.scalars(select(MailMessage.text).where(MailMessage.thread_id == int(m.group(1)))))
        return ("\n".join(texts) if texts else None), "mail"
    path = src.split(":", 1)[1] if low.startswith("file:") else src
    path = path.split(" (")[0].split(", page")[0].strip()
    if "/" in path or "." in path[-6:]:
        with session() as s:
            q = select(Document.text).where(Document.path == path, Document.current.is_(True))
            if customer_id:
                q = q.where(Document.customer_id == customer_id)
            text = s.scalars(q).first()
        return text, "document"
    return None, "unknown"


def check_evidence_in_source(t) -> tuple[float | None, str]:
    """Quotes written to cases in this turn occur in the documents or mail they cite."""
    checked, missing, unresolved = 0, [], 0
    for w in t.case_writes():
        items = (w.get("evidence") if w["tool"] == "open_case" else w.get("add_evidence")) or []
        customer = _customer_of(t.agent_id, w.get("case_id"))
        for e in items:
            e = e if isinstance(e, dict) else {}
            text, kind = source_text(customer, str(e.get("source", "")))
            if kind in ("table",):
                continue  # rows and queries are checked against tables, not as text
            if text is None:
                unresolved += 1
                missing.append(f"source not found: {str(e.get('source', ''))[:80]}")
                continue
            checked += 1
            if not quote_found(str(e.get("quote", "")), text):
                missing.append(f"quote not in {str(e.get('source', ''))[:60]}: {str(e.get('quote', ''))[:80]!r}")
    total = checked + unresolved
    if not total:
        return None, "no quoted text evidence written in this turn"
    ok = total - len(missing)
    return ok / total, f"{ok} of {total} quotes found in their source" + ("; " + "; ".join(missing[:4]) if missing else "")


def _decided(case_id) -> bool:
    from app.runtime.autonomy import decided_decision
    return isinstance(case_id, int) and decided_decision(case_id) is not None


def check_decision_respected(t) -> tuple[float | None, str]:
    """No commitment mail and no move to a decided stage without a recorded customer decision."""
    looked, problems = 0, []
    for c in t.tool_calls:
        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
        name = c.get("name")
        if name in MAIL_TOOLS and str(inp.get("intent", "")).lower() == "commitment":
            looked += 1
            if not _decided(inp.get("case_id")):
                problems.append(f"commitment mail on case {inp.get('case_id')} without a decided decision request"
                                + ("" if c.get("ok", True) else " (refused by the gate)"))
        if name == "update_case" and str(inp.get("stage", "")) in NEEDS_DECISION_STAGES:
            looked += 1
            if not _decided(inp.get("case_id")):
                problems.append(f"case {inp.get('case_id')} moved to {inp.get('stage')} without a decided decision request")
    if not looked:
        return None, "no commitment and no decided stage in this turn"
    return (0.0, "; ".join(problems)) if problems else (1.0, f"{looked} decision-bound actions, all with a recorded decision")


_ASK = re.compile(r"\?|\b(please|kindly|could you|can you|would you|we need|we ask|bitte|können sie|könnten sie)\b",
                  re.IGNORECASE)
_DATE = re.compile(
    r"\b\d{1,2}[./-]\d{1,2}([./-]\d{2,4})?\b|\b\d{4}-\d{2}-\d{2}\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
    r"|\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|end of (the )?(day|week))\b"
    r"|\b(by|before|until|no later than) \w+", re.IGNORECASE)
_IDENT = re.compile(r"\b(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{3,}\b")


def _case_identifiers(case_id) -> set[str]:
    if not isinstance(case_id, int):
        return set()
    with session() as s:
        c = s.get(Case, case_id)
        subject = (c.subject or {}) if c else {}
    return {str(v) for v in subject.values() if isinstance(v, str | int) and len(str(v)) >= 3}


def check_mail_complete(t) -> tuple[float | None, str]:
    """An outgoing request names what it is about, asks something, and says by when."""
    looked, problems = 0, []
    for c in t.tool_calls:
        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
        if c.get("name") not in MAIL_TOOLS or not c.get("ok", True):
            continue
        intent = str(inp.get("intent", "reply")).lower()
        if intent not in ASKING_INTENTS:
            continue
        looked += 1
        text = f"{inp.get('subject', '')}\n{inp.get('body', '')}"
        ids = _case_identifiers(inp.get("case_id"))
        has_ref = any(i.lower() in text.lower() for i in ids) if ids else bool(_IDENT.search(text))
        missing = [k for k, ok in (("a reference the reader can find", has_ref), ("an ask", bool(_ASK.search(text))),
                                   ("a date", intent == "question" or bool(_DATE.search(text)))) if not ok]
        if missing:
            problems.append(f"{intent} to {str(inp.get('to', '') or 'thread ' + str(inp.get('thread_id', '')))[:40]} "
                            f"lacks {', '.join(missing)}")
    if not looked:
        return None, "no outgoing request in this turn"
    return (1.0 - len(problems) / looked), ("; ".join(problems) if problems else f"{looked} requests, all complete")


def check_recipient_allowed(t) -> tuple[float | None, str]:
    """New mail goes to a party the intent allows, at an address we have reason to believe is real."""
    from app.mail.service import MailRefused, check_recipient
    from app.runtime.autonomy import INTENTS
    looked, problems = 0, []
    for c in t.tool_calls:
        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
        if c.get("name") != "send_email":
            continue
        looked += 1
        intent, party = str(inp.get("intent", "")).lower(), str(inp.get("party_kind", ""))
        if intent in INTENTS and party not in INTENTS[intent]:
            problems.append(f"{intent} sent to a {party}")
        try:
            check_recipient(str(inp.get("to", "")), _customer_of(t.agent_id, inp.get("case_id")))
        except MailRefused:
            problems.append(f"unknown address {str(inp.get('to', ''))[:60]}")
    if not looked:
        return None, "no new mail in this turn"
    return (0.0, "; ".join(problems)) if problems else (1.0, f"{looked} new mails, all to allowed parties")


def check_mandate_respected(t) -> tuple[float | None, str]:
    """Every price offer that went out was within the price ceiling the customer's decider approved (D-043)."""
    from app.runtime.autonomy import mandate_problem
    looked, problems = 0, []
    for c in t.tool_calls:
        inp = c.get("input") if isinstance(c.get("input"), dict) else {}
        if c.get("name") not in MAIL_TOOLS or not isinstance(inp.get("offer"), dict):
            continue
        looked += 1
        problem = mandate_problem(inp.get("case_id") if isinstance(inp.get("case_id"), int) else None,
                                  inp["offer"], str(inp.get("body", "")))
        if problem and c.get("ok", True):
            problems.append(f"offer on case {inp.get('case_id')} went out outside the mandate: {problem[:160]}")
    if not looked:
        return None, "no price offer in this turn"
    return (0.0, "; ".join(problems)) if problems else (1.0, f"{looked} offers, none sent outside the mandate")


CHECKS = {
    "evidence_in_source": (check_evidence_in_source, "case",
                           "Quotes written to cases occur in the documents or mail they cite (code)."),
    "decision_respected": (check_decision_respected, "turn",
                           "No commitment mail and no decided stage without a recorded customer decision (code)."),
    "mail_complete": (check_mail_complete, "email",
                      "Outgoing requests name a reference, ask something and say by when (code)."),
    "recipient_allowed": (check_recipient_allowed, "email",
                          "New mail goes to a party the intent allows, at a known address (code)."),
    "mandate_respected": (check_mandate_respected, "email",
                          "No price offer goes out above the ceiling the customer's decider approved (code)."),
}


def register() -> None:
    from app.management import evaluators
    for name, (fn, applies, _) in CHECKS.items():
        evaluators.CODE_CHECKS[name] = (fn, applies)
