"""Requirements & Dependency Graph Router (v6.0)"""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..models import Requirement, RequirementDependency, User
from ..schemas import DependencyCreate, RequirementCreate, RequirementUpdate
from ..services.authz import (
    assert_project_access,
    assert_requirement_access,
    get_accessible_project_ids,
)
from ..utils.audit import log_audit

router = APIRouter(prefix="/api/requirements", tags=["Requirements"])


class DependencyCreateV6(DependencyCreate):
    weight: float = 1.0
    confidence: float = 1.0
    source: str = "manual"
    evidence: dict | None = None


@router.get("")
async def list_requirements(
    project_id: int | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(Requirement)
    if project_id is not None:
        assert_project_access(db, current_user, project_id)
        q = q.filter(Requirement.project_id == project_id)
    else:
        accessible_ids = get_accessible_project_ids(db, current_user)
        if accessible_ids is not None:
            if not accessible_ids:
                return []
            q = q.filter(Requirement.project_id.in_(accessible_ids))

    return [
        {
            "id": r.id,
            "project_id": r.project_id,
            "title": r.title,
            "description": r.description,
            "complexity": r.complexity,
            "dependency_level": r.dependency_level,
            "priority": r.priority,
            "status": r.status,
            "category": r.category,
            "estimated_hours": r.estimated_hours,
            "created_at": r.created_at,
        }
        for r in q.all()
    ]


@router.post("")
async def create_requirement(
    data: RequirementCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = assert_project_access(db, current_user, data.project_id)
    r = Requirement(**data.model_dump(), created_by=current_user.id)
    db.add(r)
    db.commit()
    db.refresh(r)
    log_audit(db, current_user.id, "CREATE", "requirement", r.id, company_id=project.company_id)
    return {"id": r.id, "message": "Requirement created"}


@router.put("/{req_id}")
async def update_requirement(
    req_id: int,
    data: RequirementUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = assert_requirement_access(db, current_user, req_id)
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(r, k, v)
    r.updated_at = datetime.utcnow()
    db.commit()
    log_audit(db, current_user.id, "UPDATE", "requirement", req_id)
    return {"message": "Updated"}


@router.delete("/{req_id}")
async def delete_requirement(
    req_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    r = assert_requirement_access(db, current_user, req_id)
    if current_user.role == "client" and r.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Clients can only delete requirements they created")
    db.delete(r)
    db.commit()
    log_audit(db, current_user.id, "DELETE", "requirement", req_id)
    return {"message": "Deleted"}


@router.get("/{req_id}/dependencies")
async def list_dependencies(
    req_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_requirement_access(db, current_user, req_id)
    deps = (
        db.query(RequirementDependency)
        .filter(
            (RequirementDependency.requirement_id == req_id)
            | (RequirementDependency.depends_on_id == req_id)
        )
        .all()
    )
    return [
        {
            "id": d.id,
            "requirement_id": d.requirement_id,
            "depends_on_id": d.depends_on_id,
            "dependency_type": d.dependency_type,
            "weight": float(d.weight or 1.0),
            "confidence": float(d.confidence or 1.0),
            "source": d.source or "manual",
            "evidence": json.loads(d.evidence) if d.evidence else None,
        }
        for d in deps
    ]


@router.post("/{req_id}/dependencies")
async def add_dependency(
    req_id: int,
    data: DependencyCreateV6,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if req_id == data.depends_on_id:
        raise HTTPException(status_code=400, detail="Requirement cannot depend on itself")
    req = assert_requirement_access(db, current_user, req_id)
    target = assert_requirement_access(db, current_user, data.depends_on_id)
    if req.project_id != target.project_id:
        raise HTTPException(status_code=400, detail="Dependencies must belong to the same project")

    existing = (
        db.query(RequirementDependency)
        .filter(
            RequirementDependency.requirement_id == req_id,
            RequirementDependency.depends_on_id == data.depends_on_id,
        )
        .first()
    )
    if existing:
        existing.dependency_type = data.dependency_type
        existing.weight = max(0.05, min(1.0, float(data.weight)))
        existing.confidence = max(0.05, min(1.0, float(data.confidence)))
        existing.source = data.source
        existing.evidence = json.dumps(data.evidence) if data.evidence else existing.evidence
        db.commit()
        return {"id": existing.id, "message": "Dependency updated"}

    dep = RequirementDependency(
        requirement_id=req_id,
        depends_on_id=data.depends_on_id,
        dependency_type=data.dependency_type,
        weight=max(0.05, min(1.0, float(data.weight))),
        confidence=max(0.05, min(1.0, float(data.confidence))),
        source=data.source,
        evidence=json.dumps(data.evidence) if data.evidence else None,
    )
    db.add(dep)
    db.commit()
    db.refresh(dep)
    return {"id": dep.id, "message": "Dependency added"}


@router.delete("/{req_id}/dependencies/{dep_id}")
async def remove_dependency(
    req_id: int,
    dep_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_requirement_access(db, current_user, req_id)
    dep = (
        db.query(RequirementDependency)
        .filter(
            RequirementDependency.id == dep_id,
            RequirementDependency.requirement_id == req_id,
        )
        .first()
    )
    if not dep:
        raise HTTPException(status_code=404, detail="Dependency not found")
    db.delete(dep)
    db.commit()
    return {"message": "Dependency removed"}
