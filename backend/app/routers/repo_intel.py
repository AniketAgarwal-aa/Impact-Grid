"""Repository Intelligence & Dependency Graph Router (v6.0)."""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.config import ROOT_DIR, get_settings
from ..database import get_db
from ..dependencies import get_current_user
from ..engines.github_intel import (
    fetch_branches,
    fetch_pull_detail_and_files,
    fetch_pulls,
    sanitize_github_error,
    validate_repo_full_name,
)
from ..engines.graph_engine import DependencyGraphEngine
from ..engines.repo_intel import RepositoryIntelligenceEngine
from ..models import RepositoryConnection, RepositorySnapshot, Requirement, SystemSetting, User
from ..services.authz import assert_project_access, assert_project_manage
from ..utils.encryption import decrypt_value, encrypt_value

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
            "ranked_tests": report.get("ranked_tests", []),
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


def _build_pr_impact_report(
    db: Session,
    project_id: int,
    pr_title: str,
    files: list[str],
    diff_text: str,
    extra_meta: dict | None = None,
) -> dict:
    changed_symbols = re.findall(
        r"^\+.*?\b(?:def|async def|class|function|export function|export const|interface|type|func|fn|struct|pub fn)\s+([A-Za-z0-9_]+)",
        diff_text,
        flags=re.MULTILINE,
    )
    affected_modules = sorted({RepositoryIntelligenceEngine._module_bucket(f) for f in files})
    api_changes = [f for f in files if "router" in f.lower() or "/api/" in f.lower()]
    migration_changes = [f for f in files if "alembic/versions" in f.lower() or "migration" in f.lower()]
    test_files_touched = [f for f in files if RepositoryIntelligenceEngine._is_test_file(f)]

    reqs = db.query(Requirement).filter(Requirement.project_id == project_id).all()
    matching_reqs = []
    search_tokens = {tok for f in files for tok in re.split(r"[/._-]+", f.lower()) if len(tok) >= 4}
    for r in reqs:
        r_text = f"{r.title} {r.description or ''}".lower()
        if any(tok in r_text for tok in search_tokens):
            matching_reqs.append({"id": r.id, "title": r.title})

    snap = (
        db.query(RepositorySnapshot)
        .filter(RepositorySnapshot.project_id == project_id)
        .order_by(RepositorySnapshot.created_at.desc())
        .first()
    )
    cochange_suggestions: list[str] = []
    confirmed_structural_deps: list[dict[str, str]] = []
    potentially_impacted_tests: list[str] = list(test_files_touched)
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
    if snap and snap.graph_json:
        try:
            edges = json.loads(snap.graph_json)
            for edge in edges:
                src = edge.get("from", "")
                dst = edge.get("to", "")
                if dst in files and src not in files:
                    confirmed_structural_deps.append({"dependent": src, "target": dst, "relation": edge.get("relation", "imports")})
                    if RepositoryIntelligenceEngine._is_test_file(src) and src not in potentially_impacted_tests:
                        potentially_impacted_tests.append(src)
        except (ValueError, TypeError):
            pass

    risks = []
    if migration_changes:
        risks.append("Database migration modified — verify downgrade path and PostgreSQL compatibility.")
    if api_changes and not test_files_touched:
        risks.append("API router modified without corresponding test file changes in this PR.")
    if any(m in ("authentication", "security", "payment") for m in affected_modules):
        risks.append("Security/payment-sensitive module touched — require security review.")

    out = {
        "project_id": project_id,
        "pr_title": pr_title,
        "directly_modified_files": files,
        "changed_files": files,
        "changed_symbols": list(dict.fromkeys(changed_symbols))[:30],
        "affected_modules": affected_modules,
        "confirmed_structural_dependencies": confirmed_structural_deps[:25],
        "historically_associated_files": sorted(set(cochange_suggestions))[:15],
        "cochange_suggestions": sorted(set(cochange_suggestions))[:15],
        "potentially_impacted_components": affected_modules,
        "potentially_impacted_tests": sorted(set(potentially_impacted_tests))[:20],
        "confirmed_runtime_behavior": [],
        "api_changes": api_changes,
        "migration_changes": migration_changes,
        "test_files_touched": test_files_touched,
        "matching_requirements": matching_reqs[:15],
        "engineering_risks": risks,
        "limitations": [
            "Static diff, AST dependency, and git co-change inspection only; does not execute PR code or guarantee runtime behavior.",
        ],
    }
    if extra_meta:
        out.update(extra_meta)
    return out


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

    return _build_pr_impact_report(db, data.project_id, data.pr_title, files, data.diff_text)


class GitHubRepoRegisterRequest(BaseModel):
    project_id: int
    repo_full_name: str = Field(min_length=3, max_length=200)
    default_branch: str = Field(default="main", min_length=1, max_length=120)
    token: str | None = None


class GitHubPRAnalyzeRequest(BaseModel):
    pr_number: int = Field(ge=1)


def _get_github_conn_and_token(db: Session, project_id: int) -> tuple[RepositoryConnection, str, str | None]:
    conn = (
        db.query(RepositoryConnection)
        .filter(
            RepositoryConnection.project_id == project_id,
            RepositoryConnection.source_type == "github",
        )
        .first()
    )
    if not conn:
        raise HTTPException(status_code=404, detail="No GitHub repository registered for this project")
    repo_name = conn.location.replace("github://", "", 1)
    token_setting = (
        db.query(SystemSetting)
        .filter(SystemSetting.key == f"github.token.project.{project_id}")
        .first()
    )
    token = decrypt_value(token_setting.value) if (token_setting and token_setting.value) else None
    if not token:
        token = get_settings().GITHUB_TOKEN or None
    return conn, repo_name, token


@router.post("/repo-intel/github/register")
async def register_github_repository(
    data: GitHubRepoRegisterRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_manage(db, current_user, data.project_id)
    try:
        repo_name = validate_repo_full_name(data.repo_full_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    conn = (
        db.query(RepositoryConnection)
        .filter(
            RepositoryConnection.project_id == data.project_id,
            RepositoryConnection.source_type == "github",
        )
        .first()
    )
    branch = data.default_branch.strip()
    if not conn:
        conn = RepositoryConnection(
            project_id=data.project_id,
            source_type="github",
            location=f"github://{repo_name}",
            default_branch=branch,
            created_by=current_user.id,
        )
        db.add(conn)
    else:
        conn.location = f"github://{repo_name}"
        conn.default_branch = branch

    setting_key = f"github.token.project.{data.project_id}"
    token_row = db.query(SystemSetting).filter(SystemSetting.key == setting_key).first()
    if data.token is not None:
        if data.token.strip():
            enc = encrypt_value(data.token.strip())
            if not token_row:
                token_row = SystemSetting(key=setting_key, value=enc)
                db.add(token_row)
            else:
                token_row.value = enc
        elif token_row:
            db.delete(token_row)
            token_row = None

    db.commit()
    db.refresh(conn)
    has_tok = bool((token_row and token_row.value) or get_settings().GITHUB_TOKEN)
    return {
        "id": conn.id,
        "project_id": data.project_id,
        "repo_full_name": repo_name,
        "default_branch": conn.default_branch,
        "has_token": has_tok,
    }


@router.get("/repo-intel/github/{project_id}/connection")
async def get_github_connection(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    conn = (
        db.query(RepositoryConnection)
        .filter(
            RepositoryConnection.project_id == project_id,
            RepositoryConnection.source_type == "github",
        )
        .first()
    )
    if not conn:
        return {"connected": False, "project_id": project_id}
    token_row = (
        db.query(SystemSetting)
        .filter(SystemSetting.key == f"github.token.project.{project_id}")
        .first()
    )
    return {
        "connected": True,
        "project_id": project_id,
        "repo_full_name": conn.location.replace("github://", "", 1),
        "default_branch": conn.default_branch or "main",
        "has_token": bool((token_row and token_row.value) or get_settings().GITHUB_TOKEN),
        "last_analyzed_at": conn.last_analyzed_at.isoformat() if conn.last_analyzed_at else None,
    }


@router.get("/repo-intel/github/{project_id}/branches")
async def list_github_branches(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    _, repo_name, token = _get_github_conn_and_token(db, project_id)
    try:
        branches = await fetch_branches(repo_name, token=token)
        return {"repo_full_name": repo_name, "branches": branches}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc


@router.get("/repo-intel/github/{project_id}/pulls")
async def list_github_pulls(
    project_id: int,
    state: str = "open",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    _, repo_name, token = _get_github_conn_and_token(db, project_id)
    try:
        pulls = await fetch_pulls(repo_name, state=state, token=token)
        return {"repo_full_name": repo_name, "pulls": pulls}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc


@router.post("/repo-intel/github/{project_id}/analyze-pr")
async def analyze_github_pr(
    project_id: int,
    data: GitHubPRAnalyzeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    conn, repo_name, token = _get_github_conn_and_token(db, project_id)
    try:
        pr_info = await fetch_pull_detail_and_files(repo_name, data.pr_number, token=token)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=sanitize_github_error(exc)) from exc

    lookup_files = list(dict.fromkeys(pr_info["changed_files"] + pr_info.get("previous_filenames", [])))
    report = _build_pr_impact_report(
        db,
        project_id,
        pr_info["pr_title"],
        lookup_files,
        pr_info["diff_text"],
        extra_meta={
            "source": "github_api",
            "repo_full_name": repo_name,
            "pr_number": pr_info["pr_number"],
            "commits_count": pr_info.get("commits_count", 0),
            "html_url": pr_info["html_url"],
            "base_ref": pr_info["base_ref"],
            "base_sha": pr_info["base_sha"],
            "head_ref": pr_info["head_ref"],
            "head_sha": pr_info["head_sha"],
            "file_categories": pr_info.get("file_categories", {}),
            "truncated_pages": pr_info.get("truncated_pages", False),
            "file_stats": pr_info["file_stats"],
        },
    )
    conn.last_analyzed_at = datetime.utcnow()
    snap = RepositorySnapshot(
        connection_id=conn.id,
        project_id=project_id,
        summary_json=json.dumps({
            "source": "github_pr",
            "repo_full_name": repo_name,
            "pr_number": pr_info["pr_number"],
            "files_changed": len(pr_info["changed_files"]),
            "modules_detected": report["affected_modules"],
        }),
        graph_json=json.dumps(report["confirmed_structural_dependencies"]),
        churn_json=json.dumps({"co_changes": [], "pr_head_sha": pr_info["head_sha"]}),
    )
    db.add(snap)
    db.commit()
    return {"snapshot_id": snap.id, **report}


class ArchitectureDiffRequest(BaseModel):
    project_id: int
    prev_edges: list[dict[str, Any]] | None = None
    curr_edges: list[dict[str, Any]] | None = None


@router.post("/repo-intel/architecture-diff")
async def diff_project_architecture(
    data: ArchitectureDiffRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, data.project_id)
    prev_e = data.prev_edges
    curr_e = data.curr_edges
    if prev_e is None or curr_e is None:
        snaps = (
            db.query(RepositorySnapshot)
            .filter(RepositorySnapshot.project_id == data.project_id)
            .order_by(RepositorySnapshot.created_at.desc())
            .limit(2)
            .all()
        )
        curr_e = json.loads(snaps[0].graph_json or "[]") if len(snaps) >= 1 else []
        prev_e = json.loads(snaps[1].graph_json or "[]") if len(snaps) >= 2 else []
    return {
        "project_id": data.project_id,
        **DependencyGraphEngine.diff_graphs(prev_e, curr_e),
    }


class PolicyCheckRequest(BaseModel):
    project_id: int
    rules: list[dict[str, str]] | None = None
    edges: list[dict[str, Any]] | None = None


@router.post("/repo-intel/policy-check")
async def check_architecture_policies(
    data: PolicyCheckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, data.project_id)
    edges = data.edges
    if edges is None:
        snap = (
            db.query(RepositorySnapshot)
            .filter(RepositorySnapshot.project_id == data.project_id)
            .order_by(RepositorySnapshot.created_at.desc())
            .first()
        )
        edges = json.loads(snap.graph_json or "[]") if snap else []
    return {
        "project_id": data.project_id,
        **DependencyGraphEngine.evaluate_policies(edges, rules=data.rules),
    }
