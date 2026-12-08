"""
Publish eligible Impact Grid v6.0.0 models, datasets, and reproducible notebook
to authenticated Hugging Face (AniketAgarwal-aa) and Kaggle accounts.
"""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ML_DIR = ROOT / "ml"
HF_DIR = ML_DIR / "hf_kaggle" / "huggingface"
KG_DIR = ML_DIR / "hf_kaggle" / "kaggle"
PROC_DIR = ML_DIR / "datasets" / "processed"
ART_DIR = ML_DIR / "artifacts"


def publish_huggingface() -> dict:
    from huggingface_hub import HfApi

    api = HfApi()
    user = api.whoami()["name"]
    results = {"user": user, "dataset_url": None, "model_urls": {}}

    # 1. Dataset repo
    ds_repo = f"{user}/impact-grid-se-benchmarks"
    api.create_repo(repo_id=ds_repo, repo_type="dataset", exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        shutil.copy2(HF_DIR / "dataset" / "README.md", tdir / "README.md")
        shutil.copy2(ML_DIR / "datasets" / "DATASET_CARD.md", tdir / "DATASET_CARD.md")
        shutil.copy2(ML_DIR / "datasets" / "manifest.json", tdir / "manifest.json")
        for csv_f in PROC_DIR.glob("*.csv"):
            shutil.copy2(csv_f, tdir / csv_f.name)
        api.upload_folder(folder_path=str(tdir), repo_id=ds_repo, repo_type="dataset")
    results["dataset_url"] = f"https://huggingface.co/datasets/{ds_repo}"

    # 2. Model repos
    reg = json.loads((ART_DIR / "registry.json").read_text(encoding="utf-8"))
    for m in reg["models"]:
        mname = m["name"]
        slug = mname.replace("_", "-")
        repo_id = f"{user}/impact-grid-{slug}"
        api.create_repo(repo_id=repo_id, repo_type="model", exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            shutil.copy2(HF_DIR / "models" / mname / "README.md", tdir / "README.md")
            art_file = ROOT / m["artifact_path"]
            shutil.copy2(art_file, tdir / art_file.name)
            shutil.copy2(ML_DIR / "evaluation_report.json", tdir / "evaluation_report.json")
            api.upload_folder(folder_path=str(tdir), repo_id=repo_id, repo_type="model")
        results["model_urls"][mname] = f"https://huggingface.co/{repo_id}"

    return results


def publish_kaggle(kaggle_bin: str) -> dict:
    results = {"dataset_url": None, "notebook_url": None, "errors": []}

    # 1. Dataset upload
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        meta = json.loads((KG_DIR / "dataset-metadata.json").read_text(encoding="utf-8"))
        # Detect authenticated username from ~/.kaggle/kaggle.json if available
        kjson = Path.home() / ".kaggle" / "kaggle.json"
        kuser = "aniketagarwal"
        if kjson.exists():
            try:
                kuser = json.loads(kjson.read_text(encoding="utf-8")).get("username") or kuser
            except Exception:
                pass
        meta["id"] = f"{kuser}/impact-grid-se-benchmarks"
        (tdir / "dataset-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        shutil.copy2(ML_DIR / "datasets" / "DATASET_CARD.md", tdir / "DATASET_CARD.md")
        for csv_f in PROC_DIR.glob("*.csv"):
            shutil.copy2(csv_f, tdir / csv_f.name)

        # Try version first (if exists), else create
        p_ver = subprocess.run(
            [kaggle_bin, "datasets", "version", "-p", str(tdir), "-m", "Update Impact Grid v6.0.0 benchmarks"],
            capture_output=True,
            text=True,
        )
        if p_ver.returncode != 0:
            p_create = subprocess.run(
                [kaggle_bin, "datasets", "create", "-p", str(tdir)],
                capture_output=True,
                text=True,
            )
            if p_create.returncode == 0:
                results["dataset_url"] = f"https://www.kaggle.com/datasets/{meta['id']}"
            else:
                results["errors"].append(p_create.stdout + p_create.stderr)
        else:
            results["dataset_url"] = f"https://www.kaggle.com/datasets/{meta['id']}"

    # 2. Notebook push
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        kjson = Path.home() / ".kaggle" / "kaggle.json"
        kuser = "aniketagarwal"
        if kjson.exists():
            try:
                kuser = json.loads(kjson.read_text(encoding="utf-8")).get("username") or kuser
            except Exception:
                pass
        kmeta = {
            "id": f"{kuser}/impact-grid-v6-reproducible-experiments",
            "title": "Impact Grid v6 Reproducible Experiments",
            "code_file": "impact_grid_experiments.ipynb",
            "language": "python",
            "kernel_type": "notebook",
            "is_private": "false",
            "enable_gpu": "false",
            "enable_internet": "false",
            "dataset_sources": [f"{kuser}/impact-grid-se-benchmarks"],
        }
        (tdir / "kernel-metadata.json").write_text(json.dumps(kmeta, indent=2), encoding="utf-8")
        shutil.copy2(KG_DIR / "impact_grid_experiments.ipynb", tdir / "impact_grid_experiments.ipynb")
        p_nb = subprocess.run([kaggle_bin, "kernels", "push", "-p", str(tdir)], capture_output=True, text=True)
        if p_nb.returncode == 0:
            results["notebook_url"] = f"https://www.kaggle.com/code/{kmeta['id']}"
        else:
            results["errors"].append(p_nb.stdout + p_nb.stderr)

    return results


if __name__ == "__main__":
    import sys

    kaggle_bin = sys.argv[1] if len(sys.argv) > 1 else "kaggle"
    out = {
        "huggingface": publish_huggingface(),
        "kaggle": publish_kaggle(kaggle_bin),
    }
    out_path = ML_DIR / "hf_kaggle" / "published_urls.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
