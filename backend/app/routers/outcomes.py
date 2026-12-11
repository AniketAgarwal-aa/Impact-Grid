"""Actual Outcomes & Controlled Calibration Router (v6.0)."""

import statistics
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, require_pm_or_admin
from ..models import ActualOutcome, ImpactAnalysis, Requirement, User
from ..services.authz import (
    assert_change_request_access,
    assert_project_access,
    assert_project_manage,
    get_accessible_project_ids,
)
from ..utils.audit import log_audit

router = APIRouter(prefix="/api/outcomes", tags=["Actual Outcomes"])


class OutcomeCreate(BaseModel):
    change_request_id: int
    actual_effort_hours: float = Field(ge=0)
    actual_duration_days: int = Field(ge=0)
    actual_cost: float = Field(ge=0)
    currency: str = "INR"
    rework_hours: float = Field(default=0, ge=0)
    defects_count: int = Field(default=0, ge=0)
    delay_days: int = Field(default=0, ge=0)
    final_status: str = "completed"
    deviation_reason: str | None = None


@router.post("")
async def record_actual_outcome(
    data: OutcomeCreate,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    cr = assert_change_request_access(db, current_user, data.change_request_id)
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if not req:
        raise HTTPException(404, "Parent requirement not found")
    project = assert_project_manage(db, current_user, req.project_id)

    latest_analysis = (
        db.query(ImpactAnalysis)
        .filter(ImpactAnalysis.change_request_id == cr.id)
        .order_by(ImpactAnalysis.created_at.desc())
        .first()
    )

    outcome = ActualOutcome(
        change_request_id=cr.id,
        project_id=project.id,
        analysis_id=latest_analysis.id if latest_analysis else None,
        actual_effort_hours=data.actual_effort_hours,
        actual_duration_days=data.actual_duration_days,
        actual_cost=data.actual_cost,
        currency=data.currency,
        rework_hours=data.rework_hours,
        defects_count=data.defects_count,
        delay_days=data.delay_days,
        final_status=data.final_status,
        deviation_reason=data.deviation_reason,
        recorded_by=current_user.id,
        is_verified=False,
    )
    db.add(outcome)
    # Also update project cumulative actual_cost cleanly without altering original ImpactAnalysis
    project.actual_cost = round(float(project.actual_cost or 0) + float(data.actual_cost), 2)
    db.commit()
    db.refresh(outcome)
    log_audit(db, current_user.id, "CREATE", "actual_outcome", outcome.id, company_id=project.company_id)
    return {"id": outcome.id, "message": "Actual outcome recorded without altering historical estimates"}


@router.post("/{outcome_id}/verify")
async def verify_actual_outcome(
    outcome_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    outcome = db.query(ActualOutcome).filter(ActualOutcome.id == outcome_id).first()
    if not outcome:
        raise HTTPException(404, "Outcome not found")
    assert_project_manage(db, current_user, outcome.project_id)
    outcome.is_verified = True
    outcome.verified_by = current_user.id
    outcome.updated_at = datetime.utcnow()
    db.commit()
    log_audit(db, current_user.id, "VERIFY", "actual_outcome", outcome_id)
    return {"message": "Outcome verified for calibration eligibility"}


@router.get("")
async def list_outcomes(
    project_id: int | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(ActualOutcome)
    if project_id is not None:
        assert_project_access(db, current_user, project_id)
        q = q.filter(ActualOutcome.project_id == project_id)
    else:
        accessible = get_accessible_project_ids(db, current_user)
        if accessible is not None:
            if not accessible:
                return {"outcomes": [], "accuracy_summary": None}
            q = q.filter(ActualOutcome.project_id.in_(accessible))

    rows = q.order_by(ActualOutcome.created_at.desc()).all()
    items = []
    cost_errors = []
    time_errors = []
    cost_ratios = []

    for o in rows:
        a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == o.analysis_id).first() if o.analysis_id else None
        est_cost = float(a.cost_increase or 0) if a else None
        est_days = int(a.time_increase or 0) if a else None
        est_effort_hrs = float(a.effort_increase or 0) * 8.0 if a and a.effort_increase is not None else None
        act_cost = float(o.actual_cost or 0)
        act_days = int(o.actual_duration_days or 0)

        if est_cost is not None and est_cost > 0:
            cost_errors.append(abs(act_cost - est_cost))
            cost_ratios.append(act_cost / est_cost)
        if est_days is not None and est_days > 0:
            time_errors.append(abs(act_days - est_days))

        items.append({
            "id": o.id,
            "project_id": o.project_id,
            "change_request_id": o.change_request_id,
            "analysis_id": o.analysis_id,
            "actual_effort_hours": float(o.actual_effort_hours),
            "actual_duration_days": o.actual_duration_days,
            "actual_cost": act_cost,
            "currency": o.currency,
            "rework_hours": float(o.rework_hours or 0),
            "defects_count": o.defects_count,
            "delay_days": o.delay_days,
            "final_status": o.final_status,
            "deviation_reason": o.deviation_reason,
            "is_verified": bool(o.is_verified),
            "estimated_cost_increase": est_cost,
            "estimated_duration_days": est_days,
            "estimated_effort_hours": est_effort_hrs,
            "created_at": o.created_at.isoformat() if o.created_at else None,
        })

    mean_ratio = round(statistics.mean(cost_ratios), 3) if cost_ratios else None
    bias = (
        "underestimation" if mean_ratio and mean_ratio > 1.1
        else "overestimation" if mean_ratio and mean_ratio < 0.9
        else "well_calibrated" if mean_ratio
        else None
    )
    summary = {
        "total_outcomes": len(items),
        "verified_outcomes": sum(1 for i in items if i["is_verified"]),
        "cost_mae": round(statistics.mean(cost_errors), 2) if cost_errors else None,
        "duration_mae_days": round(statistics.mean(time_errors), 2) if time_errors else None,
        "mean_actual_to_estimated_cost_ratio": mean_ratio,
        "estimation_bias": bias,
    }
    return {"outcomes": items, "accuracy_summary": summary}


@router.get("/calibration/{project_id}")
async def get_project_calibration(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, project_id)
    verified = (
        db.query(ActualOutcome)
        .filter(ActualOutcome.project_id == project_id, ActualOutcome.is_verified == True)
        .all()
    )
    if len(verified) < 3:
        return {
            "project_id": project_id,
            "calibration_available": False,
            "verified_sample_count": len(verified),
            "minimum_required": 3,
            "recommended_multiplier": 1.0,
            "note": "Insufficient verified outcomes for empirical project calibration.",
        }

    effort_ratios = []
    cost_ratios = []
    for o in verified:
        a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == o.analysis_id).first() if o.analysis_id else None
        if not a:
            continue
        est_eff_hrs = float(a.effort_increase or 0) * 8.0
        if est_eff_hrs > 0:
            effort_ratios.append(float(o.actual_effort_hours) / est_eff_hrs)
        if a.cost_increase and float(a.cost_increase) > 0:
            cost_ratios.append(float(o.actual_cost) / float(a.cost_increase))

    mult = round(statistics.median(effort_ratios), 3) if effort_ratios else 1.0
    return {
        "project_id": project_id,
        "calibration_available": bool(effort_ratios),
        "verified_sample_count": len(verified),
        "recommended_effort_multiplier": max(0.5, min(2.5, mult)),
        "median_cost_ratio": round(statistics.median(cost_ratios), 3) if cost_ratios else 1.0,
        "note": "Computed via median ratio over verified historical outcomes only; never auto-applied without approval.",
    }
