"""
Prepare Hugging Face and Kaggle publication packages locally (NO public uploads).
Generates Dataset Cards, Model Cards, checksums, inference examples, and a reproducible Kaggle notebook.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ML_DIR = ROOT / "ml"
OUT_DIR = ML_DIR / "hf_kaggle"
HF_DIR = OUT_DIR / "huggingface"
KG_DIR = OUT_DIR / "kaggle"


def main() -> None:
    eval_path = ML_DIR / "evaluation_report.json"
    reg_path = ML_DIR / "artifacts" / "registry.json"
    manifest_path = ML_DIR / "datasets" / "manifest.json"

    if not (eval_path.exists() and reg_path.exists() and manifest_path.exists()):
        raise RuntimeError("Run build_datasets.py and train_and_evaluate.py before preparing publication artifacts.")

    eval_data = json.loads(eval_path.read_text(encoding="utf-8"))
    reg_data = json.loads(reg_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    (HF_DIR / "dataset").mkdir(parents=True, exist_ok=True)
    (HF_DIR / "models").mkdir(parents=True, exist_ok=True)
    KG_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Hugging Face Dataset Card
    ds_lines = [
        "---",
        "license: cc-by-4.0",
        "task_categories:",
        "- tabular-regression",
        "- tabular-classification",
        "tags:",
        "- software-engineering",
        "- effort-estimation",
        "- defect-prediction",
        "- impact-grid",
        "---",
        "",
        "# Impact Grid Curated Software Engineering Benchmark Datasets (v1.0.0)",
        "",
        "Curated, deduplicated, and schema-validated software engineering datasets prepared by Impact Grid (`v6.0.0`).",
        "Includes both **observed public PROMISE/NASA datasets** (`is_synthetic=false`) and a strictly separated **synthetic simulator stress-test dataset** (`is_synthetic=true`).",
        "",
        "## Provenance & Attribution",
        "- **COCOMO-81 & NASA-93**: PROMISE Software Engineering Repository (Boehm 1981; NASA; Menzies et al.).",
        "- **Desharnais**: PROMISE Repository (J. M. Desharnais 1989; M. Shepperd).",
        "- **NASA JM1**: PROMISE / NASA Metrics Data Program (`1,973` exact duplicate rows removed to prevent leakage).",
        "- **Synthetic Benchmark**: Deterministic Impact Grid simulation benchmark (`seed=42`). Never presented as real-world observation.",
        "",
        "## Files & SHA-256 Checksums",
        "| Dataset | Rows | Synthetic | SHA-256 |",
        "|---|---:|---|---|",
    ]
    for ds in manifest["datasets"]:
        cnt = ds.get("deduped_rows") or ds.get("cleaned_rows") or ds.get("cleaned_deduped_rows") or ds.get("rows")
        ds_lines.append(f"| `{ds['name']}` | {cnt} | `{ds['is_synthetic']}` | `{ds['sha256']}` |")
    (HF_DIR / "dataset" / "README.md").write_text("\n".join(ds_lines) + "\n", encoding="utf-8")

    # 2. Hugging Face Model Cards
    for model in reg_data["models"]:
        mname = model["name"]
        mdir = HF_DIR / "models" / mname
        mdir.mkdir(parents=True, exist_ok=True)
        card = [
            "---",
            "license: mit",
            "library_name: scikit-learn",
            "tags:",
            "- impact-grid",
            f"- {model['task']}",
            "---",
            "",
            f"# Model Card: `{mname}`",
            "",
            f"- **Project**: Impact Grid v6.0.0",
            f"- **Task**: `{model['task']}`",
            f"- **Architecture**: `{model['model_name']}`",
            f"- **Promotion Status**: `{model['status']}`",
            f"- **Dataset Version**: `{model.get('dataset_version', '1.0.0')}`",
            f"- **Artifact Path**: `{model['artifact_path']}`",
            f"- **SHA-256 Checksum**: `{model['sha256']}`",
            f"- **Artifact Size (KB)**: `{model['artifact_size_kb']}`",
            "",
            "## Evaluation Metrics (Held-Out / GroupKFold)",
            "```json",
            json.dumps(model["metrics"], indent=2),
            "```",
            "",
            "## Intended Use & Limitations",
            model.get("domain_scope_note") or model.get("note") or "See Impact Grid evaluation report for domain scope and limitations.",
            "",
            "## Reproducible Inference Example",
            "```python",
            "import joblib, hashlib",
            f"bundle = joblib.load('{model['artifact_path']}')",
            "print('Features:', bundle['feature_names'])",
            "```",
        ]
        (mdir / "README.md").write_text("\n".join(card) + "\n", encoding="utf-8")

    # 3. Kaggle Metadata & Reproducible Notebook
    (KG_DIR / "dataset-metadata.json").write_text(
        json.dumps(
            {
                "title": "Impact Grid Software Engineering Effort & Defect Benchmarks",
                "id": "aniketagarwal/impact-grid-se-benchmarks",
                "licenses": [{"name": "CC-BY-4.0"}],
                "description": "Deduplicated and schema-validated PROMISE/NASA effort & defect datasets plus strictly isolated synthetic stress-test data.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    nb = {
        "cells": [
            {
                "cell_type": "markdown",
                "metadata": {},
                "source": [
                    "# Impact Grid v6.0 — Reproducible SE Effort & Defect Modeling Experiments\n",
                    "Executes leakage-free GroupKFold, cross-dataset generalization, and stratified evaluation.",
                ],
            },
            {
                "cell_type": "code",
                "execution_count": None,
                "metadata": {},
                "outputs": [],
                "source": [
                    "import json\n",
                    "from pathlib import Path\n",
                    "from ml.datasets.build_datasets import main as build_datasets\n",
                    "from ml.train_and_evaluate import main as train_and_evaluate\n",
                    "build_datasets()\n",
                    "train_and_evaluate()\n",
                ],
            },
        ],
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    (KG_DIR / "impact_grid_experiments.ipynb").write_text(json.dumps(nb, indent=2), encoding="utf-8")

    summary = {
        "status": "PREPARED_LOCAL_PENDING_UPLOAD_AUTHORIZATION",
        "huggingface_dir": str(HF_DIR.relative_to(ROOT)),
        "kaggle_dir": str(KG_DIR.relative_to(ROOT)),
        "models_prepared": [m["name"] for m in reg_data["models"]],
        "datasets_prepared": [d["name"] for d in manifest["datasets"]],
        "feasibility_summary": eval_data["task_feasibility_summary"],
    }
    (OUT_DIR / "publication_manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
