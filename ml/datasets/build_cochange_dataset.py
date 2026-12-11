"""
Build a reproducible, project-owned (MIT) co-change and test-impact dataset
from Impact Grid's own git commit history (strictly chronological, no leakage).
"""

import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ml"))
from metrics import evaluate_ranking  # noqa: E402

OUT_CSV = ROOT / "ml" / "datasets" / "processed" / "impact_grid_cochange_observed.csv"
OUT_EVAL = ROOT / "ml" / "cochange_evaluation_report.json"


def _is_test_file(path: str) -> bool:
    p = path.lower()
    return "/test" in p or "tests/" in p or p.startswith("e2e/") or ".test." in p or "test_" in Path(p).name


def build_cochange_dataset() -> dict:
    head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    raw = subprocess.check_output(
        ["git", "log", "--reverse", "--name-only", "--pretty=format:COMMIT:%H|%ct|%s", "-n", "100"],
        cwd=ROOT,
        text=True,
        errors="ignore",
    )

    commits: list[dict] = []
    cur: dict | None = None
    for line in raw.splitlines():
        if line.startswith("COMMIT:"):
            if cur and cur["files"]:
                commits.append(cur)
            parts = line[7:].split("|", 2)
            cur = {
                "sha": parts[0],
                "timestamp": int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0,
                "subject": parts[2] if len(parts) > 2 else "",
                "files": [],
            }
        elif line.strip() and cur is not None:
            f = line.strip()
            if not f.startswith("ml/datasets/processed/"):
                cur["files"].append(f)
    if cur and cur["files"]:
        commits.append(cur)

    # Filter out massive initial-import / bulk commits (>80 files) to avoid noisy all-pairs explosion
    filtered = [c for c in commits if 2 <= len(c["files"]) <= 80]

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx, c in enumerate(filtered):
        files = sorted(set(c["files"]))
        tests_touched = [f for f in files if _is_test_file(f)]
        split = "train" if idx < int(len(filtered) * 0.7) else "test"
        rows.append({
            "commit_index": idx,
            "commit_sha": c["sha"],
            "timestamp": c["timestamp"],
            "split": split,
            "files_count": len(files),
            "test_files_count": len(tests_touched),
            "has_test_change": int(len(tests_touched) > 0),
            "files_json": json.dumps(files),
            "test_files_json": json.dumps(tests_touched),
        })

    with OUT_CSV.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "commit_index",
                "commit_sha",
                "timestamp",
                "split",
                "files_count",
                "test_files_count",
                "has_test_change",
                "files_json",
                "test_files_json",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    sha256 = hashlib.sha256(OUT_CSV.read_bytes()).hexdigest()

    # Chronological co-change Recall@5 baseline evaluation (train -> test)
    train_rows = [r for r in rows if r["split"] == "train"]
    test_rows = [r for r in rows if r["split"] == "test"]

    co_counts: dict[str, dict[str, int]] = {}
    global_freq: dict[str, int] = {}
    for r in train_rows:
        flist = json.loads(r["files_json"])
        for a in flist:
            global_freq[a] = global_freq.get(a, 0) + 1
            co_counts.setdefault(a, {})
            for b in flist:
                if a != b:
                    co_counts[a][b] = co_counts[a].get(b, 0) + 1

    pop_top5 = [k for k, _ in sorted(global_freq.items(), key=lambda x: x[1], reverse=True)[:5]]

    hr_co, rec_co, mrr_co = 0.0, 0.0, 0.0
    hr_pop, rec_pop, mrr_pop = 0.0, 0.0, 0.0
    evaluated_queries = 0

    for r in test_rows:
        flist = json.loads(r["files_json"])
        if len(flist) < 2:
            continue
        seed_file = flist[0]
        targets = set(flist[1:])
        evaluated_queries += 1

        ranked_co = [
            k for k, _ in sorted(co_counts.get(seed_file, {}).items(), key=lambda x: x[1], reverse=True)[:5]
        ]
        ranked_pop = [c for c in pop_top5 if c != seed_file][:5]
        e_co = evaluate_ranking(ranked_co, targets, k=5)
        e_pop = evaluate_ranking(ranked_pop, targets, k=5)
        hr_co += float(e_co["hit_rate"])
        rec_co += float(e_co["recall"])
        mrr_co += float(e_co["mrr"])
        hr_pop += float(e_pop["hit_rate"])
        rec_pop += float(e_pop["recall"])
        mrr_pop += float(e_pop["mrr"])

    report = {
        "dataset": "impact_grid_cochange_observed",
        "license": "MIT (Impact Grid project-owned git history)",
        "pinned_head_sha": head_sha,
        "total_commits_scanned": len(commits),
        "filtered_commits_2_to_80_files": len(filtered),
        "train_commits": len(train_rows),
        "test_commits": len(test_rows),
        "evaluated_queries": evaluated_queries,
        "sha256": sha256,
        "chronological_test_metrics": {
            "cochange_frequency_hit_rate_at_5": round(hr_co / max(1, evaluated_queries), 4),
            "cochange_frequency_recall_at_5": round(rec_co / max(1, evaluated_queries), 4),
            "cochange_frequency_mrr_at_5": round(mrr_co / max(1, evaluated_queries), 4),
            "popularity_baseline_hit_rate_at_5": round(hr_pop / max(1, evaluated_queries), 4),
            "popularity_baseline_recall_at_5": round(rec_pop / max(1, evaluated_queries), 4),
            "popularity_baseline_mrr_at_5": round(mrr_pop / max(1, evaluated_queries), 4),
        },
        "limitations": [
            f"Small single-repository sample ({len(filtered)} commits); statistical power is limited.",
            "Static file-level co-change does not imply causal runtime dependency.",
        ],
    }
    OUT_EVAL.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(build_cochange_dataset(), indent=2))
