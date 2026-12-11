"""
Shared Ranking & Retrieval Evaluation Metrics for Impact Grid Research (v6.0.0)
Explicitly separates Hit Rate@K from Recall@K, deduplicates ranked candidates,
handles empty targets / fewer-than-K predictions consistently, and tracks
both query prediction coverage and target candidate-universe reachability.
"""

from __future__ import annotations

import math
from typing import Iterable


def dedup_ranked(ranked: Iterable[str]) -> list[str]:
    """Deduplicate ranked predictions while preserving first-seen order."""
    seen: set[str] = set()
    out: list[str] = []
    for item in ranked:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def evaluate_ranking(
    ranked: Iterable[str],
    targets: set[str],
    k: int = 5,
    candidate_universe: set[str] | None = None,
) -> dict[str, float | None]:
    """
    Compute ranking metrics at cutoff K for a single query.
    - Hit Rate@K: 1.0 if at least 1 relevant target is in top-K, else 0.0
    - Recall@K: |top_K ∩ targets| / |targets|
    - Precision@K: |top_K ∩ targets| / K (consistent denominator K even when |top_K| < K)
    - MRR@K: reciprocal rank of first relevant target in top-K
    - nDCG@K: normalized discounted cumulative gain at K
    - query_coverage: 1.0 if model returned >= 1 candidate, else 0.0
    - target_candidate_coverage: |targets ∩ candidate_universe| / |targets|
    """
    deduped = dedup_ranked(ranked)
    top = deduped[:k] if k > 0 else []
    query_cov = 1.0 if len(top) > 0 else 0.0

    if not targets or k <= 0:
        return {
            "hit_rate": 0.0,
            "recall": 0.0,
            "precision": 0.0,
            "mrr": 0.0,
            "ndcg": 0.0,
            "query_coverage": query_cov,
            "target_candidate_coverage": 0.0 if candidate_universe is not None else None,
        }

    hits = [1.0 if c in targets else 0.0 for c in top]
    hit_count = sum(hits)
    hit_rate = 1.0 if hit_count > 0 else 0.0
    recall = hit_count / len(targets)
    precision = hit_count / k
    mrr = next((1.0 / (i + 1) for i, h in enumerate(hits) if h > 0), 0.0)
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(targets))))
    ndcg = (dcg / idcg) if idcg > 0 else 0.0

    target_cov = (
        len(targets & candidate_universe) / len(targets)
        if candidate_universe is not None
        else None
    )

    return {
        "hit_rate": hit_rate,
        "recall": recall,
        "precision": precision,
        "mrr": mrr,
        "ndcg": ndcg,
        "query_coverage": query_cov,
        "target_candidate_coverage": target_cov,
    }
