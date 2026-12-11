"""The benchmark's scoring and its leak guards (no model calls, invented reference items)."""
import pytest

from app.management import benchmark, experiments

TRUTH = {"name": "t", "items": [
    {"id": "A", "category": "price_above_contract", "scope": "contract", "severity": "high", "uncertain": False,
     "supplier": "Supplier One", "what": "secret detail one", "evidence": "e"},
    {"id": "B", "category": "price_above_contract", "scope": "contract", "severity": "low", "uncertain": True,
     "supplier": "Supplier Two", "what": "secret detail two", "evidence": "e"},
    {"id": "C", "category": "stock_below_safety", "scope": "operations", "severity": "medium", "uncertain": False,
     "supplier": "Supplier Three", "what": "secret detail three", "evidence": "e"}]}
CASES = [{"title": "one"}, {"title": "new thing"}, {"title": "nonsense"}, {"title": "one again"}]
RAW = {"reference": [{"id": "A", "cases": [0, 3], "reason": "same"}, {"id": "B", "cases": [], "reason": "-"},
                     {"id": "C", "cases": [9], "reason": "out of range"}],
       "unmatched_cases": [{"case": 1, "label": "supported_new", "reason": "r"},
                           {"case": 2, "label": "unsupported", "reason": "r"}]}


def test_recall_precision_and_categories():
    r = benchmark.score(CASES, TRUTH, RAW)
    assert (r["found"], r["recall"], r["recall_weighted"]) == (1, 0.333, 0.5)
    assert r["recall_contract_scope"] == 0.5 and r["recall_certain_items"] == 0.5
    assert (r["cases_matching"], r["cases_supported_new"], r["cases_unsupported"], r["precision"]) == (2, 1, 1, 0.75)
    assert r["by_category"] == {"price_above_contract": "1/2", "stock_below_safety": "0/1"}
    assert {m["id"] for m in r["detail"]["missed"]} == {"B", "C"}


def test_what_leaves_the_private_file_is_counts_only():
    comment = benchmark.public_comment(benchmark.score(CASES, TRUTH, RAW))
    assert "price_above_contract: 1/2" in comment
    for secret in ("secret", "Supplier", "one again", "nonsense"):
        assert secret not in comment


def test_agents_cannot_replay_the_benchmark_dataset():
    with pytest.raises(ValueError, match="reserved"):
        experiments.load_items("a1", "benchmark/acme-findings-v1", 5)
