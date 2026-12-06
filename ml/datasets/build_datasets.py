"""
Impact Grid - Dataset Discovery, Cleaning, Deduplication & Versioning Pipeline (v1.0.0)

Processes observed public PROMISE / NASA SE datasets separately from synthetic stress-test data.
Never mixes observed and synthetic data.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.io import arff

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "raw"
PROC_DIR = BASE_DIR / "processed"
PROC_DIR.mkdir(parents=True, exist_ok=True)

DATASET_VERSION = "1.0.0"

# Published Boehm COCOMO-81 effort multiplier table for converting NASA93 nominal ratings
COCOMO81_RATING_MAP = {
    "rely": {"vl": 0.75, "l": 0.88, "n": 1.00, "h": 1.15, "vh": 1.40, "xh": 1.40},
    "data": {"vl": 0.94, "l": 0.94, "n": 1.00, "h": 1.08, "vh": 1.16, "xh": 1.16},
    "cplx": {"vl": 0.70, "l": 0.85, "n": 1.00, "h": 1.15, "vh": 1.30, "xh": 1.65},
    "time": {"vl": 1.00, "l": 1.00, "n": 1.00, "h": 1.11, "vh": 1.30, "xh": 1.66},
    "stor": {"vl": 1.00, "l": 1.00, "n": 1.00, "h": 1.06, "vh": 1.21, "xh": 1.56},
    "virt": {"vl": 0.87, "l": 0.87, "n": 1.00, "h": 1.15, "vh": 1.30, "xh": 1.30},
    "turn": {"vl": 0.87, "l": 0.87, "n": 1.00, "h": 1.07, "vh": 1.15, "xh": 1.15},
    "acap": {"vl": 1.46, "l": 1.19, "n": 1.00, "h": 0.86, "vh": 0.71, "xh": 0.71},
    "aexp": {"vl": 1.29, "l": 1.13, "n": 1.00, "h": 0.91, "vh": 0.82, "xh": 0.82},
    "pcap": {"vl": 1.42, "l": 1.17, "n": 1.00, "h": 0.86, "vh": 0.70, "xh": 0.70},
    "vexp": {"vl": 1.21, "l": 1.10, "n": 1.00, "h": 0.90, "vh": 0.90, "xh": 0.90},
    "lexp": {"vl": 1.14, "l": 1.07, "n": 1.00, "h": 0.95, "vh": 0.95, "xh": 0.95},
    "modp": {"vl": 1.24, "l": 1.10, "n": 1.00, "h": 0.91, "vh": 0.82, "xh": 0.82},
    "tool": {"vl": 1.24, "l": 1.10, "n": 1.00, "h": 0.91, "vh": 0.83, "xh": 0.83},
    "sced": {"vl": 1.23, "l": 1.08, "n": 1.00, "h": 1.04, "vh": 1.10, "xh": 1.10},
}

DRIVER_COLS = list(COCOMO81_RATING_MAP.keys())


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _decode_val(v):
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="ignore").strip()
    return v


def build_cocomo_nasa_dataset() -> dict:
    import csv

    rows = []
    # 1. COCOMO81
    c_data, _ = arff.loadarff(RAW_DIR / "cocomo81.arff")
    for idx, r in enumerate(c_data):
        item = {col: float(r[col]) for col in DRIVER_COLS}
        item["kloc"] = float(r["loc"])
        item["effort_pm"] = float(r["actual"])
        item["effort_hours"] = round(item["effort_pm"] * 152.0, 2)  # standard 152 hrs/PM
        item["source_dataset"] = "cocomo81"
        item["project_group"] = f"cocomo81_{idx}"
        item["year"] = 1981
        item["is_synthetic"] = "false"
        rows.append(item)

    # 2. NASA93
    n_data, _ = arff.loadarff(RAW_DIR / "nasa93.arff")
    for idx, r in enumerate(n_data):
        item = {}
        for col in DRIVER_COLS:
            rating = str(_decode_val(r[col])).lower()
            item[col] = COCOMO81_RATING_MAP[col].get(rating, 1.0)
        item["kloc"] = float(r["equivphyskloc"])
        item["effort_pm"] = float(r["act_effort"])
        item["effort_hours"] = round(item["effort_pm"] * 152.0, 2)
        item["source_dataset"] = "nasa93"
        proj_name = str(_decode_val(r["projectname"]))
        item["project_group"] = f"nasa93_{proj_name}"
        item["year"] = int(float(r["year"])) if not np.isnan(float(r["year"])) else 1985
        item["is_synthetic"] = "false"
        rows.append(item)

    # Deduplicate exact feature+target rows
    seen = set()
    deduped = []
    for row in rows:
        sig = tuple(round(row[c], 4) for c in DRIVER_COLS + ["kloc", "effort_pm"])
        if sig not in seen:
            seen.add(sig)
            deduped.append(row)

    out_path = PROC_DIR / "effort_cocomo_nasa_observed.csv"
    fieldnames = DRIVER_COLS + ["kloc", "effort_pm", "effort_hours", "source_dataset", "project_group", "year", "is_synthetic"]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(deduped)

    return {
        "name": "effort_cocomo_nasa_observed",
        "path": str(out_path.relative_to(BASE_DIR.parent.parent)),
        "raw_rows": len(rows),
        "deduped_rows": len(deduped),
        "duplicates_removed": len(rows) - len(deduped),
        "is_synthetic": False,
        "provenance": "PROMISE Software Engineering Repository (COCOMO81 + NASA93)",
        "sha256": sha256_file(out_path),
    }


def build_desharnais_dataset() -> dict:
    import csv

    d_data, meta = arff.loadarff(RAW_DIR / "desharnais.arff")
    cols = meta.names()
    rows = []
    dropped_missing = 0
    for idx, r in enumerate(d_data):
        vals = {}
        invalid = False
        for c in cols:
            v = _decode_val(r[c])
            try:
                fv = float(v)
                if np.isnan(fv) or (c in ("TeamExp", "ManagerExp") and fv < 0):
                    invalid = True
                vals[c] = fv
            except (ValueError, TypeError):
                invalid = True
        if invalid:
            dropped_missing += 1
            continue
        vals["project_group"] = f"desharnais_{idx}"
        vals["source_dataset"] = "desharnais"
        vals["is_synthetic"] = "false"
        rows.append(vals)

    out_path = PROC_DIR / "effort_desharnais_observed.csv"
    fieldnames = cols + ["project_group", "source_dataset", "is_synthetic"]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    return {
        "name": "effort_desharnais_observed",
        "path": str(out_path.relative_to(BASE_DIR.parent.parent)),
        "raw_rows": len(d_data),
        "cleaned_rows": len(rows),
        "dropped_missing": dropped_missing,
        "is_synthetic": False,
        "provenance": "PROMISE Software Engineering Repository (Desharnais, 1989)",
        "sha256": sha256_file(out_path),
    }


def build_jm1_defect_dataset() -> dict:
    import csv

    j_data, meta = arff.loadarff(RAW_DIR / "jm1.arff")
    cols = meta.names()
    feature_cols = [c for c in cols if c != "defects"]

    seen = set()
    rows = []
    dropped_nan = 0
    duplicates = 0

    for r in j_data:
        vals = {}
        has_nan = False
        for c in feature_cols:
            fv = float(r[c])
            if np.isnan(fv) or np.isinf(fv):
                has_nan = True
                break
            vals[c] = fv
        if has_nan:
            dropped_nan += 1
            continue
        label_str = str(_decode_val(r["defects"])).lower()
        label = 1 if label_str in ("true", "1", "yes") else 0

        sig = tuple(round(vals[c], 6) for c in feature_cols) + (label,)
        if sig in seen:
            duplicates += 1
            continue
        seen.add(sig)
        vals["defects"] = label
        vals["source_dataset"] = "nasa_jm1"
        vals["is_synthetic"] = "false"
        rows.append(vals)

    out_path = PROC_DIR / "risk_defects_jm1_observed.csv"
    fieldnames = feature_cols + ["defects", "source_dataset", "is_synthetic"]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    pos = sum(r["defects"] for r in rows)
    return {
        "name": "risk_defects_jm1_observed",
        "path": str(out_path.relative_to(BASE_DIR.parent.parent)),
        "raw_rows": len(j_data),
        "cleaned_deduped_rows": len(rows),
        "dropped_missing_or_nan": dropped_nan,
        "duplicates_removed": duplicates,
        "positive_defect_rate": round(pos / max(1, len(rows)), 4),
        "is_synthetic": False,
        "provenance": "PROMISE NASA Metrics Data Program (JM1)",
        "sha256": sha256_file(out_path),
    }


def build_synthetic_benchmark_dataset(seed: int = 42, n_rows: int = 250) -> dict:
    """
    Generate a strictly labeled synthetic stress-test dataset for schema & simulator validation.
    NEVER used to train production ML models or presented as real-world project observations.
    """
    import csv

    rng = np.random.default_rng(seed)
    change_types = ["addition", "modification", "removal", "refactor", "optimization"]
    complexities = ["very_low", "low", "medium", "high", "very_high"]
    priorities = ["low", "medium", "high", "critical", "emergency"]
    stages = ["early", "mid", "late"]
    modules_pool = ["authentication", "database", "api", "frontend", "backend", "payment", "security", "reports", "analytics"]

    rows = []
    for i in range(n_rows):
        ct = str(rng.choice(change_types))
        comp = str(rng.choice(complexities))
        prio = str(rng.choice(priorities))
        stg = str(rng.choice(stages))
        n_mods = int(rng.integers(1, 5))
        mods = sorted(rng.choice(modules_pool, size=n_mods, replace=False).tolist())
        team_size = int(rng.integers(2, 16))
        timeline_days = int(rng.integers(14, 180))
        budget = float(rng.integers(50_000, 2_000_000))
        rows.append({
            "record_id": f"SYN-{i+1:04d}",
            "team_size": team_size,
            "timeline_days": timeline_days,
            "budget": budget,
            "stage": stg,
            "change_type": ct,
            "complexity": comp,
            "priority": prio,
            "affected_modules": "|".join(mods),
            "module_count": n_mods,
            "data_source": "synthetic_simulator_stress_test",
            "is_synthetic": "true",
            "seed": seed,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })

    out_path = PROC_DIR / "impact_grid_synthetic_benchmark.csv"
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    return {
        "name": "impact_grid_synthetic_benchmark",
        "path": str(out_path.relative_to(BASE_DIR.parent.parent)),
        "rows": len(rows),
        "is_synthetic": True,
        "provenance": "Synthetic scenario stress-test generator (seed=42); NOT real-world observations",
        "sha256": sha256_file(out_path),
    }


def main() -> None:
    manifest = {
        "dataset_version": DATASET_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "datasets": [
            build_cocomo_nasa_dataset(),
            build_desharnais_dataset(),
            build_jm1_defect_dataset(),
            build_synthetic_benchmark_dataset(),
        ],
    }
    manifest_path = BASE_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
