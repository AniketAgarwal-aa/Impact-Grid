"""
Multi-Repository Co-Change & Test-Impact Benchmark + Evaluation (v6.0.0)
Uses blobless shallow git metadata (--filter=blob:none --no-checkout --no-merges)
from legally permissive MIT/BSD repositories (zero third-party source redistribution).

Fixes the prior Hit-Rate-vs-Recall metric bug by using ml/metrics.py,
evaluates all files per test commit (commit-macro-averaged to avoid first-file &
large-commit bias), excludes lockfiles/generated files, and compares:
Popularity, Raw Co-Change, Jaccard Co-Change, Temporal Co-Change,
Module Proximity (ablation), and Hybrid Normalized Co-Change + Module Fallback.
"""

import argparse
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
from metrics import evaluate_ranking  # noqa: E402

OUT_CSV = ROOT / "ml" / "datasets" / "processed" / "multi_repo_cochange_observed.csv"
OUT_REPORT = ROOT / "ml" / "cochange_multi_repo_report.json"

REPOS = [
    {"name": "Impact-Grid", "url": str(ROOT), "license": "MIT", "depth": 120},
    {"name": "pallets/click", "url": "https://github.com/pallets/click.git", "license": "BSD-3-Clause", "depth": 250},
    {"name": "fastapi/fastapi", "url": "https://github.com/fastapi/fastapi.git", "license": "MIT", "depth": 250},
    {"name": "encode/httpx", "url": "https://github.com/encode/httpx.git", "license": "BSD-3-Clause", "depth": 250},
]

_IGNORED_FILENAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock"}
_IGNORED_PREFIXES = ("ml/datasets/processed/", "dist/", "node_modules/")


def _is_test_file(path: str) -> bool:
    p = path.lower()
    return "/test" in p or "tests/" in p or p.startswith("e2e/") or ".test." in p or "test_" in Path(p).name


def _is_ignored(path: str) -> bool:
    name = Path(path).name
    if name in _IGNORED_FILENAMES or path.endswith(".min.js"):
        return True
    return any(path.startswith(pref) for pref in _IGNORED_PREFIXES)


def _module_dir(path: str) -> str:
    parts = Path(path).parts
    return "/".join(parts[:2]) if len(parts) >= 2 else parts[0]


def _extract_repo_commits(repo_cfg: dict) -> tuple[list[dict], str]:
    tmp_dir = tempfile.mkdtemp(prefix="ig_cochange_")
    try:
        if repo_cfg["name"] == "Impact-Grid":
            repo_dir = Path(repo_cfg["url"])
        else:
            repo_dir = Path(tmp_dir) / "repo"
            subprocess.run(
                ["git", "clone", "--filter=blob:none", "--no-checkout", f"--depth={repo_cfg['depth']}", repo_cfg["url"], str(repo_dir)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_dir, text=True).strip()
        raw = subprocess.check_output(
            ["git", "log", "--no-merges", "--reverse", "--name-only", "--pretty=format:COMMIT:%H|%ct", f"-n{repo_cfg['depth']}"],
            cwd=repo_dir,
            text=True,
            errors="ignore",
        )
        commits: list[dict] = []
        cur: dict | None = None
        for line in raw.splitlines():
            if line.startswith("COMMIT:"):
                if cur and 2 <= len(cur["files"]) <= 30:
                    commits.append(cur)
                parts = line[7:].split("|", 1)
                cur = {
                    "repo": repo_cfg["name"],
                    "license": repo_cfg["license"],
                    "sha": parts[0],
                    "timestamp": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0,
                    "files": [],
                }
            elif line.strip() and cur is not None:
                f = line.strip()
                if not _is_ignored(f):
                    cur["files"].append(f)
        if cur and 2 <= len(cur["files"]) <= 30:
            commits.append(cur)
        return commits, head_sha
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _bootstrap_ci(vals: list[float], seed: int = 42) -> list[float]:
    if not vals:
        return [0.0, 0.0]
    rng = np.random.default_rng(seed)
    arr = np.array(vals, dtype=float)
    means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(500)]
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def _load_expected_sha256() -> str | None:
    manifest_path = ROOT / "ml" / "datasets" / "manifest.json"
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest.get("datasets", []):
        if entry.get("name") == "multi_repo_cochange_observed":
            return entry.get("sha256")
    return None


def run(mode: str = "reproduce") -> dict:
    all_rows: list[dict] = []
    repo_meta: list[dict] = []

    if mode == "reproduce":
        if not OUT_CSV.exists():
            raise RuntimeError(f"Frozen dataset missing: {OUT_CSV}. Run with --mode update to acquire.")
        sha256 = hashlib.sha256(OUT_CSV.read_bytes()).hexdigest()
        expected = _load_expected_sha256()
        if expected and sha256 != expected:
            raise RuntimeError(
                f"Frozen dataset SHA-256 mismatch: got {sha256}, expected {expected}. "
                "Do not silently overwrite frozen benchmark data."
            )
        with OUT_CSV.open("r", newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                row["commit_index"] = int(row["commit_index"])
                row["timestamp"] = int(row["timestamp"])
                row["files_count"] = int(row["files_count"])
                row["test_files_count"] = int(row["test_files_count"])
                all_rows.append(row)
        repos_seen: dict[str, dict] = {}
        for r in all_rows:
            entry = repos_seen.setdefault(
                r["repo"],
                {"repo": r["repo"], "license": r["license"], "filtered_commits": 0, "train_commits": 0, "test_commits": 0},
            )
            entry["filtered_commits"] += 1
            if r["split"] == "train":
                entry["train_commits"] += 1
            else:
                entry["test_commits"] += 1
        repo_meta = list(repos_seen.values())
    else:
        for cfg in REPOS:
            commits, head_sha = _extract_repo_commits(cfg)
            n_train = int(len(commits) * 0.7)
            repo_meta.append({
                "repo": cfg["name"],
                "license": cfg["license"],
                "pinned_head_sha": head_sha,
                "filtered_commits": len(commits),
                "train_commits": n_train,
                "test_commits": len(commits) - n_train,
            })
            for idx, c in enumerate(commits):
                files = sorted(set(c["files"]))
                tests = [f for f in files if _is_test_file(f)]
                all_rows.append({
                    "repo": c["repo"],
                    "license": c["license"],
                    "commit_index": idx,
                    "commit_sha": c["sha"],
                    "timestamp": c["timestamp"],
                    "split": "train" if idx < n_train else "test",
                    "files_count": len(files),
                    "test_files_count": len(tests),
                    "files_json": json.dumps(files),
                    "test_files_json": json.dumps(tests),
                })

        OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
        with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
            writer.writeheader()
            writer.writerows(all_rows)
        sha256 = hashlib.sha256(OUT_CSV.read_bytes()).hexdigest()

    methods = (
        "popularity",
        "cochange_freq",
        "jaccard_cochange",
        "temporal_cochange",
        "module_proximity",
        "hybrid_normalized_cochange",
        "hybrid_temporal_popularity",
    )
    commit_scores: dict[str, dict[str, list[float]]] = {
        m: {"hit_rate_5": [], "recall_5": [], "precision_5": [], "mrr_5": [], "ndcg_5": [], "hit_rate_1": [], "recall_1": [], "hit_rate_10": [], "recall_10": [], "query_cov": [], "target_cov": []}
        for m in methods
    }
    per_repo_recall_5: dict[str, dict[str, list[float]]] = {m: {} for m in methods}

    for meta in repo_meta:
        rname = meta["repo"]
        train_rows = [r for r in all_rows if r["repo"] == rname and r["split"] == "train"]
        test_rows = [r for r in all_rows if r["repo"] == rname and r["split"] == "test"]
        if not train_rows or not test_rows:
            continue

        for m in methods:
            per_repo_recall_5[m][rname] = []

        max_train_ts = max(r["timestamp"] for r in train_rows)
        freq: dict[str, int] = {}
        co: dict[str, dict[str, float]] = {}
        co_temp: dict[str, dict[str, float]] = {}
        mod_files: dict[str, dict[str, int]] = {}

        for r in train_rows:
            flist = json.loads(r["files_json"])
            age_days = max(0.0, (max_train_ts - r["timestamp"]) / 86400.0)
            w = math.exp(-age_days / 30.0)
            for a in flist:
                freq[a] = freq.get(a, 0) + 1
                mdir = _module_dir(a)
                mod_files.setdefault(mdir, {})
                mod_files[mdir][a] = mod_files[mdir].get(a, 0) + 1
                co.setdefault(a, {})
                co_temp.setdefault(a, {})
                for b in flist:
                    if a != b:
                        co[a][b] = co[a].get(b, 0.0) + 1.0
                        co_temp[a][b] = co_temp[a].get(b, 0.0) + w

        candidate_universe = set(freq.keys())
        pop_ranked = [k for k, _ in sorted(freq.items(), key=lambda x: x[1], reverse=True)]

        for r in test_rows:
            flist = json.loads(r["files_json"])
            if len(flist) < 2:
                continue
            # Commit-level averaging across ALL files as queries (removes first-file bias)
            per_commit: dict[str, dict[str, list[float]]] = {
                m: {k: [] for k in commit_scores[m]} for m in methods
            }
            for seed in flist:
                targets = set(flist) - {seed}
                cands_pop = [c for c in pop_ranked if c != seed][:10]
                cands_co = [k for k, _ in sorted(co.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:10]
                # Jaccard normalized co-change
                seed_f = freq.get(seed, 0)
                jacc_scores = {
                    b: cnt / max(1.0, seed_f + freq.get(b, 0) - cnt)
                    for b, cnt in co.get(seed, {}).items()
                }
                cands_jacc = [k for k, _ in sorted(jacc_scores.items(), key=lambda x: x[1], reverse=True)][:10]
                cands_temp = [k for k, _ in sorted(co_temp.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:10]
                cands_mod = [
                    k for k, _ in sorted(mod_files.get(_module_dir(seed), {}).items(), key=lambda x: x[1], reverse=True)
                    if k != seed
                ][:10]
                # Hybrid: temporally decayed normalized co-change + module fallback
                temp_norm = {
                    b: w / max(1.0, math.sqrt(max(1, seed_f) * max(1, freq.get(b, 1))))
                    for b, w in co_temp.get(seed, {}).items()
                }
                hybrid = [k for k, _ in sorted(temp_norm.items(), key=lambda x: x[1], reverse=True)][:10]
                for cand in cands_mod:
                    if cand not in hybrid:
                        hybrid.append(cand)
                    if len(hybrid) >= 10:
                        break
                # Hybrid temporal + module + popularity fallback (ensures 1.0 query coverage on cold-start)
                hybrid_tp = list(cands_temp)
                for cand in [*cands_mod, *cands_pop]:
                    if cand not in hybrid_tp:
                        hybrid_tp.append(cand)
                    if len(hybrid_tp) >= 10:
                        break

                for m_name, ranked in (
                    ("popularity", cands_pop),
                    ("cochange_freq", cands_co),
                    ("jaccard_cochange", cands_jacc),
                    ("temporal_cochange", cands_temp),
                    ("module_proximity", cands_mod),
                    ("hybrid_normalized_cochange", hybrid),
                    ("hybrid_temporal_popularity", hybrid_tp),
                ):
                    e1 = evaluate_ranking(ranked, targets, k=1, candidate_universe=candidate_universe)
                    e5 = evaluate_ranking(ranked, targets, k=5, candidate_universe=candidate_universe)
                    e10 = evaluate_ranking(ranked, targets, k=10, candidate_universe=candidate_universe)
                    per_commit[m_name]["hit_rate_1"].append(float(e1["hit_rate"]))
                    per_commit[m_name]["recall_1"].append(float(e1["recall"]))
                    per_commit[m_name]["hit_rate_5"].append(float(e5["hit_rate"]))
                    per_commit[m_name]["recall_5"].append(float(e5["recall"]))
                    per_commit[m_name]["precision_5"].append(float(e5["precision"]))
                    per_commit[m_name]["mrr_5"].append(float(e5["mrr"]))
                    per_commit[m_name]["ndcg_5"].append(float(e5["ndcg"]))
                    per_commit[m_name]["hit_rate_10"].append(float(e10["hit_rate"]))
                    per_commit[m_name]["recall_10"].append(float(e10["recall"]))
                    per_commit[m_name]["query_cov"].append(float(e5["query_coverage"]))
                    per_commit[m_name]["target_cov"].append(float(e5["target_candidate_coverage"] or 0.0))

            for m_name in methods:
                for metric_k, vals in per_commit[m_name].items():
                    commit_scores[m_name][metric_k].append(float(np.mean(vals)))
                per_repo_recall_5[m_name][rname].append(float(np.mean(per_commit[m_name]["recall_5"])))

    summary = {}
    for m_name in methods:
        d = commit_scores[m_name]
        repo_macro_r5 = float(np.mean([np.mean(v) for v in per_repo_recall_5[m_name].values() if v]))
        summary[m_name] = {
            "test_commits": len(d["recall_5"]),
            "hit_rate_at_1": round(float(np.mean(d["hit_rate_1"])), 4),
            "recall_at_1": round(float(np.mean(d["recall_1"])), 4),
            "hit_rate_at_5": round(float(np.mean(d["hit_rate_5"])), 4),
            "hit_rate_at_5_ci95": _bootstrap_ci(d["hit_rate_5"]),
            "recall_at_5": round(float(np.mean(d["recall_5"])), 4),
            "recall_at_5_ci95": _bootstrap_ci(d["recall_5"]),
            "repo_macro_recall_at_5": round(repo_macro_r5, 4),
            "precision_at_5": round(float(np.mean(d["precision_5"])), 4),
            "mrr_at_5": round(float(np.mean(d["mrr_5"])), 4),
            "ndcg_at_5": round(float(np.mean(d["ndcg_5"])), 4),
            "hit_rate_at_10": round(float(np.mean(d["hit_rate_10"])), 4),
            "recall_at_10": round(float(np.mean(d["recall_10"])), 4),
            "query_coverage": round(float(np.mean(d["query_cov"])), 4),
            "target_candidate_coverage": round(float(np.mean(d["target_cov"])), 4),
        }

    report = {
        "dataset": "multi_repo_cochange_observed",
        "total_filtered_commits": len(all_rows),
        "repositories": repo_meta,
        "sha256": sha256,
        "metric_correction_note": "Corrected prior bug where recall was computed as 1.0 if any(hits) else 0.0 (which is Hit Rate@K). Hit Rate@K and true Recall@K are now reported separately and averaged per commit across all eligible query files.",
        "historical_buggy_report_preserved": {
            "note": "Previously mislabeled Recall@5 (actually Hit Rate@5 on 61 first-file queries across 3 repos)",
            "popularity_hit_rate_5": 0.459,
            "cochange_freq_hit_rate_5": 0.3607,
            "temporal_cochange_hit_rate_5": 0.3934,
            "hybrid_module_cochange_hit_rate_5": 0.459,
        },
        "corrected_results": summary,
        "limitations": [
            "Metadata-only commit co-change does not distinguish causal runtime dependencies from incidental multi-file refactors.",
        ],
    }
    OUT_REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Multi-Repo Co-Change Benchmark")
    parser.add_argument("--mode", choices=("reproduce", "update"), default="reproduce")
    args = parser.parse_args()
    print(json.dumps(run(mode=args.mode), indent=2))
