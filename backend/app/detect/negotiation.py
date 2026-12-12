"""Negotiator (D-043): the negotiation brief for a price case, built in code from cited sources.

`price_position` reads the contract terms, the price history, the supplier's notice, the annual volume and other
suppliers' prices for the same part. No model call: every line is a row of a canonical view or an extracted
document table, with its source. It never mails or changes anything; the case owner uses it to ask the decider
for a mandate (request_decision) and to argue with the supplier.
"""
import json
import re
from datetime import date, timedelta

from pydantic import BaseModel, Field

from app.core.db import session
from app.core.models import Case
from app.core.tools import ToolContext, ToolError, tool

# Contract clauses that matter for a price: by their kind or clause name, in the words extraction uses.
PRICE_CLAUSE = re.compile(r"pric|adjust|index|escalat|notice|cap\b|currency|payment|term", re.I)


def _lit(v) -> str:
    """A value as a SQL literal: dates typed, everything else a quoted string (no value reaches SQL unquoted)."""
    if isinstance(v, date):
        return f"DATE '{v.isoformat()}'"
    return "'" + str(v).replace("'", "''") + "'"


def _rows(customer_id: str, sql: str, params: list | None = None) -> list[dict]:
    from app.workspace import tables
    parts = sql.split("?")
    if len(parts) - 1 != len(params or []):
        raise ValueError("placeholder count does not match the parameters")
    sql = parts[0] + "".join(_lit(p) + rest for p, rest in zip(params or [], parts[1:], strict=True))
    try:
        return tables.fetch_dicts(customer_id, sql)
    except Exception:  # noqa: BLE001  a missing view or table means: nothing from that source
        return []


def _num(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, int | float):
        return float(v)
    m = re.search(r"-?\d[\d.,']*", str(v))
    if not m:
        return None
    s = m.group(0).replace("'", "")
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rindex(".") > s.rindex(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".") if len(s.split(",")[-1]) != 3 else s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _src(path, page=None) -> str:
    return f"{path}" + (f", page {page}" if page not in (None, "") else "")


def position(customer_id: str, supplier: str, part: str, today: date | None = None) -> dict:
    """The negotiation brief for one supplier and part. Every list item has a `source`."""
    today = today or date.today()
    supplier, names = resolve_supplier(customer_id, supplier)
    name_match = " OR ".join("nk(supplier) LIKE '%' || nk(?) || '%'" for _ in names)
    out: dict = {"supplier": supplier, "supplier_name": names[0], "part": part, "gaps": []}

    clauses = _rows(customer_id, f"SELECT clause, kind, summary, part_number, price, currency, valid_from, valid_to, "
                                 f"notice_period, rate, source_path, page FROM doc_contract WHERE ({name_match})", names)
    terms, contract_price = [], None
    for c in clauses:
        is_price_row = c.get("part_number") and _norm(c["part_number"]) == _norm(part) and _num(c.get("price")) is not None
        if is_price_row or c.get("notice_period") or c.get("rate") or PRICE_CLAUSE.search(f"{c.get('kind')} {c.get('clause')}"):
            if c.get("part_number") and _norm(c["part_number"]) != _norm(part):
                continue  # another part's price row
            terms.append({"clause": c.get("clause") or c.get("kind"), "text": c.get("summary"),
                          **({"price": _num(c["price"]), "currency": c.get("currency")} if is_price_row else {}),
                          **({"notice_period": c["notice_period"]} if c.get("notice_period") else {}),
                          **({"rate": c["rate"]} if c.get("rate") else {}),
                          "valid": [str(c.get("valid_from") or ""), str(c.get("valid_to") or "")],
                          "source": _src(c.get("source_path"), c.get("page"))})
            if is_price_row:
                contract_price = {"price": _num(c["price"]), "currency": c.get("currency"),
                                  "source": _src(c.get("source_path"), c.get("page"))}
    out["contract_terms"] = terms
    out["contract_price"] = contract_price
    if not clauses:
        out["gaps"].append("no extracted contract for this supplier (doc_contract)")
    elif contract_price is None:
        out["gaps"].append("the contract names no price for this part")

    hist = _rows(customer_id, "SELECT supplier, price, currency, valid_from, valid_to, kind, source FROM cv_part_price "
                              "WHERE nk(part) = nk(?) ORDER BY valid_from NULLS FIRST", [part])
    out["price_history"] = [{"price": h["price"], "currency": h.get("currency"), "valid_from": str(h.get("valid_from") or ""),
                             "kind": h.get("kind"), "source": f"cv_part_price ({h.get('source')})"}
                            for h in hist if _norm(h.get("supplier")) == _norm(supplier)]
    out["other_suppliers"] = [{"supplier": h.get("supplier"), "price": h["price"], "currency": h.get("currency"),
                               "kind": h.get("kind"), "source": f"cv_part_price ({h.get('source')})"}
                              for h in hist if h.get("supplier") and _norm(h["supplier"]) != _norm(supplier)]
    if not out["other_suppliers"]:
        out["gaps"].append("no other supplier's price for this part in the data")

    notices = _rows(customer_id, f"SELECT kind, change, old_value, new_value, currency, effective_date, response_deadline, "
                                 f"reason, source_path, page, quote FROM doc_supplier_notice WHERE ({name_match}) "
                                 f"AND nk(part_number) = nk(?)", [*names, part])
    asked = None
    for n in notices:
        old, new = _num(n.get("old_value")), _num(n.get("new_value"))
        if old is None or new is None or new <= old:
            continue
        cand = {"from": old, "to": new, "currency": n.get("currency"), "effective": n.get("effective_date"),
                "respond_by": n.get("response_deadline"), "reason": n.get("reason"),
                "source": _src(n.get("source_path"), n.get("page"))}
        if asked is None or str(cand["effective"] or "") > str(asked["effective"] or ""):
            asked = cand
    if asked is None:
        announced = [h for h in out["price_history"] if (h.get("kind") or "") != "master"]
        base = contract_price["price"] if contract_price else next(
            (h["price"] for h in out["price_history"] if (h.get("kind") or "") == "master"), None)
        if announced and base is not None and announced[-1]["price"] > base:
            asked = {"from": base, "to": announced[-1]["price"], "currency": announced[-1]["currency"],
                     "effective": announced[-1]["valid_from"], "respond_by": None, "reason": None,
                     "source": announced[-1]["source"]}
    out["asked_increase"] = asked
    if asked is None:
        out["gaps"].append("no price increase for this part found in notices or announced prices")

    since = today - timedelta(days=365)
    vol = _rows(customer_id, "SELECT sum(quantity) AS q, count(*) AS n, any_value(currency) AS currency, "
                             "any_value(unit_price / coalesce(nullif(price_unit, 0), 1)) AS paid FROM cv_purchase_order_line "
                             "WHERE nk(part) = nk(?) AND nk(supplier) = nk(?) AND order_date >= ? "
                             "AND coalesce(status, 'open') <> 'cancelled'", [part, supplier, since])
    v = vol[0] if vol else {}
    q = v.get("q") or 0
    out["annual_volume"] = {"quantity": q, "order_lines": v.get("n") or 0, "since": since.isoformat(),
                            "source": "cv_purchase_order_line (order lines of the last 12 months)"}
    if asked and q:
        out["increase_per_year"] = {"amount": round((asked["to"] - asked["from"]) * q, 2),
                                    "currency": asked.get("currency") or v.get("currency"),
                                    "basis": f"({asked['to']} - {asked['from']}) x {q:,.0f} units a year"}
    elif not q:
        out["gaps"].append("no order lines for this part and supplier in the last 12 months")
    if asked and contract_price and contract_price["price"] is not None:
        cp = contract_price["price"]
        if abs(asked["from"] - cp) > 1e-9 and (asked.get("currency") or "") == (contract_price.get("currency") or ""):
            out["arguments"] = [f"The notice starts from {asked['from']}, the contract price is {cp}: the price already "
                                f"moved above the contract before this increase ({asked['source']}; "
                                f"{contract_price['source']})."]
        if q:
            out["above_contract_per_year"] = {"amount": round((asked["to"] - cp) * q, 2),
                                              "currency": contract_price.get("currency"),
                                              "basis": f"({asked['to']} - {cp}) x {q:,.0f} units a year"}
    return out


def resolve_supplier(customer_id: str, supplier: str) -> tuple[str, list[str]]:
    """The supplier's key in the data and its names, from a key or a name as a case may carry it
    ('SUP-7', 'Nordwind Castings GmbH'). Unknown: the given value as both."""
    rows = _rows(customer_id, "SELECT supplier, name FROM cv_supplier WHERE nk(supplier) = nk(?) OR (length(nk(name)) >= 4 "
                              "AND (nk(?) LIKE '%' || nk(name) || '%' OR nk(name) LIKE '%' || nk(?) || '%'))",
                 [supplier, supplier, supplier])
    exact = [r for r in rows if _norm(r["supplier"]) == _norm(supplier)]
    pick = exact or (rows if len({_norm(r["supplier"]) for r in rows}) == 1 else [])
    if not pick:
        return supplier, [supplier]
    return pick[0]["supplier"], [r["name"] for r in pick if r.get("name")] or [supplier]


def split_parts(v) -> list[str]:
    """A case's part field may hold one part or a list ('P-1, P-2')."""
    if isinstance(v, list | tuple):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[,;|]+", str(v or "")) if x.strip()]


def notice_parts(customer_id: str, supplier: str, today: date | None = None) -> list[str]:
    """Parts with a price increase in the supplier's notices: the current ones (taking effect from a month ago, or
    still to be answered), else all."""
    today = today or date.today()
    _, names = resolve_supplier(customer_id, supplier)
    match = " OR ".join("nk(supplier) LIKE '%' || nk(?) || '%'" for _ in names)
    rows = _rows(customer_id, f"SELECT DISTINCT part_number, (dt(effective_date) >= ? OR dt(response_deadline) >= ?) AS cur "
                              f"FROM doc_supplier_notice WHERE ({match}) AND part_number IS NOT NULL "
                              f"AND num(new_value) > num(old_value)", [today - timedelta(days=30), today, *names])
    cur = sorted({r["part_number"] for r in rows if r.get("cur")})
    return cur or sorted({r["part_number"] for r in rows})


def case_parties(subject: dict) -> tuple[str | None, list[str]]:
    """Supplier and parts from a case subject, whatever keys the case was opened with."""
    sup = next((subject[k] for k in ("supplier", "supplier_id", "supplier_name") if subject.get(k)), None)
    parts = next((split_parts(subject[k]) for k in ("part", "part_number", "parts") if subject.get(k)), [])
    return sup, parts


def _norm(v) -> str:
    return re.sub(r"[^0-9a-z]", "", str(v or "").lower())


class PricePositionArgs(BaseModel):
    case_id: int | None = Field(None, description="the price case; defaults to the case of this turn")
    part: str | None = Field(None, description="only this part; by default every part the case names, or, if it names "
                                               "none, every part in the supplier's price notices")


@tool("price_position", "The negotiation brief for a price case, built from the data with a source on every line: the "
      "contract's price, clauses and notice period, the price history, the supplier's notice (asked increase, "
      "effective date, answer-by date), the annual volume and what the increase costs a year, and other suppliers' "
      "prices for the same part. Read-only. Use it before asking the decider for a mandate and before every answer "
      "to the supplier.", PricePositionArgs)
async def price_position(ctx: ToolContext, args: PricePositionArgs) -> str:
    import asyncio
    case_id = args.case_id or ctx.case_id
    if not case_id:
        raise ToolError("give case_id")
    with session() as s:
        c = s.get(Case, case_id)
        if c is None or (ctx.customer_id and c.customer_id != ctx.customer_id):
            raise ToolError(f"case {case_id} not found for this customer")
        subject, customer_id = dict(c.subject or {}), c.customer_id
    supplier, parts = case_parties(subject)
    if not supplier:
        raise ToolError("the case names no supplier; update the case's subject with the supplier first")
    parts = split_parts(args.part) if args.part else parts
    if not parts:
        parts = await asyncio.to_thread(notice_parts, customer_id, supplier)
    if not parts:
        raise ToolError("the case names no part and the supplier's notices name none; pass part")
    briefs = [await asyncio.to_thread(position, customer_id, supplier, p) for p in parts[:8]]
    if len(briefs) == 1:
        return json.dumps(briefs[0], default=str, ensure_ascii=False)
    total: dict[str, float] = {}
    for b in briefs:
        if b.get("increase_per_year"):
            cur = b["increase_per_year"]["currency"] or "?"
            total[cur] = round(total.get(cur, 0.0) + b["increase_per_year"]["amount"], 2)
    return json.dumps({"supplier": briefs[0]["supplier"], "parts": [b["part"] for b in briefs],
                       "increase_per_year_total": total, "briefs": briefs}, default=str, ensure_ascii=False)


SAVING_VERSION = 1


def saving(customer_id: str, supplier: str, part: str, resolution: str, agreed: float | None = None,
           today: date | None = None) -> dict | None:
    """What a closed price case saved a year: (asked - agreed unit price) x annual volume, in the notice's currency.
    Holding the contract keeps the price the notice started from; accepting per clause saves nothing; a negotiated
    close needs the agreed figure. None when the data names no asked increase or no volume."""
    pos = position(customer_id, supplier, part, today)
    asked, q = pos.get("asked_increase"), (pos.get("annual_volume") or {}).get("quantity") or 0
    if not asked or not q:
        return None
    if resolution == "rejected_contract_held":
        agreed = asked["from"]
    elif resolution == "accepted_per_clause":
        agreed = asked["to"]
    elif agreed is None:
        raise ValueError(f"resolution {resolution!r} needs the agreed unit price")
    return {"amount": round((asked["to"] - agreed) * q, 2), "currency": asked.get("currency"),
            "asked": asked["to"], "agreed": agreed, "from": asked["from"], "annual_quantity": q,
            "basis": f"({asked['to']} - {agreed}) x {q:,.0f} units a year", "source": asked["source"],
            "evaluator_version": SAVING_VERSION}


PRICE_CASE_TYPE = "supplier_price_increase"


def _sum_savings(found: list[dict]) -> dict | None:
    """One saving per case: one part as is; several in one currency added up (mixed currencies: the largest)."""
    if len(found) <= 1:
        return found[0] if found else None
    cur = {x["currency"] for x in found}
    if len(cur) > 1:
        return max(found, key=lambda x: x["amount"])
    return {"amount": round(sum(x["amount"] for x in found), 2), "currency": found[0]["currency"],
            "parts": [{k: x[k] for k in ("asked", "agreed", "from", "annual_quantity", "source")} for x in found],
            "basis": "; ".join(x["basis"] for x in found), "source": ", ".join(sorted({x["source"] for x in found})),
            "evaluator_version": SAVING_VERSION}


def close_saving(case, resolution: str, agreed: float | None = None) -> dict | None:
    """Called by close_case: the saving of a closed price case, scored in Langfuse as negotiation_saving.
    Other case types, invalid/duplicate closes and cases the data cannot price return None. Never raises."""
    import logging
    if getattr(case, "type", None) != PRICE_CASE_TYPE or resolution in ("invalid", "duplicate"):
        return None
    subject = dict(case.subject or {})
    try:
        if resolution == "negotiated" and agreed is None:
            from app.runtime.decisions import mandate
            agreed = (mandate(case.id) or {}).get("unit_price")  # without a stated figure: the mandate it closed under
        supplier, parts = case_parties(subject)
        if supplier and not parts:
            parts = notice_parts(case.customer_id, supplier)
        if resolution == "negotiated" and len(parts) > 1:
            from app.runtime.decisions import mandate
            parts = [p for p in parts if _norm(p) == _norm((mandate(case.id) or {}).get("part"))] or parts[:1]
        found = [x for x in (saving(case.customer_id, supplier or "", p, resolution, agreed) for p in parts) if x]
        sv = _sum_savings(found)
    except Exception:  # noqa: BLE001  a saving we cannot compute never blocks a close
        logging.getLogger("detect.negotiation").warning("no saving for case %s", case.id, exc_info=True)
        return None
    if sv is None:
        return None
    try:
        from app.runtime import tracing
        tracing.score(tracing.current_trace_id(), "negotiation_saving", sv["amount"],
                      f"{resolution}: {sv['basis']} {sv['currency']}",
                      metadata={"evaluator": "negotiation_saving", "evaluator_version": SAVING_VERSION,
                                "customer_id": case.customer_id, "case_id": case.id, "resolution": resolution,
                                "currency": sv["currency"], "source": sv["source"]})
    except Exception:  # noqa: BLE001
        pass
    return sv
