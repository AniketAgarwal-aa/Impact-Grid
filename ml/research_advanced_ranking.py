"""
Advanced Co-Change Graph & Learned Ranking Research Study (v6.1-research)
Evaluates on the frozen 387-commit / 4-repo benchmark using strict chronological
train (55%) / validation (15%) / untouched test (30%) splits:
  - Exponential vs Hyperbolic temporal decay (tau selected on validation only)
  - Personalized PageRank & Adamic-Adar on the historical co-change graph
  - Learned LogisticRegression & HistGradientBoosting rankers vs deterministic baselines
"""

import csv
import hashlib
import json
import math
import sys
import time
from pathlib import Path

import networkx as nx
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from metrics import evaluate_ranking  # noqa: E402

FROZEN_CSV = ROOT / "ml" / "datasets" / "processed" / "multi_repo_cochange_observed.csv"
MANIFEST = ROOT / "ml" / "datasets" / "manifest.json"
OUT_REPORT = ROOT / "ml" / "advanced_ranking_report.json"


def _load_frozen_rows() -> tuple[list[dict], str]:
    sha = hashlib.sha256(FROZEN_CSV.read_bytes()).hexdigest()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    expected = next(
        (d["sha256"] for d in manifest["datasets"] if d["name"] == "multi_repo_cochange_observed"),
        None,
    )
    if expected and sha != expected:
        raise RuntimeError(f"Frozen CSV SHA mismatch: {sha} != {expected}")
    rows = []
    with FROZEN_CSV.open("r", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["commit_index"] = int(r["commit_index"])
            r["timestamp"] = int(r["timestamp"])
            r["files"] = json.loads(r["files_json"])
            rows.append(r)
    return rows, sha


def _module_dir(path: str) -> str:
    parts = Path(path).parts
    return "/".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else "")


def _build_stats(rows: list[dict], decay_fn: str = "exp", tau: float = 30.0):
    max_ts = max(r["timestamp"] for r in rows)
    freq: dict[str, int] = {}
    co: dict[str, dict[str, float]] = {}
    co_dec: dict[str, dict[str, float]] = {}
    mod_files: dict[str, dict[str, int]] = {}
    g = nx.Graph()

    for r in rows:
        flist = r["files"]
        age_days = max(0.0, (max_ts - r["timestamp"]) / 86400.0)
        w = math.exp(-age_days / tau) if decay_fn == "exp" else 1.0 / (1.0 + age_days / tau)
        for a in flist:
            freq[a] = freq.get(a, 0) + 1
            mdir = _module_dir(a)
            mod_files.setdefault(mdir, {})
            mod_files[mdir][a] = mod_files[mdir].get(a, 0) + 1
            co.setdefault(a, {})
            co_dec.setdefault(a, {})
            g.add_node(a)
            for b in flist:
                if a != b:
                    co[a][b] = co[a].get(b, 0.0) + 1.0
                    co_dec[a][b] = co_dec[a].get(b, 0.0) + w
                    prev_w = g[a][b]["weight"] if g.has_edge(a, b) else 0.0
                    g.add_edge(a, b, weight=prev_w + w)
    return freq, co, co_dec, mod_files, g


def _pair_features(seed: str, cand: str, freq: dict, co: dict, co_dec: dict, g: nx.Graph) -> list[float]:
    f_seed = freq.get(seed, 0)
    f_cand = freq.get(cand, 0)
    c_raw = co.get(seed, {}).get(cand, 0.0)
    c_dec = co_dec.get(seed, {}).get(cand, 0.0)
    jacc = c_raw / max(1.0, f_seed + f_cand - c_raw)
    same_mod = 1.0 if _module_dir(seed) == _module_dir(cand) else 0.0
    common = 0.0
    if seed in g and cand in g:
        for nb in set(g.neighbors(seed)) & set(g.neighbors(cand)):
            deg = g.degree(nb)
            if deg > 1:
                common += 1.0 / math.log(deg)
    return [c_raw, c_dec, jacc, common, same_mod, float(f_cand)]


def run_study() -> dict:
    t0 = time.perf_counter()
    rows, sha = _load_frozen_rows()
    by_repo: dict[str, list[dict]] = {}
    for r in rows:
        by_repo.setdefault(r["repo"], []).append(r)

    # 1. Validation-only decay ablation (exp vs hyperbolic across tau)
    decay_val_results = {}
    best_decay = ("exp", 30.0)
    best_val_mrr = -1.0

    for decay_fn in ("exp", "hyperbolic"):
        for tau in (7.0, 14.0, 30.0, 60.0):
            mrrs = []
            for rname, r_rows in by_repo.items():
                r_rows = sorted(r_rows, key=lambda x: x["commit_index"])
                n_tr = int(len(r_rows) * 0.55)
                n_val = int(len(r_rows) * 0.70)
                tr, val = r_rows[:n_tr], r_rows[n_tr:n_val]
                if not tr or not val:
                    continue
                freq, co, co_dec, mod_files, _ = _build_stats(tr, decay_fn=decay_fn, tau=tau)
                univ = set(freq.keys())
                for c in val:
                    if len(c["files"]) < 2:
                        continue
                    q_mrrs = []
                    for seed in c["files"]:
                        ranked = [k for k, _ in sorted(co_dec.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:10]
                        ev = evaluate_ranking(ranked, set(c["files"]) - {seed}, k=5, candidate_universe=univ)
                        q_mrrs.append(float(ev["mrr"]))
                    mrrs.append(float(np.mean(q_mrrs)))
            mean_mrr = round(float(np.mean(mrrs)), 4) if mrrs else 0.0
            decay_val_results[f"{decay_fn}_tau_{int(tau)}"] = mean_mrr
            if mean_mrr > best_val_mrr:
                best_val_mrr = mean_mrr
                best_decay = (decay_fn, tau)

    # 2. Build supervised training pairs on train (55%) -> val (15%) with negative sampling
    X_train, y_train = [], []
    rng = np.random.default_rng(42)
    for rname, r_rows in by_repo.items():
        r_rows = sorted(r_rows, key=lambda x: x["commit_index"])
        n_tr = int(len(r_rows) * 0.55)
        n_val = int(len(r_rows) * 0.70)
        tr, val = r_rows[:n_tr], r_rows[n_tr:n_val]
        if not tr or not val:
            continue
        freq, co, co_dec, _, g = _build_stats(tr, decay_fn=best_decay[0], tau=best_decay[1])
        all_files = sorted(freq.keys())
        for c in val:
            flist = c["files"]
            if len(flist) < 2:
                continue
            fset = set(flist)
            for seed in flist[:4]:
                pos = [f for f in flist if f != seed and f in freq]
                cands = list(co.get(seed, {}).keys())[:15]
                neg = [f for f in cands if f not in fset]
                if len(neg) < 5 and len(all_files) > 5:
                    neg.extend([f for f in rng.choice(all_files, size=min(8, len(all_files)), replace=False) if f not in fset])
                for p in pos[:5]:
                    X_train.append(_pair_features(seed, p, freq, co, co_dec, g))
                    y_train.append(1)
                for n in neg[:5]:
                    X_train.append(_pair_features(seed, n, freq, co, co_dec, g))
                    y_train.append(0)

    lr_model = LogisticRegression(max_iter=500, random_state=42)
    hgb_model = HistGradientBoostingClassifier(max_iter=80, max_depth=4, random_state=42)
    X_arr = np.array(X_train, dtype=float)
    y_arr = np.array(y_train, dtype=int)
    lr_model.fit(X_arr, y_arr)
    hgb_model.fit(X_arr, y_arr)

    # 3. Evaluate all methods on untouched final 30% test split (matching original 118 test commits)
    methods = (
        "popularity",
        "temporal_cochange",
        "hybrid_temporal_popularity",
        "personalized_pagerank",
        "adamic_adar",
        "learned_logistic_ranker",
        "learned_histgb_ranker",
    )
    scores: dict[str, dict[str, list[float]]] = {
        m: {"hr1": [], "hr5": [], "r5": [], "p5": [], "mrr5": [], "ndcg5": [], "qcov": []}
        for m in methods
    }

    for rname, r_rows in by_repo.items():
        r_rows = sorted(r_rows, key=lambda x: x["commit_index"])
        n_test_start = int(len(r_rows) * 0.70)
        hist_rows, test_rows = r_rows[:n_test_start], r_rows[n_test_start:]
        if not hist_rows or not test_rows:
            continue
        freq, co, co_dec, mod_files, g = _build_stats(hist_rows, decay_fn=best_decay[0], tau=best_decay[1])
        univ = set(freq.keys())
        pop_ranked = [k for k, _ in sorted(freq.items(), key=lambda x: x[1], reverse=True)]

        for c in test_rows:
            flist = c["files"]
            if len(flist) < 2:
                continue
            per_c = {m: {k: [] for k in scores[m]} for m in methods}
            for seed in flist:
                targets = set(flist) - {seed}
                c_pop = [x for x in pop_ranked if x != seed][:10]
                c_temp = [k for k, _ in sorted(co_dec.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:10]
                c_mod = [k for k, _ in sorted(mod_files.get(_module_dir(seed), {}).items(), key=lambda x: x[1], reverse=True) if k != seed][:10]

                c_htp = list(c_temp)
                for cand in [*c_mod, *c_pop]:
                    if cand not in c_htp:
                        c_htp.append(cand)
                    if len(c_htp) >= 10:
                        break

                # Personalized PageRank on co-change graph
                if seed in g and g.degree(seed) > 0:
                    try:
                        ppr = nx.pagerank(g, alpha=0.85, personalization={seed: 1.0}, max_iter=200, tol=1e-4)
                        c_ppr = [k for k, _ in sorted(ppr.items(), key=lambda x: x[1], reverse=True) if k != seed][:10]
                    except nx.PowerIterationFailedConvergence:
                        c_ppr = []
                else:
                    c_ppr = []

                # Adamic-Adar + temporal tiebreak over 2-hop neighbors
                aa_scores: dict[str, float] = {}
                if seed in g:
                    for nb in g.neighbors(seed):
                        aa_scores[nb] = aa_scores.get(nb, 0.0) + co_dec.get(seed, {}).get(nb, 0.0)
                        for nb2 in g.neighbors(nb):
                            if nb2 != seed:
                                deg = max(2, g.degree(nb))
                                aa_scores[nb2] = aa_scores.get(nb2, 0.0) + 1.0 / math.log(deg)
                c_aa = [k for k, _ in sorted(aa_scores.items(), key=lambda x: x[1], reverse=True)][:10]

                # Candidate pool for learned rankers (same pool as htp top-25 for fair reranking)
                pool = list(dict.fromkeys([*c_temp, *c_mod, *c_pop[:15]]))[:25]
                if pool:
                    feats = np.array([_pair_features(seed, cand, freq, co, co_dec, g) for cand in pool], dtype=float)
                    lr_probs = lr_model.predict_proba(feats)[:, 1]
                    hgb_probs = hgb_model.predict_proba(feats)[:, 1]
                    c_lr = [pool[i] for i in np.argsort(-lr_probs)[:10]]
                    c_hgb = [pool[i] for i in np.argsort(-hgb_probs)[:10]]
                else:
                    c_lr, c_hgb = [], []

                for m_name, ranked in (
                    ("popularity", c_pop),
                    ("temporal_cochange", c_temp),
                    ("hybrid_temporal_popularity", c_htp),
                    ("personalized_pagerank", c_ppr),
                    ("adamic_adar", c_aa),
                    ("learned_logistic_ranker", c_lr),
                    ("learned_histgb_ranker", c_hgb),
                ):
                    e1 = evaluate_ranking(ranked, targets, k=1, candidate_universe=univ)
                    e5 = evaluate_ranking(ranked, targets, k=5, candidate_universe=univ)
                    per_c[m_name]["hr1"].append(float(e1["hit_rate"]))
                    per_c[m_name]["hr5"].append(float(e5["hit_rate"]))
                    per_c[m_name]["r5"].append(float(e5["recall"]))
                    per_c[m_name]["p5"].append(float(e5["precision"]))
                    per_c[m_name]["mrr5"].append(float(e5["mrr"]))
                    per_c[m_name]["ndcg5"].append(float(e5["ndcg"]))
                    per_c[m_name]["qcov"].append(float(e5["query_coverage"]))

            for m_name in methods:
                for k, vals in per_c[m_name].items():
                    scores[m_name][k].append(float(np.mean(vals)))

    summary = {}
    for m_name in methods:
        d = scores[m_name]
        summary[m_name] = {
            "test_commits": len(d["r5"]),
            "hit_rate_at_1": round(float(np.mean(d["hr1"])), 4),
            "hit_rate_at_5": round(float(np.mean(d["hr5"])), 4),
            "recall_at_5": round(float(np.mean(d["r5"])), 4),
            "precision_at_5": round(float(np.mean(d["p5"])), 4),
            "mrr_at_5": round(float(np.mean(d["mrr5"])), 4),
            "ndcg_at_5": round(float(np.mean(d["ndcg5"])), 4),
            "query_coverage": round(float(np.mean(d["qcov"])), 4),
        }

    report = {
        "study": "advanced_graph_decay_and_learned_ranking",
        "frozen_dataset_sha256": sha,
        "validation_decay_selection": {
            "selected": {"decay_fn": best_decay[0], "tau_days": best_decay[1], "val_mrr_at_5": best_val_mrr},
            "all_validation_mrr5": decay_val_results,
        },
        "supervised_training_samples": int(len(y_arr)),
        "test_results": summary,
        "runtime_seconds": round(time.perf_counter() - t0, 3),
    }
    OUT_REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_study(), indent=2))
