"""Change Requests Router (v6.0) — Tenant-isolated with idempotent baseline protection."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, require_pm_or_admin
from ..models import ChangeRequest, ImpactAnalysis, Notification, Project, Requirement, User
from ..schemas import ApprovalRequest
from ..services.authz import (
    assert_change_request_access,
    assert_project_manage,
    get_accessible_project_ids,
)
from ..utils.audit import log_audit
from ..utils.email import send_decision_email

router = APIRouter(prefix="/api/change-requests", tags=["Change Requests"])


def _apply_approved_baseline_once(db: Session, cr: ChangeRequest) -> bool:
    """Apply estimated impact to project baseline at most once per approved change request."""
    if cr.baseline_applied:
        return False
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if not req:
        return False
    project = db.query(Project).filter(Project.id == req.project_id).first()
    if not project:
        return False
    analysis = (
        db.query(ImpactAnalysis)
        .filter(ImpactAnalysis.change_request_id == cr.id)
        .order_by(ImpactAnalysis.created_at.desc())
        .first()
    )
    if analysis:
        cost_inc = float(analysis.cost_increase or 0)
        time_inc = int(analysis.time_increase or 0)
        current_budget = float(project.budget or 0)
        project.budget = round(current_budget + cost_inc, 2)
        project.initial_duration = max(1, int(project.initial_duration or 30) + time_inc)
        project.cost_per_day = round(float(project.budget) / max(1, project.initial_duration), 2)
        project.updated_at = datetime.utcnow()
    cr.baseline_applied = True
    cr.baseline_applied_at = datetime.utcnow()
    return True


def _revert_baseline_if_applied(db: Session, cr: ChangeRequest) -> bool:
    """Revert previously applied baseline delta if an approval is overruled to rejected."""
    if not cr.baseline_applied:
        return False
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if not req:
        return False
    project = db.query(Project).filter(Project.id == req.project_id).first()
    if not project:
        return False
    analysis = (
        db.query(ImpactAnalysis)
        .filter(ImpactAnalysis.change_request_id == cr.id)
        .order_by(ImpactAnalysis.created_at.desc())
        .first()
    )
    if analysis:
        cost_inc = float(analysis.cost_increase or 0)
        time_inc = int(analysis.time_increase or 0)
        project.budget = max(0.0, round(float(project.budget or 0) - cost_inc, 2))
        project.initial_duration = max(1, int(project.initial_duration or 30) - time_inc)
        project.cost_per_day = round(float(project.budget) / max(1, project.initial_duration), 2)
        project.updated_at = datetime.utcnow()
    cr.baseline_applied = False
    cr.baseline_applied_at = None
    return True


@router.get("")
async def list_change_requests(
    status: str = Query(""),
    project_id: int | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    accessible_pids = get_accessible_project_ids(db, current_user)
    q = db.query(ChangeRequest).join(Requirement, Requirement.id == ChangeRequest.requirement_id)

    if accessible_pids is not None:
        if not accessible_pids:
            return []
        q = q.filter(Requirement.project_id.in_(accessible_pids))

    if project_id is not None:
        if accessible_pids is not None and project_id not in accessible_pids:
            raise HTTPException(status_code=403, detail="Access denied")
        q = q.filter(Requirement.project_id == project_id)

    if status:
        q = q.filter(ChangeRequest.status == status)

    if current_user.role == "client":
        q = q.filter(ChangeRequest.submitted_by == current_user.id)

    crs = q.order_by(ChangeRequest.created_at.desc()).limit(100).all()
    result = []
    for cr in crs:
        req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
        submitter = db.query(User).filter(User.id == cr.submitted_by).first() if cr.submitted_by else None
        analysis = (
            db.query(ImpactAnalysis)
            .filter(ImpactAnalysis.change_request_id == cr.id)
            .order_by(ImpactAnalysis.created_at.desc())
            .first()
        )
        result.append(
            {
                "id": cr.id,
                "status": cr.status,
                "change_type": cr.change_type,
                "priority": cr.priority,
                "complexity": cr.complexity,
                "description": cr.description,
                "justification": cr.justification,
                "affected_modules": json.loads(cr.affected_modules or "[]"),
                "requirement_id": cr.requirement_id,
                "project_id": req.project_id if req else None,
                "requirement_title": req.title if req else None,
                "submitted_by": cr.submitted_by,
                "submitter_name": submitter.full_name if submitter else None,
                "submitted_at": cr.submitted_at,
                "approval_comment": cr.approval_comment,
                "rejection_reason": cr.rejection_reason,
                "baseline_applied": bool(cr.baseline_applied),
                "created_at": cr.created_at,
                "analysis_id": analysis.id if analysis else None,
            }
        )
    return result


@router.get("/{cr_id}")
async def get_change_request(
    cr_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cr = assert_change_request_access(db, current_user, cr_id)
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    analysis = (
        db.query(ImpactAnalysis)
        .filter(ImpactAnalysis.change_request_id == cr_id)
        .order_by(ImpactAnalysis.created_at.desc())
        .first()
    )
    return {
        "id": cr.id,
        "status": cr.status,
        "change_type": cr.change_type,
        "priority": cr.priority,
        "complexity": cr.complexity,
        "description": cr.description,
        "justification": cr.justification,
        "expected_benefits": cr.expected_benefits,
        "risks": cr.risks,
        "affected_modules": json.loads(cr.affected_modules or "[]"),
        "requirement_id": cr.requirement_id,
        "project_id": req.project_id if req else None,
        "requirement_title": req.title if req else None,
        "submitted_by": cr.submitted_by,
        "submitted_at": cr.submitted_at,
        "approval_comment": cr.approval_comment,
        "rejection_reason": cr.rejection_reason,
        "approval_date": cr.approval_date,
        "baseline_applied": bool(cr.baseline_applied),
        "created_at": cr.created_at,
        "analysis_id": analysis.id if analysis else None,
    }


@router.post("/{cr_id}/submit")
async def submit_change_request(
    cr_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cr = assert_change_request_access(db, current_user, cr_id)
    if current_user.role != "client":
        raise HTTPException(status_code=403, detail="Only clients can submit change requests")
    if cr.submitted_by and cr.submitted_by != current_user.id:
        raise HTTPException(status_code=403, detail="You can only submit your own change requests")
    if cr.status not in ("draft", "rejected", "analyzed"):
        raise HTTPException(400, f"Cannot submit from status: {cr.status}")

    cr.status = "submitted"
    cr.submitted_at = datetime.utcnow()
    db.commit()
    log_audit(db, current_user.id, "SUBMIT", "change_request", cr_id)
    return {"message": "Change request submitted for approval"}


@router.post("/{cr_id}/approve")
async def approve_change_request(
    cr_id: int,
    data: ApprovalRequest,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    cr = assert_change_request_access(db, current_user, cr_id)
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if req:
        assert_project_manage(db, current_user, req.project_id)

    if cr.status == "approved":
        return {"message": "Already approved", "baseline_applied": bool(cr.baseline_applied)}
    if cr.status not in ("submitted", "analyzed", "under_review"):
        raise HTTPException(400, "Only submitted or analyzed requests can be approved")

    cr.status = "approved"
    cr.approved_by = current_user.id
    cr.approval_comment = data.comment
    cr.approval_date = datetime.utcnow()
    applied = _apply_approved_baseline_once(db, cr)
    db.commit()

    if cr.submitted_by:
        submitter = db.query(User).filter(User.id == cr.submitted_by).first()
        if submitter:
            project_link = f"/projects/{req.project_id}" if req else "/projects"
            db.add(
                Notification(
                    user_id=cr.submitted_by,
                    type="approval",
                    title="Change Request Approved",
                    message=f"Your change request has been approved by {current_user.full_name}",
                    link=project_link,
                )
            )
            db.commit()
            send_decision_email(
                submitter.email,
                cr_id,
                cr.description[:100],
                "approved",
                data.comment or "",
            )
    log_audit(db, current_user.id, "APPROVE", "change_request", cr_id, details=f"baseline_applied={applied}")
    return {"message": "Approved", "baseline_applied": bool(cr.baseline_applied)}


@router.post("/{cr_id}/overrule")
async def overrule_change_request(
    cr_id: int,
    data: ApprovalRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admins can overrule decisions")
    cr = db.query(ChangeRequest).filter(ChangeRequest.id == cr_id).first()
    if not cr:
        raise HTTPException(404, "Not found")
    action = (data.comment or "approve").lower()
    if "reject" in action:
        cr.status = "rejected"
        cr.rejection_reason = data.comment
        _revert_baseline_if_applied(db, cr)
    else:
        cr.status = "approved"
        cr.approval_comment = data.comment
        _apply_approved_baseline_once(db, cr)
    cr.approved_by = current_user.id
    cr.approval_date = datetime.utcnow()
    db.commit()

    if cr.submitted_by:
        submitter = db.query(User).filter(User.id == cr.submitted_by).first()
        if submitter:
            req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
            project_link = f"/projects/{req.project_id}" if req else "/projects"
            db.add(
                Notification(
                    user_id=cr.submitted_by,
                    type="approval" if cr.status == "approved" else "rejection",
                    title=f"Change Request {'Approved' if cr.status == 'approved' else 'Rejected'} (Overruled)",
                    message=f"Your change request decision was overruled to {cr.status} by {current_user.full_name}: {data.comment or 'No reason given'}",
                    link=project_link,
                )
            )
            db.commit()
            send_decision_email(
                submitter.email,
                cr_id,
                cr.description[:100],
                cr.status,
                data.comment or "Overruled by admin",
            )

    log_audit(db, current_user.id, "OVERRULE", "change_request", cr_id)
    return {"message": f"Decision overruled — status set to {cr.status}", "baseline_applied": bool(cr.baseline_applied)}


@router.post("/{cr_id}/reject")
async def reject_change_request(
    cr_id: int,
    data: ApprovalRequest,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    cr = assert_change_request_access(db, current_user, cr_id)
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if req:
        assert_project_manage(db, current_user, req.project_id)
    if cr.status not in ("submitted", "analyzed", "under_review"):
        raise HTTPException(400, "Only submitted or analyzed requests can be rejected")

    cr.status = "rejected"
    cr.approved_by = current_user.id
    cr.rejection_reason = data.comment
    cr.approval_date = datetime.utcnow()
    # Rejected changes never modify approved project baselines
    db.commit()

    if cr.submitted_by:
        submitter = db.query(User).filter(User.id == cr.submitted_by).first()
        if submitter:
            project_link = f"/projects/{req.project_id}" if req else "/projects"
            db.add(
                Notification(
                    user_id=cr.submitted_by,
                    type="rejection",
                    title="Change Request Rejected",
                    message=f"Your change request was rejected: {data.comment or 'No reason given'}",
                    link=project_link,
                )
            )
            db.commit()
            send_decision_email(
                submitter.email,
                cr_id,
                cr.description[:100],
                "rejected",
                data.comment or "",
            )
    log_audit(db, current_user.id, "REJECT", "change_request", cr_id)
    return {"message": "Rejected"}
