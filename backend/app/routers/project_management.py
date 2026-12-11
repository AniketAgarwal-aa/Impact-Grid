"""
Project Management Router (v6.0)
Gantt charts, burndown, roadmap, SLA dashboard, satisfaction surveys — all tenant-scoped.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, require_pm_or_admin
from ..models import (
    ChangeRequest,
    ImpactAnalysis,
    Project,
    Requirement,
    SatisfactionSurvey,
    SlaConfig,
    SprintTask,
    User,
)
from ..services.authz import (
    assert_project_access,
    assert_sprint_access,
    get_accessible_project_ids,
)
from ..utils.audit import log_audit

router = APIRouter(prefix="/api", tags=["Project Management"])


@router.get("/gantt/{project_id}")
async def gantt_chart(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = assert_project_access(db, current_user, project_id)
    crs = (
        db.query(ChangeRequest)
        .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
        .filter(Requirement.project_id == project_id)
        .order_by(ChangeRequest.created_at)
        .all()
    )

    tasks = []
    start_base = project.start_date or datetime.utcnow().date()
    for i, cr in enumerate(crs):
        analysis = (
            db.query(ImpactAnalysis)
            .filter(ImpactAnalysis.change_request_id == cr.id)
            .order_by(ImpactAnalysis.created_at.desc())
            .first()
        )
        duration = int(analysis.time_increase or 7) if analysis else 7
        task_start = start_base + timedelta(days=i * 3)
        task_end = task_start + timedelta(days=max(1, duration))
        req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
        tasks.append({
            "id": str(cr.id),
            "name": cr.description[:60] + ("..." if len(cr.description) > 60 else ""),
            "start": task_start.isoformat(),
            "end": task_end.isoformat(),
            "progress": (
                100 if cr.status == "approved"
                else 50 if cr.status in ("submitted", "under_review")
                else 0
            ),
            "status": cr.status,
            "priority": cr.priority,
            "complexity": cr.complexity,
            "requirement": req.title[:40] if req else "Unknown",
            "estimated_days": duration,
            "type": "task",
            "dependencies": [],
        })

    return {
        "project_id": project_id,
        "project_name": project.name,
        "start_date": start_base.isoformat(),
        "end_date": (
            project.end_date.isoformat()
            if project.end_date
            else (start_base + timedelta(days=90)).isoformat()
        ),
        "tasks": tasks,
        "total_tasks": len(tasks),
    }


@router.get("/burndown/{sprint_id}")
async def burndown_chart(
    sprint_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sprint = assert_sprint_access(db, current_user, sprint_id)
    tasks = db.query(SprintTask).filter(SprintTask.sprint_id == sprint_id).all()
    if not tasks:
        return {"sprint_id": sprint_id, "sprint_name": sprint.name, "data": []}

    total_hours = sum(t.estimated_hours or 8 for t in tasks)
    start = sprint.start_date or datetime.utcnow().date()
    end = sprint.end_date or (start + timedelta(days=14))
    total_days = max(1, (end - start).days)

    completed = sum(t.estimated_hours or 8 for t in tasks if t.status == "done")
    fraction_done = min(1.0, completed / max(total_hours, 1))

    data = []
    for day_offset in range(total_days + 1):
        current_date = start + timedelta(days=day_offset)
        ideal_remaining = total_hours * (1 - day_offset / total_days)
        actual_remaining = total_hours * (1 - fraction_done * (day_offset / total_days))
        data.append({
            "date": current_date.isoformat(),
            "day": day_offset,
            "ideal_remaining": round(ideal_remaining, 1),
            "actual_remaining": round(actual_remaining, 1),
        })

    done_count = sum(1 for t in tasks if t.status == "done")
    return {
        "sprint_id": sprint_id,
        "sprint_name": sprint.name,
        "total_hours": total_hours,
        "total_tasks": len(tasks),
        "done_tasks": done_count,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "data": data,
    }


@router.get("/roadmap/{company_id}")
async def roadmap(
    company_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "admin" and current_user.company_id != company_id:
        raise HTTPException(status_code=403, detail="Access denied")

    projects = (
        db.query(Project)
        .filter(Project.company_id == company_id)
        .order_by(Project.start_date)
        .all()
    )
    now = datetime.utcnow().date()
    quarters: dict[str, list[dict]] = {}

    for p in projects:
        start = p.start_date or now
        q_num = (start.month - 1) // 3 + 1
        q_key = f"Q{q_num} {start.year}"

        req_ids = [r.id for r in db.query(Requirement.id).filter(Requirement.project_id == p.id).all()]
        total_crs = (
            db.query(ChangeRequest).filter(ChangeRequest.requirement_id.in_(req_ids)).count()
            if req_ids else 0
        )
        approved_crs = (
            db.query(ChangeRequest)
            .filter(ChangeRequest.requirement_id.in_(req_ids), ChangeRequest.status == "approved")
            .count()
            if req_ids else 0
        )
        progress = round(approved_crs / max(total_crs, 1) * 100)
        quarters.setdefault(q_key, []).append({
            "project_id": p.id,
            "project_name": p.name,
            "status": p.status,
            "priority": p.priority,
            "start_date": start.isoformat(),
            "end_date": p.end_date.isoformat() if p.end_date else None,
            "progress": progress,
            "total_change_requests": total_crs,
            "approved_change_requests": approved_crs,
        })

    return {
        "company_id": company_id,
        "quarters": [
            {"quarter": k, "projects": v, "total_projects": len(v)}
            for k, v in quarters.items()
        ],
        "total_projects": len(projects),
    }


@router.get("/sla/dashboard")
async def sla_dashboard(
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    now = datetime.utcnow()
    sla_defaults = {"low": 72, "medium": 48, "high": 24, "critical": 8}

    if current_user.company_id:
        sla_configs = db.query(SlaConfig).filter(SlaConfig.company_id == current_user.company_id).all()
        sla_map = {s.risk_level: s.max_approval_hours for s in sla_configs} or sla_defaults
    else:
        sla_map = sla_defaults

    accessible_pids = get_accessible_project_ids(db, current_user)
    query = (
        db.query(ChangeRequest)
        .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
        .filter(ChangeRequest.status.in_(["submitted", "under_review"]))
    )
    if accessible_pids is not None:
        if not accessible_pids:
            return {
                "sla_configs": sla_map,
                "total_pending": 0,
                "overdue_count": 0,
                "on_time_count": 0,
                "overdue": [],
                "on_time": [],
                "compliance_rate": 100.0,
            }
        query = query.filter(Requirement.project_id.in_(accessible_pids))

    pending_crs = query.all()
    overdue = []
    on_time = []

    for cr in pending_crs:
        submitted = cr.submitted_at or cr.created_at
        if not submitted:
            continue
        hours_elapsed = (now - submitted).total_seconds() / 3600
        analysis = (
            db.query(ImpactAnalysis)
            .filter(ImpactAnalysis.change_request_id == cr.id)
            .order_by(ImpactAnalysis.created_at.desc())
            .first()
        )
        risk_level = (analysis.risk_level or "medium").lower() if analysis else "medium"
        sla_hours = sla_map.get(risk_level, 48)
        entry = {
            "cr_id": cr.id,
            "description": cr.description[:80],
            "priority": cr.priority,
            "status": cr.status,
            "risk_level": risk_level,
            "sla_hours": sla_hours,
            "hours_elapsed": round(hours_elapsed, 1),
            "hours_remaining": round(sla_hours - hours_elapsed, 1),
            "submitted_at": submitted.isoformat(),
            "overdue": hours_elapsed > sla_hours,
        }
        if hours_elapsed > sla_hours:
            overdue.append(entry)
        else:
            on_time.append(entry)

    return {
        "sla_configs": sla_map,
        "total_pending": len(pending_crs),
        "overdue_count": len(overdue),
        "on_time_count": len(on_time),
        "overdue": sorted(overdue, key=lambda x: x["hours_elapsed"], reverse=True),
        "on_time": sorted(on_time, key=lambda x: x["hours_remaining"]),
        "compliance_rate": round(len(on_time) / max(len(pending_crs), 1) * 100, 1) if pending_crs else 100.0,
    }


@router.get("/sla/config")
async def get_sla_configs(
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    q = db.query(SlaConfig)
    if current_user.company_id is not None:
        q = q.filter(SlaConfig.company_id == current_user.company_id)
    else:
        q = q.filter(SlaConfig.company_id.is_(None))
    configs = q.all()
    return [
        {
            "id": c.id,
            "risk_level": c.risk_level,
            "max_approval_hours": c.max_approval_hours,
            "escalation_role": c.escalation_role,
        }
        for c in configs
    ]


@router.post("/sla/config")
async def create_sla_config(
    data: dict,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    risk_level = (data.get("risk_level") or "medium").lower()
    if risk_level not in ("low", "medium", "high", "critical"):
        raise HTTPException(400, "Invalid risk_level")
    max_hours = int(data.get("max_approval_hours", 48))
    if max_hours < 1:
        raise HTTPException(400, "max_approval_hours must be >= 1")

    q = db.query(SlaConfig).filter(SlaConfig.risk_level == risk_level)
    if current_user.company_id is not None:
        q = q.filter(SlaConfig.company_id == current_user.company_id)
    else:
        q = q.filter(SlaConfig.company_id.is_(None))
    existing = q.first()

    if existing:
        existing.max_approval_hours = max_hours
        existing.escalation_role = data.get("escalation_role", "admin")
    else:
        db.add(
            SlaConfig(
                company_id=current_user.company_id,
                risk_level=risk_level,
                max_approval_hours=max_hours,
                escalation_role=data.get("escalation_role", "admin"),
            )
        )
    db.commit()
    return {"message": "SLA config saved"}


@router.get("/satisfaction/{project_id}")
async def get_satisfaction_surveys(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    surveys = (
        db.query(SatisfactionSurvey)
        .filter(SatisfactionSurvey.project_id == project_id)
        .order_by(SatisfactionSurvey.created_at.desc())
        .all()
    )
    if not surveys:
        return {"surveys": [], "avg_rating": 0, "nps_score": 0, "total": 0}

    ratings = [s.rating for s in surveys]
    avg_rating = sum(ratings) / len(ratings)
    promoters = sum(1 for r in ratings if r >= 5)
    detractors = sum(1 for r in ratings if r <= 2)
    nps = round((promoters - detractors) / len(ratings) * 100)

    return {
        "surveys": [
            {
                "id": s.id,
                "rating": s.rating,
                "comment": s.comment,
                "change_request_id": s.change_request_id,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in surveys
        ],
        "avg_rating": round(avg_rating, 2),
        "nps_score": nps,
        "total": len(surveys),
        "distribution": {str(r): ratings.count(r) for r in range(1, 6)},
    }


@router.post("/satisfaction/{project_id}")
async def submit_satisfaction_survey(
    project_id: int,
    data: dict,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    rating = data.get("rating")
    if not isinstance(rating, int) or rating not in range(1, 6):
        raise HTTPException(400, "Rating must be 1–5")

    survey = SatisfactionSurvey(
        project_id=project_id,
        change_request_id=data.get("change_request_id"),
        user_id=current_user.id,
        rating=rating,
        comment=data.get("comment"),
    )
    db.add(survey)
    db.commit()
    log_audit(db, current_user.id, "SUBMIT_SURVEY", "project", project_id)
    return {"message": "Survey submitted", "id": survey.id}
