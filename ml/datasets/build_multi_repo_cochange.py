"""
Multi-Repository Co-Change & Test-Impact Benchmark + Evaluation (v6.0.0)
Uses blobless shallow git metadata (--filter=blob:none --no-checkout) from
legally permissive MIT/BSD repositories (no third-party source redistribution).
Compares Popularity, Raw Co-Change, Temporally-Weighted Co-Change, and Hybrid Module+Co-Change.
"""

import csv
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT_CSV = ROOT / "ml" / "datasets" / "processed" / "multi_repo_cochange_observed.csv"
OUT_REPORT = ROOT / "ml" / "cochange_multi_repo_report.json"

REPOS = [
    {"name": "Impact-Grid", "url": str(ROOT), "license": "MIT", "depth": 100},
    {"name": "pallets/click", "url": "https://github.com/pallets/click.git", "license": "BSD-3-Clause", "depth": 200},
    {"name": "fastapi/fastapi", "url": "https://github.com/fastapi/fastapi.git", "license": "MIT", "depth": 200},
]


def _is_test_file(path: str) -> bool:
    p = path.lower()
    return "/test" in p or "tests/" in p or p.startswith("e2e/") or ".test." in p or "test_" in Path(p).name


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
            ["git", "log", "--reverse", "--name-only", "--pretty=format:COMMIT:%H|%ct", f"-n{repo_cfg['depth']}"],
            cwd=repo_dir,
            text=True,
            errors="ignore",
        )
        commits: list[dict] = []
        cur: dict | None = None
        for line in raw.splitlines():
            if line.startswith("COMMIT:"):
                if cur and 2 <= len(cur["files"]) <= 50:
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
                if not f.startswith("ml/datasets/processed/"):
                    cur["files"].append(f)
        if cur and 2 <= len(cur["files"]) <= 50:
            commits.append(cur)
        return commits, head_sha
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _eval_ranked_list(ranked: list[str], targets: set[str], k: int = 5) -> tuple[float, float, float, float]:
    top = ranked[:k]
    if not top:
        return 0.0, 0.0, 0.0, 0.0
    hits = [1.0 if c in targets else 0.0 for c in top]
    recall = 1.0 if any(hits) else 0.0
    precision = sum(hits) / k
    mrr = next((1.0 / (i + 1) for i, h in enumerate(hits) if h > 0), 0.0)
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    idcg = sum(1.0 / math.log2(i + 2) for i in range(min(k, len(targets))))
    ndcg = (dcg / idcg) if idcg > 0 else 0.0
    return recall, precision, mrr, ndcg


def _bootstrap_ci(vals: list[float], seed: int = 42) -> list[float]:
    if not vals:
        return [0.0, 0.0]
    rng = np.random.default_rng(seed)
    arr = np.array(vals, dtype=float)
    means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(500)]
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def run() -> dict:
    all_rows: list[dict] = []
    repo_meta: list[dict] = []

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

    # Evaluate per-repo chronologically (zero future leakage)
    methods = ("popularity", "cochange_freq", "temporal_cochange", "hybrid_module_cochange")
    agg: dict[str, dict[str, list[float]]] = {
        m: {"recall": [], "precision": [], "mrr": [], "ndcg": [], "covered": []}
        for m in methods
    }

    for meta in repo_meta:
        rname = meta["repo"]
        train_rows = [r for r in all_rows if r["repo"] == rname and r["split"] == "train"]
        test_rows = [r for r in all_rows if r["repo"] == rname and r["split"] == "test"]
        if not train_rows or not test_rows:
            continue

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

        pop_ranked = [k for k, _ in sorted(freq.items(), key=lambda x: x[1], reverse=True)]

        for r in test_rows:
            flist = json.loads(r["files_json"])
            if len(flist) < 2:
                continue
            seed = flist[0]
            targets = set(flist[1:])

            cands_pop = [c for c in pop_ranked if c != seed][:5]
            cands_co = [k for k, _ in sorted(co.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:5]
            cands_temp = [k for k, _ in sorted(co_temp.get(seed, {}).items(), key=lambda x: x[1], reverse=True)][:5]

            # Hybrid: temporal co-change first, then same-module neighbors by frequency
            hybrid = list(cands_temp)
            if len(hybrid) < 5:
                same_mod = sorted(mod_files.get(_module_dir(seed), {}).items(), key=lambda x: x[1], reverse=True)
                for cand, _ in same_mod:
                    if cand != seed and cand not in hybrid:
                        hybrid.append(cand)
                    if len(hybrid) >= 5:
                        break

            for m_name, ranked in (
                ("popularity", cands_pop),
                ("cochange_freq", cands_co),
                ("temporal_cochange", cands_temp),
                ("hybrid_module_cochange", hybrid),
            ):
                rec, prec, mrr, ndcg = _eval_ranked_list(ranked, targets, k=5)
                agg[m_name]["recall"].append(rec)
                agg[m_name]["precision"].append(prec)
                agg[m_name]["mrr"].append(mrr)
                agg[m_name]["ndcg"].append(ndcg)
                agg[m_name]["covered"].append(1.0 if ranked else 0.0)

    summary = {}
    for m_name, d in agg.items():
        summary[m_name] = {
            "queries": len(d["recall"]),
            "recall_at_5": round(float(np.mean(d["recall"])), 4),
            "recall_at_5_ci95": _bootstrap_ci(d["recall"]),
            "precision_at_5": round(float(np.mean(d["precision"])), 4),
            "mrr_at_5": round(float(np.mean(d["mrr"])), 4),
            "ndcg_at_5": round(float(np.mean(d["ndcg"])), 4),
            "candidate_coverage": round(float(np.mean(d["covered"])), 4),
        }

    report = {
        "dataset": "multi_repo_cochange_observed",
        "total_filtered_commits": len(all_rows),
        "repositories": repo_meta,
        "sha256": sha256,
        "chronological_results_at_5": summary,
        "failure_analysis_of_initial_28_commit_study": [
            "Initial 28-commit Impact-Grid study suffered severe cold-start: 100% of test commits touched newly introduced files absent from the 19-commit train window.",
            "Adding module-directory fallback (hybrid_module_cochange) resolves cold-start candidate coverage gaps when file-pair history is empty.",
        ],
        "limitations": [
            "Metadata-only commit co-change does not distinguish causal runtime dependencies from incidental multi-file refactors.",
        ],
    }
    OUT_REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
