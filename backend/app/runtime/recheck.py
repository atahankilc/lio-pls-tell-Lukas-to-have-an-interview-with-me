"""After the mail checker changes, wake the owners whose last mail on a case it stopped (main session).

A stopped mail is not stored anywhere but in the case and the checker's event. When the checker's version changes,
the reason may no longer hold, so the owner gets one wake per case and version to decide whether to try again."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Case, Event, now

WINDOW = timedelta(hours=24)


def wake_stopped(version: str | None = None) -> list[int]:
    """Cases whose latest check (last 24 h) failed under another checker version, owner woken once per version."""
    from app.runtime import messaging
    from app.runtime.autonomy import CHECKER_VERSION
    version = version or CHECKER_VERSION
    with session() as s:
        evs = list(s.scalars(select(Event).where(Event.type.in_(("mail.checked", "mail.recheck_woke")),
                                                 Event.ts >= now() - WINDOW).order_by(Event.ts)))
    latest, woken = {}, set()
    for e in evs:
        cid = (e.payload or {}).get("case_id")
        if cid is None:
            continue
        if e.type == "mail.recheck_woke":
            woken.add((int(cid), e.payload.get("checker_version")))
        else:
            latest[int(cid)] = e.payload
    out = []
    for cid, p in latest.items():
        if p.get("verdict") == "pass" or p.get("checker_version") == version or (cid, version) in woken:
            continue
        with session() as s:
            c = s.get(Case, cid)
            if c is None or c.stage == "closed" or not c.owner_agent_id:
                continue
            owner, customer_id = c.owner_agent_id, c.customer_id
        messaging.send_message(
            "system", owner,
            f"The mail checker changed ({p.get('checker_version') or 'earlier'} -> {version}) since it stopped your "
            f"last mail on case #{cid} (\"{str(p.get('reasons') or '')[:300]}\"). If that mail is still needed, try "
            "it once more; if it is stopped again for the same reason, that reason stands.",
            kind="wake", meta={"case_id": cid})
        events.emit("mail.recheck_woke", agent_id=owner, customer_id=customer_id, case_id=cid,
                    checker_version=version)
        out.append(cid)
    return out
