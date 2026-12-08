#!/usr/bin/env python3
"""
Impact Grid Safe Repository Cleanup Utility
Dry-run by default. Pass --execute to remove rebuildable caches and temporary clutter.
Strictly protects source code, .git, .venv, node_modules, .local-backups, ml/artifacts, ml/datasets, and docs.
"""

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PROTECTED_TOP = {".git", ".venv", "node_modules", ".local-backups", "ml", "docs", "src", "backend", "scripts", "e2e", "public"}
CACHE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".hypothesis", "test-results"}
TEMP_FILE_NAMES = {".DS_Store", "Thumbs.db", ".coverage"}


def find_targets(include_dist: bool = False) -> list[Path]:
    targets: list[Path] = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        parts = rel.parts
        if any(seg in (".git", ".venv", "node_modules", ".local-backups") for seg in parts):
            continue
        if p.is_dir() and p.name in CACHE_DIR_NAMES:
            targets.append(p)
        elif p.is_file() and (p.name in TEMP_FILE_NAMES or p.suffix in (".pyc", ".pyo")):
            targets.append(p)
    if include_dist:
        dist_dir = ROOT / "dist"
        if dist_dir.exists():
            targets.append(dist_dir)
    return sorted(set(targets))


def main() -> None:
    parser = argparse.ArgumentParser(description="Impact Grid Safe Cleanup Utility")
    parser.add_argument("--execute", action="store_true", help="Actually delete identified cache/temp targets")
    parser.add_argument("--include-dist", action="store_true", help="Also include rebuildable frontend dist/ directory")
    args = parser.parse_args()

    targets = find_targets(include_dist=args.include_dist)
    total_bytes = 0
    for t in targets:
        if t.is_file():
            total_bytes += t.stat().st_size
        elif t.is_dir():
            total_bytes += sum(f.stat().st_size for f in t.rglob("*") if f.is_file())

    mode = "EXECUTE" if args.execute else "DRY-RUN"
    print(f"[{mode}] Found {len(targets)} rebuildable cache/temp targets ({total_bytes / 1024:.1f} KB).")
    for t in targets[:30]:
        print(f"  - {t.relative_to(ROOT)}")
    if len(targets) > 30:
        print(f"  ... and {len(targets) - 30} more")

    if args.execute:
        for t in targets:
            if t.is_dir():
                shutil.rmtree(t, ignore_errors=True)
            elif t.is_file():
                t.unlink(missing_ok=True)
        print("[EXECUTE] Cleanup complete.")


if __name__ == "__main__":
    main()
