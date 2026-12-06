"""Reports router (v6.0) — Tenant-isolated reports with CSV, XLSX, and PDF exports."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, require_pm_or_admin
from ..models import (
    ChangeRequest,
    ImpactAnalysis,
    Project,
    ProjectAssignment,
    Requirement,
    User,
)
from ..services.authz import (
    assert_analysis_access,
    assert_project_access,
    get_accessible_project_ids,
)
from ..services.exports import (
    export_analysis_csv,
    export_analysis_pdf,
    export_analysis_xlsx,
    export_project_report_csv,
    export_project_report_pdf,
    export_project_report_xlsx,
)
from .analysis import _load_analysis

router = APIRouter(prefix="/api/reports", tags=["Reports"])


def _build_project_report(project_id: int, db: Session) -> dict:
    p = db.query(Project).filter(Project.id == project_id).first()
    if not p:
        raise HTTPException(404, "Project not found")
    reqs = db.query(Requirement).filter(Requirement.project_id == project_id).all()
    req_ids = [r.id for r in reqs]
    crs = db.query(ChangeRequest).filter(ChangeRequest.requirement_id.in_(req_ids)).all() if req_ids else []
    cr_ids = [c.id for c in crs]
    analyses = db.query(ImpactAnalysis).filter(ImpactAnalysis.change_request_id.in_(cr_ids)).all() if cr_ids else []
    total_cost = sum(float(a.cost_increase or 0) for a in analyses)
    total_time = sum(int(a.time_increase or 0) for a in analyses)
    avg_risk = sum(int(a.risk_score or 0) for a in analyses) / len(analyses) if analyses else 0
    members = db.query(ProjectAssignment).filter(ProjectAssignment.project_id == project_id).count()
    return {
        "generated_at": datetime.utcnow().isoformat(),
        "project": {
            "id": p.id,
            "name": p.name,
            "status": p.status,
            "stage": p.stage,
            "currency": p.currency,
            "team_size": p.team_size,
            "budget": float(p.budget or 0),
            "cost_per_day": float(p.cost_per_day or 0),
            "initial_duration": p.initial_duration,
        },
        "summary": {
            "total_requirements": len(reqs),
            "total_change_requests": len(crs),
            "total_analyses": len(analyses),
            "average_risk_score": round(avg_risk, 1),
            "total_cost_increase": round(total_cost, 2),
            "total_time_increase_days": total_time,
            "members_count": members,
            "change_requests_by_status": {
                s: sum(1 for c in crs if c.status == s) for s in set(c.status for c in crs)
            },
        },
    }


@router.get("/project/{project_id}")
async def project_report(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    return _build_project_report(project_id, db)


@router.get("/project/{project_id}/export")
async def export_project_report(
    project_id: int,
    format: str = Query("pdf", pattern="^(csv|xlsx|pdf)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    report = _build_project_report(project_id, db)
    if format == "csv":
        return Response(
            content=export_project_report_csv(report),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="project_report_{project_id}.csv"'},
        )
    if format == "xlsx":
        return Response(
            content=export_project_report_xlsx(report),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="project_report_{project_id}.xlsx"'},
        )
    return Response(
        content=export_project_report_pdf(report),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="project_report_{project_id}.pdf"'},
    )


@router.get("/team")
async def team_report(
    current_user: User = Depends(require_pm_or_admin), db: Session = Depends(get_db)
):
    accessible_ids = get_accessible_project_ids(db, current_user)
    q = db.query(Project)
    if accessible_ids is not None:
        if not accessible_ids:
            return {"total_projects": 0, "total_change_requests": 0, "pending_approvals": 0, "approved": 0}
        q = q.filter(Project.id.in_(accessible_ids))
    projects = q.all()
    pids = [p.id for p in projects]
    if not pids:
        return {"total_projects": 0, "total_change_requests": 0, "pending_approvals": 0, "approved": 0}

    crs = (
        db.query(ChangeRequest)
        .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
        .filter(Requirement.project_id.in_(pids))
        .all()
    )
    return {
        "total_projects": len(projects),
        "total_change_requests": len(crs),
        "pending_approvals": sum(1 for c in crs if c.status == "submitted"),
        "approved": sum(1 for c in crs if c.status == "approved"),
    }


@router.get("/analysis/{analysis_id}")
async def analysis_report(
    analysis_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_analysis_access(db, current_user, analysis_id)
    a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == analysis_id).first()
    if not a:
        raise HTTPException(404, "Not found")
    return {
        "id": a.id,
        "calculation_version": a.calculation_version,
        "change_size": a.change_size,
        "confidence_score": a.confidence_score,
        "cost_breakdown": {
            "labor": float(a.cost_labor or 0),
            "infrastructure": float(a.cost_infrastructure or 0),
            "third_party": float(a.cost_third_party or 0),
            "contingency": float(a.cost_contingency or 0),
            "training": float(a.cost_training or 0),
            "documentation": float(a.cost_documentation or 0),
        },
        "time_breakdown": {
            "development": a.time_development,
            "testing": a.time_testing,
            "deployment": a.time_deployment,
            "review": a.time_review,
            "documentation": a.time_documentation,
        },
        "effort_breakdown": {
            "senior": a.effort_senior,
            "mid": a.effort_mid,
            "junior": a.effort_junior,
        },
        "risk_breakdown": {
            "schedule": a.risk_schedule,
            "budget": a.risk_budget,
            "quality": a.risk_quality,
            "security": a.risk_security,
            "technical": a.risk_technical,
        },
        "recommendations": json.loads(a.recommendations or "[]"),
        "affected_components": json.loads(a.affected_components or "[]"),
    }


@router.get("/analysis/{analysis_id}/export")
async def export_analysis_report(
    analysis_id: int,
    format: str = Query("pdf", pattern="^(csv|xlsx|pdf)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_analysis_access(db, current_user, analysis_id)
    data = _load_analysis(analysis_id, db)
    if not data:
        raise HTTPException(404, "Not found")
    if format == "csv":
        return Response(
            content=export_analysis_csv(data),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="analysis_report_{analysis_id}.csv"'},
        )
    if format == "xlsx":
        return Response(
            content=export_analysis_xlsx(data),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="analysis_report_{analysis_id}.xlsx"'},
        )
    return Response(
        content=export_analysis_pdf(data),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="analysis_report_{analysis_id}.pdf"'},
    )
