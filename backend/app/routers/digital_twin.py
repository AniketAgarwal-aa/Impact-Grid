"""
Project Digital Twin, Time Machine, Requirement Quality & Safe Import Router (v6.0)
"""

import base64
import csv
import hashlib
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..engines.requirement_intel import RequirementQualityAnalyzer
from ..models import (
    ChangeRequest,
    ImpactAnalysis,
    Project,
    ProjectSnapshot,
    RepositorySnapshot,
    Requirement,
    RequirementDependency,
    User,
)
from ..services.authz import assert_project_access, assert_project_manage
from ..utils.audit import log_audit

router = APIRouter(prefix="/api/twin", tags=["Digital Twin & Requirement Intelligence"])


def _build_project_state(db: Session, project: Project) -> dict:
    reqs = (
        db.query(Requirement)
        .filter(Requirement.project_id == project.id)
        .order_by(Requirement.id.asc())
        .all()
    )
    req_ids = [r.id for r in reqs]
    deps = (
        db.query(RequirementDependency)
        .filter(RequirementDependency.requirement_id.in_(req_ids))
        .all()
        if req_ids
        else []
    )
    crs = (
        db.query(ChangeRequest)
        .filter(ChangeRequest.requirement_id.in_(req_ids))
        .order_by(ChangeRequest.id.asc())
        .all()
        if req_ids
        else []
    )
    latest_repo = (
        db.query(RepositorySnapshot)
        .filter(RepositorySnapshot.project_id == project.id)
        .order_by(RepositorySnapshot.created_at.desc())
        .first()
    )
    return {
        "engine_version": "6.0",
        "captured_at": datetime.utcnow().isoformat(),
        "project": {
            "id": project.id,
            "name": project.name,
            "budget": float(project.budget or 0),
            "initial_duration": int(project.initial_duration or 0),
            "team_size": int(project.team_size or 1),
            "stage": project.stage,
            "currency": project.currency,
            "status": project.status,
        },
        "requirements": [
            {
                "id": r.id,
                "title": r.title,
                "complexity": r.complexity,
                "priority": r.priority,
                "status": r.status,
            }
            for r in reqs
        ],
        "dependencies": [
            {
                "requirement_id": d.requirement_id,
                "depends_on_id": d.depends_on_id,
                "dependency_type": d.dependency_type,
            }
            for d in deps
        ],
        "change_requests": [
            {
                "id": c.id,
                "requirement_id": c.requirement_id,
                "status": c.status,
                "change_type": c.change_type,
                "baseline_applied": bool(c.baseline_applied),
            }
            for c in crs
        ],
        "latest_repo_snapshot_id": latest_repo.id if latest_repo else None,
    }


class SnapshotCreateRequest(BaseModel):
    label: str = Field(min_length=2, max_length=120)
    trigger: str = "manual"


class RequirementQualityRequest(BaseModel):
    project_id: int | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str = ""


class RequirementImportItem(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    complexity: str = "medium"
    priority: str = "medium"


class RequirementImportRequest(BaseModel):
    format: str = "json"  # json | csv | xlsx
    dry_run: bool = True
    items: list[RequirementImportItem] = []
    csv_text: str = ""
    xlsx_base64: str = ""


@router.post("/projects/{project_id}/snapshots")
async def create_project_snapshot(
    project_id: int,
    data: SnapshotCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = assert_project_manage(db, current_user, project_id)
    state = _build_project_state(db, project)
    raw_json = json.dumps(state, sort_keys=True)
    state_hash = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()

    snap = ProjectSnapshot(
        project_id=project.id,
        label=data.label,
        trigger=data.trigger,
        snapshot_json=raw_json,
        state_hash=state_hash,
        created_by=current_user.id,
    )
    db.add(snap)
    db.commit()
    db.refresh(snap)
    log_audit(db, current_user.id, "CREATE", "project_snapshot", snap.id)
    return {
        "id": snap.id,
        "project_id": snap.project_id,
        "label": snap.label,
        "trigger": snap.trigger,
        "state_hash": snap.state_hash,
        "created_at": snap.created_at,
        "state": state,
    }


@router.get("/projects/{project_id}/snapshots")
async def list_project_snapshots(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    snaps = (
        db.query(ProjectSnapshot)
        .filter(ProjectSnapshot.project_id == project_id)
        .order_by(ProjectSnapshot.created_at.asc(), ProjectSnapshot.id.asc())
        .all()
    )
    return [
        {
            "id": s.id,
            "project_id": s.project_id,
            "label": s.label,
            "trigger": s.trigger,
            "state_hash": s.state_hash,
            "created_at": s.created_at,
            "summary": json.loads(s.snapshot_json).get("project"),
            "requirements_count": len(json.loads(s.snapshot_json).get("requirements", [])),
            "dependencies_count": len(json.loads(s.snapshot_json).get("dependencies", [])),
        }
        for s in snaps
    ]


@router.get("/projects/{project_id}/snapshots/compare")
async def compare_project_snapshots(
    project_id: int,
    from_id: int = Query(...),
    to_id: int = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    s1 = db.query(ProjectSnapshot).filter(ProjectSnapshot.id == from_id, ProjectSnapshot.project_id == project_id).first()
    s2 = db.query(ProjectSnapshot).filter(ProjectSnapshot.id == to_id, ProjectSnapshot.project_id == project_id).first()
    if not s1 or not s2:
        raise HTTPException(404, "Snapshot not found for this project")

    d1 = json.loads(s1.snapshot_json)
    d2 = json.loads(s2.snapshot_json)
    p1, p2 = d1["project"], d2["project"]

    r1_ids = {r["id"] for r in d1.get("requirements", [])}
    r2_ids = {r["id"] for r in d2.get("requirements", [])}

    return {
        "from_snapshot": {"id": s1.id, "label": s1.label, "created_at": s1.created_at},
        "to_snapshot": {"id": s2.id, "label": s2.label, "created_at": s2.created_at},
        "budget_delta": round(p2["budget"] - p1["budget"], 2),
        "duration_delta_days": p2["initial_duration"] - p1["initial_duration"],
        "team_size_delta": p2["team_size"] - p1["team_size"],
        "added_requirement_ids": sorted(list(r2_ids - r1_ids)),
        "removed_requirement_ids": sorted(list(r1_ids - r2_ids)),
        "dependency_count_delta": len(d2.get("dependencies", [])) - len(d1.get("dependencies", [])),
    }


@router.get("/projects/{project_id}/stale-analyses")
async def detect_stale_analyses(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = assert_project_access(db, current_user, project_id)
    reqs = db.query(Requirement).filter(Requirement.project_id == project_id).all()
    req_ids = [r.id for r in reqs]
    if not req_ids:
        return {"project_id": project_id, "stale_analyses": []}

    crs = db.query(ChangeRequest).filter(ChangeRequest.requirement_id.in_(req_ids)).all()
    cr_ids = [c.id for c in crs]
    if not cr_ids:
        return {"project_id": project_id, "stale_analyses": []}

    analyses = (
        db.query(ImpactAnalysis)
        .filter(ImpactAnalysis.change_request_id.in_(cr_ids))
        .order_by(ImpactAnalysis.created_at.desc())
        .all()
    )
    curr_budget = float(project.budget or 0)
    stale = []
    for a in analyses:
        reasons = []
        if a.cost_original is not None and abs(float(a.cost_original) - curr_budget) > 0.01:
            reasons.append(f"Project budget changed from {float(a.cost_original)} to {curr_budget}")
        if a.time_original is not None and project.initial_duration and a.time_original != project.initial_duration:
            reasons.append(f"Project duration changed from {a.time_original} to {project.initial_duration} days")
        if reasons:
            stale.append({
                "analysis_id": a.id,
                "change_request_id": a.change_request_id,
                "reasons": reasons,
                "created_at": a.created_at,
            })
    return {"project_id": project_id, "stale_analyses": stale}


@router.post("/requirements/analyze-quality")
async def analyze_requirement_quality(
    data: RequirementQualityRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing: list[dict] = []
    if data.project_id:
        assert_project_access(db, current_user, data.project_id)
        reqs = db.query(Requirement).filter(Requirement.project_id == data.project_id).all()
        existing = [{"id": r.id, "title": r.title, "description": r.description or ""} for r in reqs]
    return RequirementQualityAnalyzer.analyze_single(data.title, data.description, existing)


@router.get("/projects/{project_id}/requirements/quality-audit")
async def audit_project_requirements(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    reqs = db.query(Requirement).filter(Requirement.project_id == project_id).all()
    req_dicts = [{"id": r.id, "title": r.title, "description": r.description or ""} for r in reqs]
    results = []
    for i, r in enumerate(req_dicts):
        others = req_dicts[:i] + req_dicts[i + 1:]
        audit = RequirementQualityAnalyzer.analyze_single(r["title"], r["description"], others)
        results.append({"requirement_id": r["id"], "title": r["title"], **audit})
    avg_score = round(sum(x["quality_score"] for x in results) / max(1, len(results)), 1)
    return {"project_id": project_id, "average_quality_score": avg_score, "requirements": results}


@router.post("/projects/{project_id}/requirements/import")
async def import_project_requirements(
    project_id: int,
    data: RequirementImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_manage(db, current_user, project_id)
    parsed_items: list[RequirementImportItem] = []

    if data.format == "csv":
        if len(data.csv_text.encode("utf-8", errors="ignore")) > 256_000:
            raise HTTPException(400, "CSV import payload exceeds 256 KB limit")
        reader = csv.DictReader(io.StringIO(data.csv_text))
        for row in reader:
            title = (row.get("title") or "").strip()
            if not title:
                continue
            parsed_items.append(
                RequirementImportItem(
                    title=title[:200],
                    description=(row.get("description") or "").strip(),
                    complexity=(row.get("complexity") or "medium").strip().lower(),
                    priority=(row.get("priority") or "medium").strip().lower(),
                )
            )
    elif data.format == "xlsx":
        if not data.xlsx_base64:
            raise HTTPException(400, "xlsx_base64 is required for XLSX import")
        try:
            raw_bytes = base64.b64decode(data.xlsx_base64, validate=True)
        except Exception as exc:
            raise HTTPException(400, "Invalid base64 XLSX payload") from exc
        if len(raw_bytes) > 512_000:
            raise HTTPException(400, "XLSX import payload exceeds 512 KB limit")
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            rows_iter = ws.iter_rows(values_only=True)
            header = [str(c or "").strip().lower() for c in next(rows_iter, [])]
            if "title" not in header:
                raise HTTPException(400, "XLSX must include a 'title' column header")
            idx_title = header.index("title")
            idx_desc = header.index("description") if "description" in header else None
            idx_comp = header.index("complexity") if "complexity" in header else None
            idx_prio = header.index("priority") if "priority" in header else None
            for count, row in enumerate(rows_iter):
                if count >= 500:
                    break
                if idx_title >= len(row) or not row[idx_title]:
                    continue
                title = str(row[idx_title]).strip()
                if not title:
                    continue
                parsed_items.append(
                    RequirementImportItem(
                        title=title[:200],
                        description=str(row[idx_desc] or "").strip() if idx_desc is not None and idx_desc < len(row) else "",
                        complexity=str(row[idx_comp] or "medium").strip().lower() if idx_comp is not None and idx_comp < len(row) else "medium",
                        priority=str(row[idx_prio] or "medium").strip().lower() if idx_prio is not None and idx_prio < len(row) else "medium",
                    )
                )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, f"Failed to parse XLSX workbook: {exc}") from exc
    else:
        parsed_items = data.items[:200]

    existing_titles = {
        (r.title or "").strip().lower()
        for r in db.query(Requirement).filter(Requirement.project_id == project_id).all()
    }

    to_create = []
    skipped_duplicates = []
    seen_batch = set()
    for item in parsed_items:
        norm = item.title.strip().lower()
        if norm in existing_titles or norm in seen_batch:
            skipped_duplicates.append(item.title)
            continue
        seen_batch.add(norm)
        to_create.append(item)

    if data.dry_run:
        return {
            "dry_run": True,
            "would_create_count": len(to_create),
            "skipped_duplicates_count": len(skipped_duplicates),
            "skipped_duplicates": skipped_duplicates[:20],
            "preview": [i.model_dump() for i in to_create[:20]],
        }

    created_ids = []
    for item in to_create:
        req = Requirement(
            project_id=project_id,
            title=item.title,
            description=item.description,
            complexity=item.complexity if item.complexity in ("low", "medium", "high", "very_high") else "medium",
            priority=item.priority if item.priority in ("low", "medium", "high", "critical") else "medium",
            created_by=current_user.id,
        )
        db.add(req)
        db.flush()
        created_ids.append(req.id)
    db.commit()
    log_audit(db, current_user.id, "IMPORT", "requirement", project_id, new_values={"created": len(created_ids)})
    return {
        "dry_run": False,
        "created_count": len(created_ids),
        "created_ids": created_ids,
        "skipped_duplicates_count": len(skipped_duplicates),
    }
