"""The people we know at the customer and its suppliers, for the world view.

Two sources, joined by email address:
- the company model (persons and positions read from the customer's own documents): name, title, unit;
- the mail threads: who we have written to, how much, about how many cases, and where they belong.

Availability comes from the knowledge layer: an automatic reply is stored as an `availability`
claim on the person (D-030). Someone counts as away while that claim is active, unless the
return date it names has passed or they have written to us since in person.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select

from app.core.db import session
from app.core.models import now
from app.knowledge.models import Claim, Person, Position
from app.mail.models import MailMessage, MailThread

# How long an automatic reply without a return date keeps someone marked away.
UNDATED_AWAY_DAYS = 10

_MONTHS = {m: i + 1 for i, names in enumerate([
    ("jan", "januar", "janvier", "enero", "gennaio", "ocak"), ("feb", "februar", "fevrier", "février", "febrero", "febbraio", "subat", "şubat"),
    ("mar", "märz", "maerz", "mars", "marzo", "mart"), ("apr", "april", "avril", "abril", "aprile", "nisan"),
    ("may", "mai", "mayo", "maggio", "mayis", "mayıs"), ("jun", "juni", "juin", "junio", "giugno", "haziran"),
    ("jul", "juli", "juillet", "julio", "luglio", "temmuz"), ("aug", "august", "aout", "août", "agosto", "agustos", "ağustos"),
    ("sep", "sept", "september", "septembre", "septiembre", "settembre", "eylul", "eylül"), ("oct", "okt", "oktober", "octobre", "octubre", "ottobre", "ekim"),
    ("nov", "november", "novembre", "noviembre", "kasim", "kasım"), ("dec", "dez", "dezember", "decembre", "décembre", "diciembre", "dicembre", "aralik", "aralık"),
]) for m in names}
_MONTH_WORD = r"([a-zäöüéûçışğ]{3,10})\.?"
_PATTERNS = [
    ("iso", re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")),
    ("dmy_word", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?" + _MONTH_WORD + r"(?:\s+(\d{4}))?", re.I)),
    ("mdy_word", re.compile(r"\b" + _MONTH_WORD + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?(?:\s+(\d{4}))?", re.I)),
    ("dmy_num", re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b")),
]


# Words that introduce a return date ("until 21 December", "bis zum 3.1.", "back on Monday 4 Jan").
_UNTIL = re.compile(r"\b(until|till|through|thru|back|return|returning|zurück|zurueck|bis|jusqu|hasta|fino|to)\b", re.I)


def _month(word: str) -> int | None:
    """A month from its name or abbreviation in the languages above ("December", "Dez.", "janv")."""
    w = word.lower()
    return _MONTHS.get(w) or _MONTHS.get(w[:4]) or _MONTHS.get(w[:3])


def return_date(text: str, ref: date) -> date | None:
    """The date an out-of-office text names as the return, or None.

    Only a date that follows a word like "until", "back" or "bis" counts: a reply also quotes the
    subject of the mail it answers, whose dates (a deadline, a delivery) say nothing about the
    person. A date without a year is read as the next such date from a month before `ref` on, so
    "until 3 January" written in December means the coming January.
    """
    for k in _UNTIL.finditer(text or ""):
        hit = _first_date(text[k.end():k.end() + 48], ref)
        if hit:
            return hit
    return None


def _first_date(text: str, ref: date) -> date | None:
    found: list[tuple[int, date]] = []
    for kind, rx in _PATTERNS:
        for m in rx.finditer(text or ""):
            try:
                if kind == "iso":
                    y, mo, d = int(m[1]), int(m[2]), int(m[3])
                elif kind == "dmy_word":
                    mo = _month(m[2])
                    if not mo:
                        continue
                    d, y = int(m[1]), int(m[3]) if m[3] else 0
                elif kind == "mdy_word":
                    mo = _month(m[1])
                    if not mo:
                        continue
                    d, y = int(m[2]), int(m[3]) if m[3] else 0
                else:
                    d, mo = int(m[1]), int(m[2])
                    y = int(m[3]) if m[3] else 0
                    if y and y < 100:
                        y += 2000
                if not y:
                    y = ref.year
                    if date(y, mo, d) < ref - timedelta(days=31):
                        y += 1
                found.append((m.start(), date(y, mo, d)))
            except ValueError:
                continue
    return min(found)[1] if found else None


_BOUNCE = re.compile(r"could not be delivered|undeliverable|delivery (status|has failed|failed)|unzustellbar|mailer-daemon|postmaster|returned mail", re.I)


def _away(reply: tuple[datetime, str] | None, claim: Claim | None, last_personal_in: datetime | None, at: datetime) -> dict | None:
    """Away while the latest automatic reply (or the availability claim made from it) holds."""
    if reply is None and claim is None:
        return None
    texts = [t for t in ((reply[1] if reply else ""), (claim.statement if claim else "")) if t]
    if any(_BOUNCE.search(t[:300]) for t in texts):
        return None  # a bounce says nothing about whether the person is in
    since = reply[0] if reply else claim.recorded_at
    if last_personal_in and since and last_personal_in > since:
        return None  # they wrote to us themselves after the automatic reply: back
    until = next((d for d in (return_date(t, (since or at).date()) for t in texts) if d), None)
    if until is not None:
        if until < at.date():
            return None
        return {"until": until.isoformat(), "since": since.isoformat() if since else None}
    if since and at - since > timedelta(days=UNDATED_AWAY_DAYS):
        return None
    return {"until": None, "since": since.isoformat() if since else None}


def _id(address: str, name: str) -> str:
    return hashlib.sha1((address or name).strip().lower().encode()).hexdigest()[:12]


def people(customer_id: str | None = None) -> list[dict]:
    """Everyone we know outside our own company, one row each. No email addresses leave this function."""
    at = now()
    with session() as s:
        tq = select(MailThread).where(MailThread.kind.in_(("customer", "supplier")))
        if customer_id:
            tq = tq.where(MailThread.customer_id == customer_id)
        threads = list(s.scalars(tq))
        ids = [t.id for t in threads]
        counts: dict[int, dict] = {}
        if ids:
            rows = s.execute(select(
                MailMessage.thread_id,
                func.count().filter(MailMessage.direction == "in"),
                func.count().filter(MailMessage.direction == "out"),
                func.max(MailMessage.at),
                func.max(MailMessage.at).filter(MailMessage.direction == "in", MailMessage.auto_reply.is_(False)),
            ).where(MailMessage.thread_id.in_(ids)).group_by(MailMessage.thread_id))
            counts = {r[0]: {"in": r[1], "out": r[2], "last": r[3], "personal_in": r[4]} for r in rows}
            for m in s.scalars(select(MailMessage).where(MailMessage.thread_id.in_(ids), MailMessage.direction == "in",
                                                         MailMessage.auto_reply.is_(True)).order_by(MailMessage.at)):
                counts.setdefault(m.thread_id, {})["reply"] = (m.at, f"{m.subject}\n{(m.text or '')[:1500]}")

        pq = select(Person).where(or_(Person.valid_to.is_(None), Person.valid_to > at), Person.superseded_by.is_(None))
        posq = select(Position).where(or_(Position.valid_to.is_(None), Position.valid_to > at), Position.superseded_by.is_(None),
                                      or_(Position.valid_from.is_(None), Position.valid_from <= at), Position.holder_person_id.is_not(None))
        cq = select(Claim).where(Claim.kind == "availability", Claim.subject_kind == "person", Claim.status == "active")
        if customer_id:
            pq, posq, cq = (q.where(m.customer_id == customer_id) for q, m in ((pq, Person), (posq, Position), (cq, Claim)))
        persons = list(s.scalars(pq))
        titles: dict[int, list[str]] = {}
        for p in s.scalars(posq.order_by(Position.id)):
            titles.setdefault(p.holder_person_id, []).append(p.title)
        claims: dict[str, Claim] = {}
        for c in s.scalars(cq.order_by(Claim.recorded_at)):
            claims[c.subject_key.strip().lower()] = c  # the newest one wins

    out: dict[str, dict] = {}

    def entry(address: str, name: str) -> dict:
        key = (address or "").strip().lower() or f"name:{name.strip().lower()}"
        if key not in out:
            out[key] = {"id": _id(address, name), "name": name, "kind": "", "place": None, "role": None, "unit": None,
                        "mails_in": 0, "mails_out": 0, "cases": set(), "last": None, "personal_in": None, "reply": None, "_address": key}
        return out[key]

    for t in threads:
        if not (t.counterpart_name or "").strip():
            continue  # a bare address tells the viewer nothing
        e = entry(t.counterpart_address, t.counterpart_name)
        c = counts.get(t.id, {})
        e["kind"] = e["kind"] or t.kind
        if t.place_id and not e["place"]:
            e["place"] = t.place_id
        e["mails_in"] += c.get("in", 0)
        e["mails_out"] += c.get("out", 0)
        if t.case_id:
            e["cases"].add(t.case_id)
        for k in ("last", "personal_in"):
            v = c.get(k)
            if v and (e[k] is None or v > e[k]):
                e[k] = v
        r = c.get("reply")
        if r and (e["reply"] is None or r[0] > e["reply"][0]):
            e["reply"] = r
    for p in persons:
        e = entry(p.email, p.name)
        e["name"] = p.name or e["name"]
        e["kind"] = e["kind"] or p.party_kind
        e["role"] = " / ".join(titles.get(p.id, [])) or None
        e["unit"] = p.org_unit or None
        if not e["place"]:
            e["place"] = f"customer:{p.customer_id}" if p.party_kind == "customer" else (f"supplier:{p.party_key}" if p.party_key else None)

    rows = []
    for e in out.values():
        if not e["place"]:
            continue
        rows.append({
            "id": e["id"], "name": e["name"], "kind": e["kind"], "place": e["place"], "role": e["role"], "unit": e["unit"],
            "mails_in": e["mails_in"], "mails_out": e["mails_out"], "cases": len(e["cases"]),
            "last": e["last"].isoformat() if e["last"] else None,
            "away": _away(e["reply"], claims.get(e["_address"]), e["personal_in"], at),
        })
    rows.sort(key=lambda r: (r["place"], r["name"]))
    return rows
