"""The benchmark's scoring and its leak guards (no model calls, invented reference items)."""
import pytest

from app.management import benchmark, experiments

TRUTH = {"name": "t", "items": [
    {"id": "A", "category": "price_above_contract", "scope": "contract", "severity": "high", "uncertain": False,
     "supplier": "SUP-0001 Alpha", "what": "secret detail one", "evidence": "e", "value_eur": 300000},
    {"id": "B", "category": "price_above_contract", "scope": "contract", "severity": "low", "uncertain": True,
     "supplier": "SUP-0002 Beta", "what": "secret detail two", "evidence": "e", "value_eur": 100000},
    {"id": "C", "category": "stock_below_safety", "scope": "operations", "severity": "medium", "uncertain": False,
     "supplier": "SUP-0003 Gamma", "what": "secret detail three", "evidence": "e"},
    {"id": "N", "category": "price_above_contract", "scope": "contract", "severity": "low", "uncertain": False,
     "supplier": "SUP-0004 Delta", "what": "checked: prices fine", "evidence": "e", "negative": True}]}
CASES = [{"title": "SUP-0001 paid too much"}, {"title": "new thing"}, {"title": "nonsense"},
         {"title": "Alpha again"}, {"title": "Beta, wrong supplier for A"}, {"title": "Delta prices"}]
RAW = {"reference": [{"id": "A", "cases": [0, 3, 4], "reason": "same"}, {"id": "B", "cases": [], "reason": "-"},
                     {"id": "C", "cases": [9], "reason": "out of range"}, {"id": "N", "cases": [5], "reason": "r"}],
       "unmatched_cases": [{"case": 1, "label": "supported_new", "reason": "r"},
                           {"case": 2, "label": "unsupported", "reason": "r"}]}


def test_recall_by_money_and_precision_checked_in_code():
    r = benchmark.score(CASES, TRUTH, RAW)
    assert (r["found"], r["recall"], r["recall_weighted"]) == (1, 0.333, 0.5)
    # C has no value: it weighs the median of the known values (the larger of the two here)
    assert r["recall_money"] == round(300000 / (300000 + 100000 + 300000), 3)
    assert r["recall_contract_scope"] == 0.5 and r["recall_certain_items"] == 0.5
    # case 4 names another supplier: the model's match is rejected by code; case 5 sits on a negative item;
    # case 1 looks new but nobody reviewed it: all three count against precision
    assert r["matches_rejected_by_code"] == 1 and r["cases_on_negatives"] == 1
    assert (r["cases_matching"], r["cases_supported_new_unreviewed"], r["cases_unsupported"]) == (2, 1, 1)
    assert r["precision"] == round(2 / 6, 3)
    assert r["by_category"] == {"price_above_contract": "1/2", "stock_below_safety": "0/1"}
    assert {m["id"] for m in r["detail"]["missed"]} == {"B", "C"}


def test_what_leaves_the_private_file_is_counts_only():
    comment = benchmark.public_comment(benchmark.score(CASES, TRUTH, RAW))
    assert "price_above_contract: 1/2" in comment
    for secret in ("secret", "Alpha", "SUP-0001", "nonsense"):
        assert secret not in comment


def test_agents_cannot_replay_the_benchmark_dataset():
    with pytest.raises(ValueError, match="reserved"):
        experiments.load_items("a1", "benchmark/acme-findings-v1", 5)
