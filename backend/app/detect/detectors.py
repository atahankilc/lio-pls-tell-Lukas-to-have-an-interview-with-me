"""Detectors (D-032): checks over the common data model that open cases for the account lead.

Each detector is a row of data (key, case type, required views, parameters, one SQL). A run executes
every active detector whose inputs exist and are usable, and turns findings into cases: new ones
opened (capped per run, largest amounts first), known ones updated, dismissed ones left alone.
"""
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Case, now
from app.detect.models import Detector, DetectorFinding

log = logging.getLogger("detect")

SEEDS = Path(__file__).parent / "seeds"
COLUMNS = ("dedupe_key", "title", "summary", "supplier", "order_no", "part", "amount", "currency", "due_at", "evidence")
GONE_NOTE = "condition no longer in the data"
REDEFINED_NOTE = ("the detector's definition changed after this case opened, so its absence from the latest run says "
                  "nothing about the problem; check the data and the supplier's word instead")


def definition_hash(d: Detector) -> str:
    """What a detector checks: its SQL, parameters, inputs and case type. A finding only counts as gone when the
    same definition that found it no longer finds it; a redefined check is a different question (D-035 showed it)."""
    body = json.dumps({k: getattr(d, k, None) for k in ("sql", "params", "requires", "case_type")},
                      sort_keys=True, default=str)
    return hashlib.sha1(body.encode()).hexdigest()[:12]


def pick_new(findings: list[dict], known: set[str], limit: int) -> set[str]:
    """Which new findings become cases this run. Amounts mean different things per detector (money
    overpaid, value of a late order), so they are compared only within a detector: each detector's
    findings are ranked by amount, then detectors take turns, so one noisy check cannot use the whole
    allowance."""
    per: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for f in findings:
        if f["dedupe_key"] in known or f["dedupe_key"] in seen:
            continue
        seen.add(f["dedupe_key"])
        per.setdefault(f["detector"], []).append(f)
    queues = [sorted(v, key=lambda f: -abs(f.get("amount") or 0)) for v in per.values()]
    out: list[str] = []
    while len(out) < limit and any(queues):
        for q in queues:
            if q and len(out) < limit:
                out.append(q.pop(0)["dedupe_key"])
    return set(out)


def max_new() -> int:
    return int(os.environ.get("DETECT_MAX_NEW") or 15)


def seed_detectors() -> int:
    data = json.loads((SEEDS / "detectors.json").read_text())
    version = int(data.get("version", 1))
    n = 0
    with session() as s:
        for d in data["detectors"]:
            row = s.get(Detector, d["key"])
            if row is not None and (row.created_by != "seed" or row.version >= version):
                continue
            if row is None:
                row = Detector(key=d["key"])
                s.add(row)
            row.case_type, row.description, row.requires = d["case_type"], d["description"], list(d["requires"])
            row.params, row.sql, row.version, row.created_by, row.active = dict(d["params"]), d["sql"], version, "seed", True
            n += 1
    return n


def render(sql: str, params: dict, today: date) -> str:
    """Fill {today} and numeric parameters. Only numbers are substituted, so nothing reaches SQL as text."""
    values = {"today": f"DATE '{today.isoformat()}'"}
    for k, v in params.items():
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ValueError(f"parameter {k} must be a number")  # noqa: TRY004  (callers catch ValueError)
        values[k] = repr(float(v)) if isinstance(v, float) else str(int(v))

    def sub(m):
        if m.group(1) not in values:
            raise ValueError(f"unknown parameter {m.group(1)}")
        return values[m.group(1)]
    return re.sub(r"\{([a-z_]+)\}", sub, sql)


def _usable(customer_id: str, requires: list[str]) -> str:
    """Empty if every input exists and is usable; else why not."""
    from app.detect import mapping
    from app.workspace import tables
    maps = mapping.status(customer_id)
    for r in requires:
        if r.startswith("cv_"):
            m = maps.get(r[3:])
            if m is None or m.status in ("none", "failed"):
                return f"{r} is {'not mapped' if m is None else m.status}" + (f": {'; '.join(m.notes[:2])}" if m and m.notes else "")
        elif not tables.has_table(customer_id, r):
            return f"{r} does not exist yet"
    return ""


def _clean(v):
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def run_detector(customer_id: str, d: Detector, today: date) -> list[dict]:
    from app.workspace import tables
    rows = tables.fetch_dicts(customer_id, render(d.sql, d.params, today))
    out = []
    for r in rows:
        if not r.get("dedupe_key"):
            continue
        f = {k: _clean(r.get(k)) for k in COLUMNS}
        f["detector"], f["case_type"], f["definition"] = d.key, d.case_type, definition_hash(d)
        out.append(f)
    return out


LATE_TYPES = ("late_or_unconfirmed_order",)
NO_AMOUNT_TYPES = ("terms_mismatch",)  # a terms mismatch puts no sum at risk by itself; the order value is not one


def drop_order_value(findings: list[dict]) -> None:
    for f in findings:
        if f.get("case_type") in NO_AMOUNT_TYPES and f.get("amount") is not None:
            f["summary"] = f"{f.get('summary') or ''} (order value {f['amount']:,.2f} {f.get('currency') or ''}".rstrip() \
                + "; no money counted at risk)"
            f["amount"] = None
SHORTAGE_TYPE = "stock_shortage"


def _nk(x) -> str:
    return re.sub(r"^0+([0-9])", r"\1", re.sub(r"[^a-z0-9]", "", str(x or "").lower()))


def value_late_orders(findings: list[dict], shortage_ran: bool) -> None:
    """A late order puts money at risk only through the shortage it causes (D-060), so its amount is that exposure,
    not the order's value: the projected shortfall of its parts (the stock-out check's valuation, which already
    plans with confirmed dates). Each part's shortfall is carried by one late order (the largest), so it is never
    counted twice. No projected shortfall means no money at risk; the order value stays in the summary."""
    shortages = {_nk(f.get("part")): f for f in findings if f.get("case_type") == SHORTAGE_TYPE and f.get("amount")}
    late = [f for f in findings if f.get("case_type") in LATE_TYPES]
    carrier: dict[str, dict] = {}
    for f in sorted(late, key=lambda f: -(f.get("amount") or 0)):
        for p in str(f.get("part") or "").split(", "):
            if _nk(p) in shortages:
                carrier.setdefault(_nk(p), f)
    for f in late:
        value, cur = f.get("amount"), f.get("currency") or ""
        f["order_value"], f["order_currency"] = value, cur
        mine = [shortages[k] for k, g in carrier.items() if g is f]
        others = sorted({str(g.get("order_no")) for k, g in carrier.items() if g is not f and any(
            _nk(p) == k for p in str(f.get("part") or "").split(", "))})
        note = f"order value {value:,.2f} {cur}".rstrip() if value else ""
        if mine:
            curs = {m.get("currency") for m in mine}
            exp = mine if len(curs) == 1 else [max(mine, key=lambda m: m.get("amount") or 0)]
            f["amount"], f["currency"] = round(sum(float(m["amount"]) for m in exp), 2), exp[0].get("currency")
            note += ("; " if note else "") + "money at risk: the projected shortfall of " + "; ".join(
                str(m.get("title")) for m in exp)
        else:
            f["amount"] = None
            if others:
                why = f"the shortfall of the same part is counted on order {', '.join(others)}"
            elif shortage_ran:
                why = "no stock-out is projected from this delay"
            else:
                why = "the stock-out projection did not run, so the exposure is not known"
            note += ("; " if note else "") + f"no money counted at risk: {why}"
        f["summary"] = f"{f.get('summary') or ''} ({note})".strip()


SHIPMENTS = "cv_inbound_shipment"


def handed_over(customer_id: str, orders: list[str], today: date) -> dict[str, dict]:
    """Orders whose goods have all left the supplier: every part of the order is on a shipment that departed (ETD on
    or before today) and no shipment of the order is still to depart. When the data gives the shipped quantity of a
    part, it must cover the order's open quantity of that part (a partial shipment leaves the rest with the supplier).
    The supplier can no longer speed those up; the case is one to watch. Read from the shipment data only (status
    words differ between sources; the ETD does not)."""
    from app.workspace import tables
    if not orders or _usable(customer_id, [SHIPMENTS]):
        return {}
    rows = tables.fetch_dicts(customer_id, f"SELECT shipment, etd, eta, part, order_refs FROM {SHIPMENTS}")
    parts_of: dict[str, set] = {}
    shipped: dict[tuple, float] = {}  # (shipment, part) -> largest quantity any source states
    for r in rows:
        if r.get("shipment") and r.get("part"):
            parts_of.setdefault(str(r["shipment"]), set()).add(_nk(r["part"]))
            if r.get("quantity") is not None:
                k = (str(r["shipment"]), _nk(r["part"]))
                shipped[k] = max(shipped.get(k, 0.0), float(r["quantity"]))
    ordered: dict[tuple, float] = {}
    if not _usable(customer_id, ["cv_purchase_order_line"]):
        for r in tables.fetch_dicts(customer_id, "SELECT order_no, part, quantity FROM cv_purchase_order_line "
                                                 "WHERE coalesce(status, 'open') = 'open'"):
            if r.get("quantity") is not None:
                k = (_nk(r.get("order_no")), _nk(r.get("part")))
                ordered[k] = ordered.get(k, 0.0) + float(r["quantity"])
    out: dict[str, dict] = {}
    wanted = {_nk(o): o for o in orders}
    by_order: dict[str, list[dict]] = {}
    for r in rows:
        for ref in re.split(r"[^0-9A-Za-z]+", str(r.get("order_refs") or "")):
            if _nk(ref) in wanted:
                by_order.setdefault(_nk(ref), []).append(r)
    for k, rs in by_order.items():
        def day(v):
            try:
                return date.fromisoformat(str(v)[:10])
            except ValueError:
                return None
        gone = [r for r in rs if day(r.get("etd")) and day(r["etd"]) <= today]
        pending = [r for r in rs if day(r.get("etd")) and day(r["etd"]) > today]
        if not gone or pending:
            continue
        ships = sorted({str(r["shipment"]) for r in gone if r.get("shipment")})
        covered = set()
        for part in set().union(*(parts_of.get(sh, set()) for sh in ships)) if ships else set():
            qty = [shipped[(sh, part)] for sh in ships if (sh, part) in shipped]
            need = ordered.get((k, part))
            if qty and need and sum(qty) + 0.5 < need:
                continue  # part of it is still at the supplier
            covered.add(part)
        out[wanted[k]] = {"shipments": ships, "covered": covered,
                          "eta": max((str(r.get("eta"))[:10] for r in gone if r.get("eta")), default=None)}
    return out


def mark_handed_over(customer_id: str, findings: list[dict], today: date) -> None:
    """A late order whose goods all left the supplier is to be watched, not chased."""
    late = [f for f in findings if f.get("case_type") in LATE_TYPES and f.get("order_no")]
    info = handed_over(customer_id, [str(f["order_no"]) for f in late], today)
    for f in late:
        h = info.get(str(f["order_no"]))
        parts = {_nk(p) for p in str(f.get("part") or "").split(", ") if p.strip()}
        if not h or not parts or not parts <= h["covered"]:
            continue
        f["handed_over"] = {"shipments": h["shipments"], "eta": h["eta"]}
        f["summary"] = (f"{f.get('summary') or ''} (already left the supplier on {', '.join(h['shipments'])}"
                        f"{', arriving ' + h['eta'] if h['eta'] else ''}: the supplier cannot speed this up; watch the "
                        "arrival and plan around it)").strip()


WATCH_NEXT = ("Watch: the goods already left the supplier, so there is nothing to expedite there. On the arrival date "
              "check the receipt and the stock-out risk; if the arrival slips or a stock-out comes closer, act on that.")


def _evidence(f: dict) -> list[dict]:
    items = []
    for part in str(f.get("evidence") or "").split(" || "):
        part = part.strip()
        if not part:
            continue
        m = re.match(r'^([^:]+?\.[a-z0-9]{2,5}): "(.*)"', part, re.DOTALL)
        items.append({"source": m.group(1), "quote": m.group(2)[:500]} if m else {"source": part[:300], "quote": ""})
    items.append({"source": f"detector:{f['detector']}", "quote": f.get("summary") or "", "amount": f.get("amount")})
    return items


def _subject(f: dict) -> dict:
    return {k: f[k] for k in ("supplier", "order_no", "part") if f.get(k)}


def watch_until(f: dict):
    """When a watched case next needs a look: the arrival date, else the need date, else tomorrow."""
    from datetime import timedelta

    from app.core.tools import ToolError
    from app.runtime import cases
    eta = (f.get("handed_over") or {}).get("eta")
    for v in (eta, f.get("due_at")):
        if not v:
            continue
        try:
            return cases.parse_when(str(v))
        except ToolError:
            continue
    return now() + timedelta(days=1)


def _open(customer_id: str, owner: str, f: dict, run_id: str) -> int:
    from app.runtime import cases
    watch = bool(f.get("handed_over"))
    with session() as s:
        c = Case(customer_id=customer_id, type=f["case_type"], title=str(f["title"])[:300], summary=f.get("summary") or "",
                 evidence=_evidence(f), value_amount=f.get("amount"), value_currency=f.get("currency") or None,
                 subject=_subject(f), stage="awaiting" if watch else "detected", owner_agent_id=owner,
                 created_by=f"detector:{f['detector']}",
                 next_action=WATCH_NEXT if watch else (
                     "Review the detector's finding: confirm it against the data and documents, then act, or close it "
                     "as invalid with the reason"),
                 next_action_at=watch_until(f) if watch else now(),
                 waiting_on="watch" if watch else "", wait_reason=WATCH_NEXT if watch else "",
                 deadline_at=cases.parse_when(f.get("due_at")) if f.get("due_at") else None,
                 detector_key=f["dedupe_key"], status="watch" if watch else "open")
        s.add(c)
        s.flush()
        cid = c.id
        deadline = c.deadline_at.isoformat() if c.deadline_at else None
    events.emit("case.opened", agent_id=owner, customer_id=customer_id, case_id=cid, case_type=f["case_type"],
                title=str(f["title"])[:300], value_amount=f.get("amount"), value_currency=f.get("currency"), owner=owner,
                by=f"detector:{f['detector']}", run_id=run_id, deadline_at=deadline)
    return cid


async def run(customer_id: str, today: date | None = None) -> dict:
    """Run every usable detector for one customer and act on the findings."""
    import asyncio

    from app.runtime import roles
    today = today or datetime.now(UTC).date()
    run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    owner = roles.account_lead_of(customer_id)
    with session() as s:
        dets = [d for d in s.scalars(select(Detector).where(Detector.active.is_(True)).order_by(Detector.key))
                if d.customer_id in (None, customer_id)]
    findings, skipped, errors = [], {}, {}
    for d in dets:
        why = await asyncio.to_thread(_usable, customer_id, d.requires)
        if why:
            skipped[d.key] = why
            continue
        try:
            findings += await asyncio.to_thread(run_detector, customer_id, d, today)
        except Exception as e:  # noqa: BLE001  one broken detector must not stop the others
            errors[d.key] = str(e).split("\n")[0][:300]
    value_late_orders(findings, any(d.case_type == SHORTAGE_TYPE and d.key not in skipped and d.key not in errors
                                    for d in dets))
    drop_order_value(findings)
    await asyncio.to_thread(mark_handed_over, customer_id, findings, today)
    with session() as s:
        by_key = {c.detector_key: c for c in s.scalars(select(Case).where(
            Case.customer_id == customer_id, Case.detector_key.is_not(None)).order_by(Case.id))}
    seen = set()
    new_keys = pick_new(findings, set(by_key), max_new())
    opened, updated, deferred = [], 0, 0
    records = []
    for f in findings:
        if f["dedupe_key"] in seen:
            continue
        seen.add(f["dedupe_key"])
        c = by_key.get(f["dedupe_key"])
        outcome, case_id = "unchanged", c.id if c else None
        if c is None:
            if owner and f["dedupe_key"] in new_keys:
                who = roles.owner_for_supplier(customer_id, f.get("supplier")) or owner
                case_id = await asyncio.to_thread(_open, customer_id, who, f, run_id)
                opened.append(case_id)
                outcome = "opened"
            else:
                outcome, deferred = "deferred", deferred + 1
        elif c.status in ("resolved", "dropped") and c.resolution == "invalid":
            outcome = "dismissed"
        else:
            outcome = await asyncio.to_thread(_update, c.id, f)
            updated += outcome == "updated"
        records.append(DetectorFinding(customer_id=customer_id, run_id=run_id, detector=f["detector"],
                                       dedupe_key=f["dedupe_key"], title=str(f["title"])[:300], amount=f.get("amount"),
                                       currency=f.get("currency") or "", data=f, case_id=case_id, outcome=outcome))
    ran = {d.key: definition_hash(d) for d in dets if d.key not in skipped and d.key not in errors}
    gone, redefined = await asyncio.to_thread(_mark_gone, customer_id, seen, ran)
    with session() as s:
        s.add_all(records)
    result = {"run_id": run_id, "findings": len(seen), "new_cases": len(opened), "updated": updated, "deferred": deferred,
              "gone": gone, "redefined": redefined, "skipped": skipped, "errors": errors, "owner": owner}
    events.emit("detector.ran", customer_id=customer_id, **{k: result[k] for k in (
        "run_id", "findings", "new_cases", "updated", "deferred", "gone", "redefined")}, skipped=len(skipped), errors=len(errors))
    return result


def _update(case_id: int, f: dict) -> str:
    """Refresh a known case when the amount changed; reopen a non-dismissed closed case only if the amount grew.

    "Changed" and "grew" compare with what this detector last reported, not with the case's amount: an owner who
    corrects the amount and closes must not be reopened by the same unchanged finding (D-045)."""
    from app.runtime import cases
    if f.get("handed_over") and to_watch(case_id, f):
        return "updated"
    with session() as s:
        c = s.get(Case, case_id)
        reported = [e.get("amount") for e in (c.evidence or [])
                    if str(e.get("source", "")).startswith("detector:") and e.get("amount") is not None]
        known = bool(reported)
        old = reported[-1] if known else (c.value_amount or 0)
        amount = f.get("amount") or 0
        none = f.get("amount") is None and f.get("case_type") in LATE_TYPES + NO_AMOUNT_TYPES  # no amount (D-060)
        new_deadline = cases.parse_when(f.get("due_at")) if f.get("due_at") else None
        moved = new_deadline is not None and c.deadline_at != new_deadline and c.status not in ("resolved", "dropped")
        if moved:  # e.g. a stock-out day that moved with the plan or a shipment
            c.deadline_at = new_deadline
        owner = c.owner_agent_id
        same = abs(amount - old) < 0.01 and GONE_NOTE not in (c.wait_reason or "")
    if same:
        if moved:
            from app.runtime.decisions import emit_case
            emit_case(case_id, owner)
            return "updated"
        return "unchanged"
    with session() as s:
        c = s.get(Case, case_id)
        entry = {"source": f"detector:{f['detector']}", "quote": f.get("summary") or "", "amount": amount,
                 "at": now().isoformat()}
        if c.status in ("resolved", "dropped"):
            if not known and c.status == "resolved":  # first run that records its amount: remember it, do not reopen
                c.evidence = list(c.evidence or []) + [entry]
                return "unchanged"
            if amount <= old or c.resolution == "duplicate":  # a duplicate lives on in the case it duplicates
                return "unchanged"
            c.stage, c.resolution, c.closed_at = "detected", "", None
            c.next_action, c.next_action_at = "The detector found this again with a larger amount; review it", now()
        c.value_amount = None if none else amount
        if f.get("currency"):
            c.value_currency = f["currency"]
        c.evidence = list(c.evidence or []) + [entry]
        if GONE_NOTE in (c.wait_reason or ""):
            c.wait_reason = ""
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        owner = c.owner_agent_id
    if moved:
        from app.runtime.decisions import emit_case
        emit_case(case_id, owner)
    return "updated"


def to_watch(case_id: int, f: dict) -> bool:
    """Move an open late-order case to watch once its goods have all left the supplier. False if nothing changed."""
    from app.runtime import cases
    from app.runtime.decisions import emit_case
    with session() as s:
        c = s.get(Case, case_id)
        if c is None or c.stage == "closed" or c.waiting_on == "watch":
            return False
        h = f["handed_over"]
        quote = (f"Shipments {', '.join(h['shipments'])} left the supplier"
                 + (f", arriving {h['eta']}" if h.get("eta") else "") + "; every part of the order is on them.")
        if any(quote == e.get("quote") for e in (c.evidence or [])):
            return False
        c.evidence = list(c.evidence or []) + [{
            "source": f"detector:{f.get('detector') or 'shipments'}", "at": now().isoformat(), "quote": quote}]
        if c.waiting_on in ("customer", "decision"):
            # A person on the customer's side is doing something on it: do not pull the case from under them; tell
            # the owner, who can set waiting_on "watch" once that is settled.
            c.next_action = (f"{quote} The supplier can no longer speed this up. Once the open point with the "
                             f"customer is settled, set waiting_on \"watch\" until the arrival. Before: {c.next_action}")[:2000]
            c.next_action_at = now()
        else:
            c.stage, c.waiting_on, c.wait_reason = "awaiting", "watch", WATCH_NEXT
            c.next_action, c.next_action_at = WATCH_NEXT, watch_until(f)
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        owner = c.owner_agent_id
    emit_case(case_id, owner)
    return True


def _mark_gone(customer_id: str, seen: set[str], ran: dict[str, str]) -> tuple[int, int]:
    """Open detector cases whose finding no longer appears get a note; the owner decides.

    `ran` maps each detector that ran to its current definition. The note goes only on cases the current
    definition had found before: if the detector was redefined since, missing from this run means nothing, so
    no note, and a note an older run wrote under another definition is withdrawn. Returns (gone, redefined)."""
    n = withdrawn = 0
    with session() as s:
        open_cases = [c for c in s.scalars(select(Case).where(Case.customer_id == customer_id, Case.detector_key.is_not(None),
                                                               Case.status.not_in(("resolved", "dropped"))))
                      if (c.created_by or "").removeprefix("detector:") in ran and c.detector_key not in seen]
        keys = [c.detector_key for c in open_cases]
        found_by: dict[str, set[str]] = {}
        if keys:
            for f in s.scalars(select(DetectorFinding).where(DetectorFinding.customer_id == customer_id,
                                                             DetectorFinding.dedupe_key.in_(keys))):
                found_by.setdefault(f.dedupe_key, set()).add((f.data or {}).get("definition") or "")
        for c in open_cases:
            det = (c.created_by or "").removeprefix("detector:")
            noted = GONE_NOTE in (c.wait_reason or "")
            if ran[det] in found_by.get(c.detector_key, set()):
                if noted:
                    continue
                c.evidence = list(c.evidence or []) + [{"source": f"detector:{det}", "quote": f"The {GONE_NOTE} on "
                                                        f"{now().date().isoformat()}; it may be fixed (proof for a close)"}]
                c.wait_reason = (c.wait_reason + "; " if c.wait_reason else "") + GONE_NOTE
                n += 1
            elif noted:
                parts = [p for p in (c.wait_reason or "").split("; ") if p.strip() != GONE_NOTE]
                c.wait_reason = "; ".join(parts)
                c.evidence = list(c.evidence or []) + [{"source": f"detector:{det}", "quote": f"Withdrawn on "
                                                        f"{now().date().isoformat()}: the earlier note '{GONE_NOTE}'. "
                                                        f"{REDEFINED_NOTE[0].upper()}{REDEFINED_NOTE[1:]}."}]
                withdrawn += 1
    return n, withdrawn



def watch_open(customer_id: str, *, apply: bool = False, today: date | None = None) -> list[dict]:
    """Open late-order cases opened under an older detector definition are never matched by today's findings, so the
    run does not check them for departed goods. Check them once. Dry run unless `apply`."""
    today = today or datetime.now(UTC).date()
    with session() as s:
        late = [{"case_id": c.id, "case_type": c.type, "order_no": (c.subject or {}).get("order_no"),
                 "part": (c.subject or {}).get("part"), "summary": "", "detector": "shipments",
                 "due_at": c.deadline_at.isoformat() if c.deadline_at else None}
                for c in s.scalars(select(Case).where(Case.customer_id == customer_id, Case.stage != "closed",
                                                      Case.type.in_(LATE_TYPES)).order_by(Case.id))
                if (c.subject or {}).get("order_no")]
    mark_handed_over(customer_id, late, today)
    out = [{"case_id": f["case_id"], **f["handed_over"]} for f in late if f.get("handed_over")]
    if apply:
        for f in late:
            if f.get("handed_over"):
                to_watch(f["case_id"], f)
    return out
