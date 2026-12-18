"""
Read-Only Repository Intelligence Engine (v6.0)
Analyzes local directories (or safe public GitHub URLs cloned shallowly) using AST/token import
parsing, package manifest inspection, and read-only git churn history.
NEVER executes repository code and NEVER transmits private code to external AI APIs.
"""

import ast
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import networkx as nx

IGNORE_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
    ".local-backups",
}

TS_IMPORT_RE = re.compile(r"""(?:import\s+.*?\s+from\s+|import\s*\(|require\s*\()\s*['"]([^'"]+)['"]""")
ROUTE_RE = re.compile(r"""@(?:router|app)\.(?:get|post|put|patch|delete|websocket)\(\s*['"]([^'"]+)['"]""")


class RepositoryIntelligenceEngine:
    """Safe static repository inspector for Python and TypeScript/JavaScript projects."""

    @staticmethod
    def _is_test_file(rel_path: str) -> bool:
        low = rel_path.lower()
        return (
            "/tests/" in f"/{low}"
            or "/test/" in f"/{low}"
            or low.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
            or Path(low).name.startswith("test_")
            or Path(low).name.endswith("_test.py")
        )

    @staticmethod
    def _module_bucket(rel_path: str) -> str:
        low = rel_path.lower()
        for kw, mod in (
            ("auth", "authentication"),
            ("security", "security"),
            ("tfa", "security"),
            ("payment", "payment"),
            ("database", "database"),
            ("alembic", "database"),
            ("models", "database"),
            ("report", "reports"),
            ("analytic", "analytics"),
            ("notif", "notification"),
            ("webhook", "integration"),
            ("router", "api"),
            ("api", "api"),
            ("src/pages", "frontend"),
            ("src/components", "frontend"),
            ("test", "testing"),
        ):
            if kw in low:
                return mod
        return "backend" if low.endswith(".py") else "frontend" if low.endswith((".ts", ".tsx", ".js", ".jsx")) else "infrastructure"

    @classmethod
    def _parse_python_file(cls, file_path: Path) -> dict[str, Any]:
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(text)
        except Exception:
            return {"imports": [], "functions": 0, "classes": 0, "routes": [], "cyclomatic_approx": 1}

        imports: list[str] = []
        funcs = 0
        classes = 0
        branches = 1
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                prefix = "." * (node.level or 0)
                imports.append(f"{prefix}{mod}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                funcs += 1
            elif isinstance(node, ast.ClassDef):
                classes += 1
            elif isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With)):
                branches += 1

        routes = ROUTE_RE.findall(text)
        return {
            "imports": imports,
            "functions": funcs,
            "classes": classes,
            "routes": routes,
            "cyclomatic_approx": branches,
        }

    @classmethod
    def _parse_ts_file(cls, file_path: Path) -> dict[str, Any]:
        try:
            text = file_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return {"imports": [], "lines": 0, "cyclomatic_approx": 1}
        imports = TS_IMPORT_RE.findall(text)
        branches = 1 + len(re.findall(r"\b(if|else if|switch|for|while|catch|\?)\b", text))
        return {"imports": imports, "lines": len(text.splitlines()), "cyclomatic_approx": branches}

    @staticmethod
    def _git_churn(repo_root: Path, max_commits: int = 50) -> dict[str, Any]:
        if not (repo_root / ".git").exists():
            return {"available": False, "file_churn": {}, "co_changes": {}}
        try:
            proc = subprocess.run(
                ["git", "-C", str(repo_root), "log", f"-n{max_commits}", "--name-only", "--pretty=format:---COMMIT---%H"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            if proc.returncode != 0:
                return {"available": False, "file_churn": {}, "co_changes": {}}
        except Exception:
            return {"available": False, "file_churn": {}, "co_changes": {}}

        churn: Counter[str] = Counter()
        co_changes: Counter[tuple[str, str]] = Counter()
        commits_analyzed = 0
        current_files: list[str] = []

        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("---COMMIT---"):
                if current_files:
                    unique_f = sorted(set(current_files))[:20]
                    for i in range(len(unique_f)):
                        for j in range(i + 1, len(unique_f)):
                            co_changes[(unique_f[i], unique_f[j])] += 1
                current_files = []
                commits_analyzed += 1
            else:
                churn[line] += 1
                current_files.append(line)

        if current_files:
            unique_f = sorted(set(current_files))[:20]
            for i in range(len(unique_f)):
                for j in range(i + 1, len(unique_f)):
                    co_changes[(unique_f[i], unique_f[j])] += 1

        top_co = [
            {"file_a": a, "file_b": b, "co_change_count": cnt}
            for (a, b), cnt in co_changes.most_common(30)
            if cnt >= 2
        ]
        return {
            "available": True,
            "commits_analyzed": commits_analyzed,
            "file_churn": dict(churn.most_common(40)),
            "co_changes": top_co,
        }

    PARSER_VERSION = "6.1.0"

    @classmethod
    def analyze_local_repository(
        cls,
        repo_path: str,
        change_keywords: list[str] | None = None,
        affected_modules: list[str] | None = None,
        max_files: int = 400,
        previous_cache: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        root = Path(repo_path).resolve()
        if not root.exists() or not root.is_dir():
            raise ValueError(f"Repository path does not exist or is not a directory: {repo_path}")

        files_analyzed: list[dict[str, Any]] = []
        test_files: list[str] = []
        api_endpoints: list[dict[str, str]] = []
        packages: dict[str, list[str]] = {"python": [], "npm": []}
        module_graph = nx.DiGraph()
        module_files: dict[str, list[str]] = defaultdict(list)
        prev_files = (
            (previous_cache or {}).get("files", {})
            if isinstance(previous_cache, dict) and previous_cache.get("parser_version") == cls.PARSER_VERSION
            else {}
        )
        new_file_cache: dict[str, dict[str, Any]] = {}
        cache_hits = 0
        cache_misses = 0

        req_txt = root / "backend" / "requirements.txt"
        if not req_txt.exists():
            req_txt = root / "requirements.txt"
        if req_txt.exists():
            packages["python"] = [
                ln.strip()
                for ln in req_txt.read_text(encoding="utf-8", errors="ignore").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]

        pkg_json = root / "package.json"
        if pkg_json.exists():
            try:
                pj = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore"))
                packages["npm"] = sorted(list((pj.get("dependencies") or {}).keys()))
            except (ValueError, TypeError):
                pass

        MAX_FILE_BYTES = 512_000
        MAX_DEPTH = 12
        SENSITIVE_PATTERNS = (".env", ".pem", ".key", "id_rsa", "credentials", "secret", "kaggle.json")

        for path in sorted(root.rglob("*")):
            if len(files_analyzed) >= max_files:
                break
            if any(part in IGNORE_DIRS for part in path.parts):
                continue
            if path.is_symlink():
                continue
            if not path.is_file():
                continue
            try:
                resolved_file = path.resolve()
                if root not in resolved_file.parents and resolved_file != root:
                    continue
            except OSError:
                continue
            rel = path.relative_to(root).as_posix()
            if len(Path(rel).parts) > MAX_DEPTH:
                continue
            low_name = path.name.lower()
            if any(pat in low_name for pat in SENSITIVE_PATTERNS):
                continue
            if path.suffix not in (".py", ".ts", ".tsx", ".js", ".jsx", ".sql"):
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            bucket = cls._module_bucket(rel)
            module_files[bucket].append(rel)
            module_graph.add_node(bucket)

            if cls._is_test_file(rel):
                test_files.append(rel)

            info: dict[str, Any] = {"path": rel, "module": bucket, "size_bytes": path.stat().st_size}
            try:
                content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                content_hash = ""
            cached_entry = prev_files.get(rel) if content_hash else None
            if path.suffix == ".py":
                if cached_entry and cached_entry.get("sha256") == content_hash and isinstance(cached_entry.get("parsed"), dict):
                    parsed = cached_entry["parsed"]
                    cache_hits += 1
                else:
                    parsed = cls._parse_python_file(path)
                    cache_misses += 1
                if content_hash:
                    new_file_cache[rel] = {"sha256": content_hash, "parsed": parsed}
                info.update(parsed)
                for rt in parsed["routes"]:
                    api_endpoints.append({"file": rel, "route": rt})
                for imp in parsed["imports"]:
                    target_bucket = cls._module_bucket(imp.replace(".", "/"))
                    if target_bucket != bucket:
                        module_graph.add_edge(bucket, target_bucket, evidence=rel)
            elif path.suffix in (".ts", ".tsx", ".js", ".jsx"):
                if cached_entry and cached_entry.get("sha256") == content_hash and isinstance(cached_entry.get("parsed"), dict):
                    parsed = cached_entry["parsed"]
                    cache_hits += 1
                else:
                    parsed = cls._parse_ts_file(path)
                    cache_misses += 1
                if content_hash:
                    new_file_cache[rel] = {"sha256": content_hash, "parsed": parsed}
                info.update(parsed)
                for imp in parsed["imports"]:
                    target_bucket = cls._module_bucket(imp)
                    if target_bucket != bucket:
                        module_graph.add_edge(bucket, target_bucket, evidence=rel)
            files_analyzed.append(info)

        churn_info = cls._git_churn(root)

        # Match change request keywords / modules to potentially affected files & rank tests
        kws = [k.lower() for k in (change_keywords or []) if k] + [m.lower() for m in (affected_modules or []) if m]
        matched_files = []
        matched_tests = []
        ranked_tests: list[dict[str, Any]] = []
        file_by_path = {f["path"]: f for f in files_analyzed}
        matched_buckets = set()
        if kws:
            for f in files_analyzed:
                rel_low = f["path"].lower()
                if any(k in rel_low or k == f["module"] for k in kws):
                    matched_files.append(f["path"])
                    matched_buckets.add(f["module"])
            for t in test_files:
                t_low = t.lower()
                t_info = file_by_path.get(t, {})
                t_imports = [str(imp).lower() for imp in t_info.get("imports", [])]
                kw_hits = [k for k in kws if k in t_low]
                import_hits = [b for b in matched_buckets if any(b in imp for imp in t_imports)]
                if import_hits or kw_hits:
                    matched_tests.append(t)
                    score = round(len(import_hits) * 2.0 + len(kw_hits) * 1.0, 2)
                    ranked_tests.append({
                        "test_file": t,
                        "score": score,
                        "evidence_type": "statically_linked" if import_hits else "keyword_matched",
                        "matched_modules": sorted(set(import_hits or kw_hits)),
                    })
        ranked_tests.sort(key=lambda x: (-x["score"], x["test_file"]))
        if not ranked_tests:
            ranked_tests = [
                {"test_file": t, "score": 0.1, "evidence_type": "suite_fallback", "matched_modules": []}
                for t in test_files[:25]
            ]

        avg_complexity = (
            round(sum(f.get("cyclomatic_approx", 1) for f in files_analyzed) / max(1, len(files_analyzed)), 2)
        )

        edges_out = [
            {"from": u, "to": v, "evidence_file": d.get("evidence")}
            for u, v, d in module_graph.edges(data=True)
        ]

        return {
            "repository_path": "workspace://.",
            "files_scanned": len(files_analyzed),
            "test_files_count": len(test_files),
            "api_endpoints_count": len(api_endpoints),
            "api_endpoints_sample": api_endpoints[:30],
            "packages": {
                "python_count": len(packages["python"]),
                "npm_count": len(packages["npm"]),
                "python_sample": packages["python"][:25],
                "npm_sample": packages["npm"][:25],
            },
            "modules_detected": {k: len(v) for k, v in module_files.items()},
            "dependency_edges": edges_out,
            "average_cyclomatic_complexity": avg_complexity,
            "git_churn": churn_info,
            "potentially_affected_files": matched_files[:40],
            "potentially_affected_tests": (matched_tests or test_files)[:25],
            "ranked_tests": ranked_tests[:25],
            "estimated_blast_radius_files": len(matched_files),
            "incremental_stats": {
                "parser_version": cls.PARSER_VERSION,
                "cache_hits": cache_hits,
                "cache_misses": cache_misses,
                "deleted_files": sorted(set(prev_files.keys()) - set(new_file_cache.keys()))[:40],
            },
            "file_cache": {"parser_version": cls.PARSER_VERSION, "files": new_file_cache},
            "confidence_and_limitations": {
                "analysis_type": "read_only_static_ast_and_git_churn",
                "limitations": [
                    "Static import and keyword matching only; dynamic runtime dispatch, reflection, and config-driven routing may not be captured.",
                    "No arbitrary code from the analyzed repository was executed.",
                ],
            },
        }
