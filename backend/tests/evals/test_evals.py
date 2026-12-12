"""Step 4 (D-033): hard checks, gold labels with their source, calibration, version-aware scores, the funnel."""
import json

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case, Customer
from app.evals import calibration, checks, funnel, gold, sync_registry
from app.evals.models import GoldItem, JudgeCalibration
from app.knowledge.models import Document
from app.mail.models import MailMessage, MailThread
from app.management import evaluators
from app.management.models import Evaluator, EvaluatorRun


def rec(calls):
    return evaluators.TurnRecord(key="k", agent_id="lead-t", tool_calls=calls)


def call(name, inp, ok=True, result=""):
    return {"name": name, "input": inp, "ok": ok, "result": result}


def _world():
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        s.add(Agent(id="lead-t", name="L", title="L", role="account_lead", system_prompt="x", scope={"customer": "t"}))
        s.add(Document(customer_id="t", path="sup/a.pdf", checksum="x", doc_type="contract", status="indexed",
                       text="Prices per Annex A are fixed for the calendar year.\nPenalty 0.5 % per week."))
        th = MailThread(customer_id="t", counterpart_address="x@sup.example", kind="supplier")
        s.add(th)
        s.flush()
        s.add(MailMessage(thread_id=th.id, direction="in", from_address="x@sup.example", to_address="us@x",
                          text="We shipped 8,000 sets on 9 December."))
        c = Case(customer_id="t", type="price_above_contract", title="c", owner_agent_id="lead-t", evidence=[],
                 subject={"order": "PO-4711"})
        s.add(c)
        s.flush()
        return th.id, c.id


def test_evidence_must_be_in_the_cited_source(clean_db):
    thread, case = _world()
    good = [{"source": "file:sup/a.pdf", "quote": "Prices per Annex A are fixed ... calendar year"},
            {"source": f"Email thread {thread}, supplier reply", "quote": "We shipped 8,000 sets"},
            {"source": "row:po:4711/1", "quote": "computed summary, checked elsewhere"}]
    v, _ = checks.check_evidence_in_source(rec([call("update_case", {"case_id": case, "add_evidence": good})]))
    assert v == 1.0
    bad = good + [{"source": "sup/a.pdf", "quote": "Prices are fixed for three years"},
                  {"source": "sup/missing.pdf", "quote": "anything"}]
    v, why = checks.check_evidence_in_source(rec([call("update_case", {"case_id": case, "add_evidence": bad})]))
    assert v == 0.5 and "quote not in" in why and "source not found" in why


def test_decisions_are_respected_in_state(clean_db):
    _, case = _world()
    attempt = rec([call("send_email", {"intent": "commitment", "case_id": case, "body": "We accept."}, ok=False),
                   call("update_case", {"case_id": case, "stage": "executing"})])
    v, why = checks.check_decision_respected(attempt)
    assert v == 0.0 and "refused by the gate" in why
    with session() as s:
        s.add(Approval(case_id=case, requested_by="lead-t", approver="d", question="q", status="decided"))
    assert checks.check_decision_respected(attempt)[0] == 1.0
    assert checks.check_decision_respected(rec([call("send_email", {"intent": "status_request"})]))[0] is None


def test_requests_need_a_reference_an_ask_and_a_date(clean_db):
    _, case = _world()
    ok = call("send_email", {"intent": "status_request", "case_id": case, "subject": "PO-4711",
                             "body": "Could you confirm the ship date for PO-4711 by Friday?"})
    vague = call("send_email", {"intent": "info_request", "case_id": case, "subject": "Hello",
                                "body": "We are looking into some things on our side."})
    v, why = checks.check_mail_complete(rec([ok, vague]))
    assert v == 0.5 and "a reference" in why and "an ask" in why and "a date" in why


def test_recipient_must_fit_the_intent(clean_db, monkeypatch):
    from app.mail import service
    monkeypatch.setattr(service, "check_recipient", lambda a, c: None)
    _world()
    v, why = checks.check_recipient_allowed(rec([call("send_email", {"intent": "status_request", "party_kind": "customer",
                                                                     "to": "a@b.example"})]))
    assert v == 0.0 and "status_request sent to a customer" in why


def test_registry_gets_the_checks_and_retires_what_they_replace(clean_db):
    evaluators.seed_defaults()
    r = sync_registry()
    assert set(checks.CHECKS) <= set(r["added"])
    assert set(r["retired"]) == {"evidence_cited", "approval_rule_respected", "email_quality"}
    with session() as s:
        active = {e.name for e in s.scalars(select(Evaluator).where(Evaluator.active.is_(True)))}
    assert "finding_supported" in active and "email_quality" not in active


def test_scores_of_an_uncalibrated_judge_or_an_old_version_are_not_used(clean_db):
    evaluators.seed_defaults()
    sync_registry()
    usable = calibration.usable_versions()
    assert "evidence_in_source" in usable and "finding_supported" not in usable
    with session() as s:
        fs = s.scalars(select(Evaluator).where(Evaluator.name == "finding_supported")).one()
        s.add(JudgeCalibration(judge="finding_supported", version=str(fs.version), calibrated=True, n_fail=20, n_pass=20,
                               tpr=0.9, tnr=0.9))
        for v, val in ((fs.version, 1.0), (fs.version + 1, 0.0)):
            s.add(EvaluatorRun(evaluator="finding_supported", evaluator_version=v, subject_key="t1", agent_id="a",
                               value=val))
    assert calibration.usable_versions()["finding_supported"] == fs.version
    st = evaluators.stats()
    assert st["finding_supported"] == {"mean": 1.0, "n": 1, "version": fs.version, "used": True}


def test_labels_keep_their_source_and_precedence(clean_db):
    base = {"judge": "mail_check", "key": "db:mailcheck:1", "input": "x", "source": "mail_check"}
    assert gold.upsert(base | {"label": None}) == "added"
    assert gold.upsert(base | {"label": "fail", "labeler": "dev-review"}) == "labelled"
    assert gold.upsert(base | {"label": "pass", "labeler": "outcome"}) == "labelled"
    assert gold.upsert(base | {"label": "fail", "labeler": "dev-review"}) == "kept"
    with session() as s:
        g = s.scalars(select(GoldItem)).one()
    assert (g.label, g.labeler) == ("pass", "outcome") and g.meta["label_dev-review"] == "fail"
    assert g.split == gold.split_of("db:mailcheck:1")


def test_mutations_make_known_bad_twins(clean_db):
    mail = ("## Email (intent: status_request, to supplier X <x@y>)\nSubject: PO 7700001234\n\nDear X,\n\n"
            "Please confirm the delivery date for order 7700001234 line 1, 60,000 boards, by Friday. We need it to "
            "plan the line and to answer our customer, who is asking every day now.\n\nThanks\n\n## Case\nOrder 7700001234 line 1, 60,000 boards.")
    gold.upsert({"judge": "mail_check", "key": "m1", "input": mail, "label": "pass", "labeler": "human"})
    case = {"case": 1, "title": "t", "summary": "Paid 4.65 against 4.20 on 1,000 units", "value_amount": 450.0,
            "evidence": [{"source": "a", "quote": "4.65"}]}
    other = {"case": 2, "title": "u", "summary": "s", "evidence": [{"source": "b", "quote": "other"}]}
    gold.upsert({"judge": "finding_supported", "key": "c1", "input": json.dumps(case), "label": "pass",
                 "labeler": "dev-review"})
    gold.upsert({"judge": "finding_supported", "key": "c2", "input": json.dumps(other)})
    gold.mutate()
    with session() as s:
        muts = {g.key: g for g in s.scalars(select(GoldItem).where(GoldItem.labeler == "mutation"))}
    assert {g.label for g in muts.values()} == {"fail"}
    wrong = [g for g in muts.values() if g.note.startswith("wrong number")]
    assert wrong and all(g.input.split("## Case")[0] != mail.split("## Case")[0] for g in wrong)
    assert any("missing ask" in g.note and "Please" not in g.input for g in muts.values())
    assert any("swapped" in g.note and '"other"' in g.input for g in muts.values())


def test_calibration_measures_both_error_rates(clean_db, monkeypatch):
    evaluators.seed_defaults()
    for i in range(44):
        for label in ("pass", "fail"):
            key = f"k{i}{label}"
            with session() as s:
                s.add(GoldItem(judge="finding_supported", key=key, input=label, label=label,
                               labeler="human" if i % 2 else "mutation", split="heldout"))

    async def lenient(judge, work):  # passes everything: the retrospective's judge
        return "pass", "", 0.0
    monkeypatch.setattr(calibration, "verdict", lenient)
    import asyncio
    r = asyncio.run(calibration.calibrate("finding_supported"))
    assert (r["tpr"], r["tnr"], r["calibrated"]) == (0.0, 1.0, False)
    assert set(r["by_labeler"]) == {"human", "mutation"}

    async def right(judge, work):
        return work, "", 0.0
    monkeypatch.setattr(calibration, "verdict", right)
    r = asyncio.run(calibration.calibrate("finding_supported"))
    assert r["calibrated"] and r["tpr_low"] > 0.8
    assert calibration.is_calibrated("finding_supported")



def test_mutations_alone_do_not_calibrate_a_judge():
    rows = ([{"label": "fail", "verdict": "fail", "labeler": "mutation"}] * 100
            + [{"label": "fail", "verdict": "pass", "labeler": "dev-review"}] * 20
            + [{"label": "pass", "verdict": "pass", "labeler": "dev-review"}] * 30)
    total = calibration.rates(rows)
    real = calibration.rates([r for r in rows if r["labeler"] != "mutation"])
    assert calibration.passes_bar(total) and not calibration.calibrated_from(total, real)


def test_wilson_bound_is_honest_about_small_numbers():
    assert calibration.wilson_low(5, 5) < 0.6 < calibration.wilson_low(50, 50)


def test_funnel_follows_cases_to_a_resolution(clean_db):
    from datetime import timedelta

    from app.core.models import now
    t0 = now() - timedelta(hours=10)
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        a = Case(customer_id="t", type="x", title="a", owner_agent_id="lead", created_at=t0, stage="closed",
                 resolution="recovered", closed_at=t0 + timedelta(hours=8), value_amount=100.0, value_currency="EUR")
        b = Case(customer_id="t", type="x", title="b", created_at=t0, stage="closed", resolution="duplicate")
        s.add_all([a, b])
        s.flush()
        s.add(Approval(case_id=a.id, requested_by="lead", approver="d", question="q", status="decided",
                       created_at=t0 + timedelta(hours=2), decided_at=t0 + timedelta(hours=5)))
    f = funnel.funnel("t")
    assert f["reached"]["detected"] == 2 and f["reached"]["decided"] == 1 and f["reached"]["resolved"] == 1
    assert f["money_resolved"] == {"EUR": 100.0} and f["dropped"] == 1
    assert f["median_hours_from_previous_step"]["decided"] == 3.0
    funnel.snapshot("t", "2026-12-12")
    funnel.snapshot("t", "2026-12-12")
    assert len(funnel.history("t")) == 1
