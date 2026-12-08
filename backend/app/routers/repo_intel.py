"""Repository Intelligence & Dependency Graph Router (v6.0)."""

import json
import re
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import ROOT_DIR, get_settings
from ..database import get_db
from ..dependencies import get_current_user
from ..engines.graph_engine import DependencyGraphEngine
from ..engines.repo_intel import RepositoryIntelligenceEngine
from ..models import RepositoryConnection, RepositorySnapshot, Requirement, User
from ..services.authz import assert_project_access, assert_project_manage

router = APIRouter(prefix="/api", tags=["Graph & Repository Intelligence"])


class RepoAnalyzeRequest(BaseModel):
    project_id: int
    repo_path: str | None = None
    change_keywords: list[str] = []
    affected_modules: list[str] = []


def _resolve_safe_repo_path(raw_path: str | None) -> tuple[Path, str]:
    """Resolve local repository path safely within ROOT_DIR; blocked in production unless explicitly enabled."""
    cfg = get_settings()
    if raw_path:
        if cfg.is_production and not cfg.ENABLE_LOCAL_REPO_SCAN:
            raise HTTPException(
                status_code=403,
                detail="Arbitrary local filesystem paths are disabled in production.",
            )
        if ".." in Path(raw_path).parts:
            raise HTTPException(status_code=403, detail="Path traversal is not permitted.")
        raw_p = Path(raw_path).expanduser()
        if raw_p.is_symlink():
            raise HTTPException(status_code=403, detail="Symlink repository roots are not permitted.")
        candidate = raw_p.resolve()
        root_resolved = ROOT_DIR.resolve()
        if candidate != root_resolved and root_resolved not in candidate.parents:
            raise HTTPException(
                status_code=403,
                detail="Local repository inspection is restricted to the active workspace.",
            )
        if not candidate.exists() or not candidate.is_dir():
            raise HTTPException(status_code=400, detail="Repository path does not exist")
        rel_label = "." if candidate == root_resolved else candidate.relative_to(root_resolved).as_posix()
        return candidate, f"workspace://{rel_label}"
    return ROOT_DIR.resolve(), "workspace://."


@router.get("/graph/project/{project_id}")
async def get_project_dependency_graph(
    project_id: int,
    requirement_id: int | None = None,
    modules: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    mod_list = [m.strip() for m in modules.split(",") if m.strip()]
    result = DependencyGraphEngine.analyze_change_propagation(
        db=db,
        project_id=project_id,
        requirement_id=requirement_id,
        affected_modules=mod_list,
    )
    req_graph, provenance = DependencyGraphEngine.build_project_graph(db, project_id)
    nodes = [
        {"id": n, **{k: v for k, v in d.items()}}
        for n, d in req_graph.nodes(data=True)
    ]
    edges = [
        {"from": u, "to": v, **{k: v2 for k, v2 in d.items()}}
        for u, v, d in req_graph.edges(data=True)
    ]
    return {
        "project_id": project_id,
        "nodes": nodes,
        "edges": edges,
        "provenance": provenance,
        "propagation": result,
    }


@router.post("/repo-intel/analyze")
async def analyze_repository(
    data: RepoAnalyzeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_manage(db, current_user, data.project_id)
    safe_path, redacted_location = _resolve_safe_repo_path(data.repo_path)

    report = RepositoryIntelligenceEngine.analyze_local_repository(
        str(safe_path),
        change_keywords=data.change_keywords,
        affected_modules=data.affected_modules,
    )

    conn = (
        db.query(RepositoryConnection)
        .filter(RepositoryConnection.project_id == data.project_id)
        .first()
    )
    if not conn:
        conn = RepositoryConnection(
            project_id=data.project_id,
            source_type="local",
            location=redacted_location,
            created_by=current_user.id,
        )
        db.add(conn)
        db.flush()
    conn.location = redacted_location
    conn.last_analyzed_at = datetime.utcnow()

    snap = RepositorySnapshot(
        connection_id=conn.id,
        project_id=data.project_id,
        summary_json=json.dumps({
            "files_scanned": report["files_scanned"],
            "test_files_count": report["test_files_count"],
            "api_endpoints_count": report["api_endpoints_count"],
            "modules_detected": report["modules_detected"],
            "average_cyclomatic_complexity": report["average_cyclomatic_complexity"],
        }),
        graph_json=json.dumps(report["dependency_edges"]),
        churn_json=json.dumps(report["git_churn"]),
    )
    db.add(snap)
    db.commit()
    return {"snapshot_id": snap.id, **report}


@router.get("/repo-intel/project/{project_id}")
async def get_latest_repository_snapshot(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    snap = (
        db.query(RepositorySnapshot)
        .filter(RepositorySnapshot.project_id == project_id)
        .order_by(RepositorySnapshot.created_at.desc())
        .first()
    )
    if not snap:
        return {"project_id": project_id, "snapshot": None}
    return {
        "project_id": project_id,
        "snapshot": {
            "id": snap.id,
            "summary": json.loads(snap.summary_json),
            "dependency_edges": json.loads(snap.graph_json),
            "git_churn": json.loads(snap.churn_json or "{}"),
            "created_at": snap.created_at.isoformat() if snap.created_at else None,
        },
    }


class PRAnalyzeRequest(BaseModel):
    project_id: int
    pr_title: str = ""
    changed_files: list[str] = []
    diff_text: str = ""


@router.post("/repo-intel/analyze-pr")
async def analyze_pull_request_impact(
    data: PRAnalyzeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Analyze a proposed PR's changed files/diff against project modules, requirements, tests, and co-change history."""
    assert_project_access(db, current_user, data.project_id)

    files = list(dict.fromkeys(f.strip() for f in data.changed_files if f.strip()))
    if data.diff_text:
        for m in re.findall(r"^\+\+\+ b/(.+)$", data.diff_text, flags=re.MULTILINE):
            if m.strip() not in files:
                files.append(m.strip())

    changed_symbols = re.findall(r"^\+.*?\b(?:def|async def|class|function|export function|export const)\s+([A-Za-z0-9_]+)", data.diff_text, flags=re.MULTILINE)
    affected_modules = sorted({RepositoryIntelligenceEngine._module_bucket(f) for f in files})
    api_changes = [f for f in files if "router" in f.lower() or "/api/" in f.lower()]
    migration_changes = [f for f in files if "alembic/versions" in f.lower() or "migration" in f.lower()]
    test_files_touched = [f for f in files if RepositoryIntelligenceEngine._is_test_file(f)]

    reqs = db.query(Requirement).filter(Requirement.project_id == data.project_id).all()
    matching_reqs = []
    search_tokens = {tok for f in files for tok in re.split(r"[/._-]+", f.lower()) if len(tok) >= 4}
    for r in reqs:
        r_text = f"{r.title} {r.description or ''}".lower()
        if any(tok in r_text for tok in search_tokens):
            matching_reqs.append({"id": r.id, "title": r.title})

    snap = (
        db.query(RepositorySnapshot)
        .filter(RepositorySnapshot.project_id == data.project_id)
        .order_by(RepositorySnapshot.created_at.desc())
        .first()
    )
    cochange_suggestions = []
    if snap and snap.churn_json:
        try:
            churn = json.loads(snap.churn_json)
            for edge in churn.get("co_changes", []):
                if edge["file_a"] in files and edge["file_b"] not in files:
                    cochange_suggestions.append(edge["file_b"])
                elif edge["file_b"] in files and edge["file_a"] not in files:
                    cochange_suggestions.append(edge["file_a"])
        except (ValueError, TypeError):
            pass

    risks = []
    if migration_changes:
        risks.append("Database migration modified — verify downgrade path and PostgreSQL compatibility.")
    if api_changes and not test_files_touched:
        risks.append("API router modified without corresponding test file changes in this PR.")
    if any(m in ("authentication", "security", "payment") for m in affected_modules):
        risks.append("Security/payment-sensitive module touched — require security review.")

    return {
        "project_id": data.project_id,
        "pr_title": data.pr_title,
        "changed_files": files,
        "changed_symbols": changed_symbols[:30],
        "affected_modules": affected_modules,
        "api_changes": api_changes,
        "migration_changes": migration_changes,
        "test_files_touched": test_files_touched,
        "matching_requirements": matching_reqs[:15],
        "cochange_suggestions": sorted(set(cochange_suggestions))[:15],
        "engineering_risks": risks,
        "limitations": [
            "Static diff and co-change inspection only; does not execute PR code or guarantee runtime behavior.",
        ],
    }
