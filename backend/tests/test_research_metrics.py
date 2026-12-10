"""Unit tests for research ranking metrics (Hit Rate@K vs Recall@K, Precision@K, MRR@K, nDCG@K, coverage)."""

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))

from metrics import evaluate_ranking  # noqa: E402


def test_single_relevant_target_retrieved_at_rank_2():
    res = evaluate_ranking(["a", "b", "c"], {"b"}, k=5)
    assert res["hit_rate"] == 1.0
    assert res["recall"] == 1.0
    assert abs(res["precision"] - 0.2) < 1e-9
    assert abs(res["mrr"] - 0.5) < 1e-9
    expected_ndcg = (1.0 / math.log2(3)) / 1.0
    assert abs(res["ndcg"] - expected_ndcg) < 1e-9


def test_multiple_targets_partial_retrieval_distinguishes_hit_rate_and_recall():
    # 1 out of 4 targets retrieved -> Hit Rate@5 = 1.0, Recall@5 = 0.25 (NOT 1.0!)
    res = evaluate_ranking(["x", "t1", "y", "z", "w"], {"t1", "t2", "t3", "t4"}, k=5)
    assert res["hit_rate"] == 1.0
    assert abs(res["recall"] - 0.25) < 1e-9
    assert abs(res["precision"] - 0.2) < 1e-9
    assert abs(res["mrr"] - 0.5) < 1e-9


def test_all_targets_retrieved_and_fewer_than_k_predictions():
    res = evaluate_ranking(["t1", "t2"], {"t1", "t2"}, k=5)
    assert res["hit_rate"] == 1.0
    assert res["recall"] == 1.0
    assert abs(res["precision"] - 0.4) < 1e-9  # 2 / 5 consistent denominator K=5
    assert res["mrr"] == 1.0
    assert abs(res["ndcg"] - 1.0) < 1e-9


def test_duplicate_predictions_cannot_inflate_metrics():
    res = evaluate_ranking(["t1", "t1", "t1", "t2"], {"t1", "t2"}, k=5)
    assert res["recall"] == 1.0
    assert abs(res["precision"] - 0.4) < 1e-9  # only 2 unique hits, not 4!
    assert res["mrr"] == 1.0


def test_empty_targets_and_empty_predictions_and_no_correct():
    empty_t = evaluate_ranking(["a", "b"], set(), k=5)
    assert empty_t["hit_rate"] == 0.0 and empty_t["recall"] == 0.0 and empty_t["query_coverage"] == 1.0

    empty_p = evaluate_ranking([], {"t1"}, k=5, candidate_universe={"t1", "t2"})
    assert empty_p["hit_rate"] == 0.0 and empty_p["recall"] == 0.0 and empty_p["query_coverage"] == 0.0
    assert empty_p["target_candidate_coverage"] == 1.0

    miss = evaluate_ranking(["a", "b", "c"], {"t1", "t2"}, k=5, candidate_universe={"a", "b", "c", "t1"})
    assert miss["hit_rate"] == 0.0 and miss["recall"] == 0.0 and miss["mrr"] == 0.0 and miss["ndcg"] == 0.0
    assert abs(miss["target_candidate_coverage"] - 0.5) < 1e-9
