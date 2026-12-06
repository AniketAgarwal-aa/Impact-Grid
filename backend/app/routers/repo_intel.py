"""Repository Intelligence & Dependency Graph Router (v6.0)."""

import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import ROOT_DIR
from ..database import get_db
from ..dependencies import get_current_user
from ..engines.graph_engine import DependencyGraphEngine
from ..engines.repo_intel import RepositoryIntelligenceEngine
from ..models import RepositoryConnection, RepositorySnapshot, User
from ..services.authz import assert_project_access, assert_project_manage

router = APIRouter(prefix="/api", tags=["Graph & Repository Intelligence"])


class RepoAnalyzeRequest(BaseModel):
    project_id: int
    repo_path: str | None = None
    change_keywords: list[str] = []
    affected_modules: list[str] = []


def _resolve_safe_repo_path(raw_path: str | None) -> Path:
    """Resolve local repository path safely within allowed workspace roots."""
    if not raw_path:
        return ROOT_DIR
    candidate = Path(raw_path).expanduser().resolve()
    allowed_roots = [ROOT_DIR.resolve(), ROOT_DIR.parent.resolve()]
    if not any(candidate == r or r in candidate.parents for r in allowed_roots):
        raise HTTPException(
            status_code=403,
            detail="Local repository inspection is restricted to workspace directories.",
        )
    if not candidate.exists() or not candidate.is_dir():
        raise HTTPException(status_code=400, detail="Repository path does not exist")
    return candidate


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
    safe_path = _resolve_safe_repo_path(data.repo_path)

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
            location=str(safe_path),
            created_by=current_user.id,
        )
        db.add(conn)
        db.flush()
    conn.location = str(safe_path)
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
