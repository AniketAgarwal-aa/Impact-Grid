"""Scenarios router (v6.0) — Tenant-isolated scenario CRUD, comparison & Monte Carlo simulation."""

import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..engines.simulator import ScenarioSimulator
from ..models import ChangeRequest, ImpactAnalysis, Project, Requirement, Scenario, User
from ..schemas import ScenarioCompareRequest, ScenarioCreate, ScenarioUpdate
from ..services.authz import (
    assert_analysis_access,
    assert_project_access,
    assert_scenario_access,
    get_accessible_project_ids,
)
from ..services.exports import _csv_safe
from ..utils.audit import log_audit

router = APIRouter(prefix="/api/scenarios", tags=["Scenarios"])


def _serialize(s: Scenario, db: Session) -> dict:
    a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == s.analysis_id).first()
    p = db.query(Project).filter(Project.id == s.project_id).first() if s.project_id else None
    sim_res = None
    if s.simulation_result:
        try:
            sim_res = json.loads(s.simulation_result)
        except (ValueError, TypeError):
            sim_res = None
    return {
        "id": s.id,
        "name": s.name,
        "description": s.description,
        "project_id": s.project_id,
        "project_name": p.name if p else None,
        "analysis_id": s.analysis_id,
        "is_baseline": s.is_baseline,
        "tags": json.loads(s.tags or "[]"),
        "simulation_result": sim_res,
        "created_at": s.created_at,
        "analysis_summary": (
            {
                "change_size": a.change_size,
                "risk_level": a.risk_level,
                "risk_score": a.risk_score,
                "cost_increase": float(a.cost_increase or 0),
                "time_increase": a.time_increase,
                "currency": a.currency,
            }
            if a
            else None
        ),
    }


@router.get("")
async def list_scenarios(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    q = db.query(Scenario)
    accessible_pids = get_accessible_project_ids(db, current_user)
    if current_user.role == "client":
        if accessible_pids:
            q = q.filter((Scenario.created_by == current_user.id) | (Scenario.project_id.in_(accessible_pids)))
        else:
            q = q.filter(Scenario.created_by == current_user.id)
    elif current_user.role == "project_manager":
        if accessible_pids:
            q = q.filter((Scenario.project_id.in_(accessible_pids)) | (Scenario.created_by == current_user.id))
        else:
            q = q.filter(Scenario.created_by == current_user.id)

    return [_serialize(s, db) for s in q.order_by(Scenario.created_at.desc()).all()]


@router.get("/export")
async def export_scenarios(
    format: str = "csv",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = await list_scenarios(current_user=current_user, db=db)
    if format.lower() == "json":
        return {"count": len(rows), "scenarios": rows}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Name", "Project", "Baseline", "Change Size", "Cost Increase", "Time Increase (Days)", "Risk Score", "Risk Level", "Currency"])
    for r in rows:
        summary = r.get("analysis_summary") or {}
        writer.writerow([
            r["id"],
            _csv_safe(r.get("name")),
            _csv_safe(r.get("project_name") or ""),
            "Yes" if r.get("is_baseline") else "No",
            _csv_safe(summary.get("change_size") or ""),
            summary.get("cost_increase", 0),
            summary.get("time_increase", 0),
            summary.get("risk_score", 0),
            _csv_safe(summary.get("risk_level") or ""),
            _csv_safe(summary.get("currency") or "INR"),
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=impact_grid_scenarios.csv"},
    )


@router.post("")
async def create_scenario(
    data: ScenarioCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_analysis_access(db, current_user, data.analysis_id)
    if data.project_id:
        assert_project_access(db, current_user, data.project_id)

    s = Scenario(
        project_id=data.project_id,
        name=data.name,
        description=data.description,
        analysis_id=data.analysis_id,
        is_baseline=data.is_baseline,
        tags=json.dumps(data.tags),
        created_by=current_user.id,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    log_audit(db, current_user.id, "CREATE", "scenario", s.id)
    return {"id": s.id, "message": "Scenario saved"}


@router.put("/{scenario_id}")
async def update_scenario(
    scenario_id: int,
    data: ScenarioUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = assert_scenario_access(db, current_user, scenario_id)
    if current_user.role == "client" and s.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(s, k, json.dumps(v) if k == "tags" else v)
    s.updated_at = datetime.utcnow()
    db.commit()
    return {"message": "Updated"}


@router.delete("/{scenario_id}")
async def delete_scenario(
    scenario_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = assert_scenario_access(db, current_user, scenario_id)
    if current_user.role == "client" and s.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    db.delete(s)
    db.commit()
    return {"message": "Deleted"}


@router.post("/compare")
async def compare_scenarios(
    data: ScenarioCompareRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if len(data.scenario_ids) < 2:
        raise HTTPException(400, "Need at least 2 scenarios")
    results = []
    for sid in data.scenario_ids:
        s = assert_scenario_access(db, current_user, sid)
        a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == s.analysis_id).first()
        if not a:
            continue
        results.append(
            {
                "scenario_id": s.id,
                "scenario_name": s.name,
                "change_size": a.change_size,
                "currency": a.currency,
                "cost": {
                    "original": float(a.cost_original or 0),
                    "new": float(a.cost_new or 0),
                    "increase": float(a.cost_increase or 0),
                    "percentage": float(a.cost_percentage or 0),
                },
                "time": {
                    "original": a.time_original,
                    "new": a.time_new,
                    "increase": a.time_increase,
                    "percentage": float(a.time_percentage or 0),
                },
                "effort": {
                    "original": a.effort_original,
                    "new": a.effort_new,
                    "increase": a.effort_increase,
                },
                "risk": {"score": a.risk_score, "level": a.risk_level},
            }
        )
    return {"scenarios": results, "count": len(results)}


class SimulationRequest(BaseModel):
    project_id: int | None = None
    analysis_id: int | None = None
    scenario_id: int | None = None
    team_size: int | None = Field(default=None, ge=1)
    total_budget: float = Field(default=500000, ge=0)
    timeline_days: int = Field(default=30, ge=1)
    stage: str = "mid"
    currency: str = "INR"
    change_type: str = "modification"
    priority: str = "medium"
    complexity: str | None = None
    affected_modules: list[str] = []
    n_iterations: int = Field(default=1000, ge=100, le=5000)
    seed: int = 42
    scope_multiplier: float = Field(default=1.0, ge=0.5, le=3.0)
    approval_delay_days: int = Field(default=0, ge=0, le=90)
    dependency_failure_prob: float = Field(default=0.10, ge=0.0, le=0.95)
    testing_overhead_mult: float = Field(default=1.0, ge=0.5, le=2.5)
    infra_cost_mult: float = Field(default=1.0, ge=0.5, le=2.5)
    budget_limit: float | None = None
    timeline_limit_days: int | None = None


@router.post("/simulate")
async def run_monte_carlo_simulation(
    data: SimulationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project_ctx = {
        "project_id": data.project_id,
        "team_size": data.team_size or 5,
        "total_budget": data.total_budget,
        "timeline_days": data.timeline_days,
        "stage": data.stage,
    }
    change_ctx = {
        "change_type": data.change_type,
        "priority": data.priority,
        "complexity": data.complexity,
        "affected_modules": data.affected_modules,
    }
    currency = data.currency

    if data.analysis_id:
        a = assert_analysis_access(db, current_user, data.analysis_id)
        cr = db.query(ChangeRequest).filter(ChangeRequest.id == a.change_request_id).first()
        req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first() if cr else None
        p = db.query(Project).filter(Project.id == req.project_id).first() if req else None
        if p:
            project_ctx.update({
                "project_id": p.id,
                "team_size": data.team_size or p.team_size or 5,
                "total_budget": float(p.budget or data.total_budget),
                "timeline_days": p.initial_duration or data.timeline_days,
                "stage": p.stage or data.stage,
            })
            currency = p.currency or currency
        if cr:
            change_ctx.update({
                "requirement_id": cr.requirement_id,
                "change_type": cr.change_type,
                "priority": cr.priority,
                "complexity": cr.complexity,
                "affected_modules": json.loads(cr.affected_modules or "[]"),
            })
    elif data.project_id:
        p = assert_project_access(db, current_user, data.project_id)
        project_ctx.update({
            "project_id": p.id,
            "team_size": data.team_size or p.team_size or 5,
            "total_budget": float(p.budget or data.total_budget),
            "timeline_days": p.initial_duration or data.timeline_days,
            "stage": p.stage or data.stage,
        })
        currency = p.currency or currency

    sim = ScenarioSimulator.simulate(
        project_ctx,
        change_ctx,
        currency=currency,
        n_iterations=data.n_iterations,
        seed=data.seed,
        scope_multiplier=data.scope_multiplier,
        team_size_override=data.team_size,
        approval_delay_days=data.approval_delay_days,
        dependency_failure_prob=data.dependency_failure_prob,
        testing_overhead_mult=data.testing_overhead_mult,
        infra_cost_mult=data.infra_cost_mult,
        budget_limit=data.budget_limit,
        timeline_limit_days=data.timeline_limit_days,
        db=db,
    )

    if data.scenario_id:
        s = assert_scenario_access(db, current_user, data.scenario_id)
        s.simulation_params = data.model_dump_json()
        s.simulation_result = json.dumps(sim)
        db.commit()

    return sim


@router.post("/pareto")
async def evaluate_pareto_scenarios(
    data: ScenarioCompareRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if len(data.scenario_ids) < 2:
        raise HTTPException(400, "Need at least 2 scenarios for Pareto analysis")
    candidates = []
    for sid in data.scenario_ids:
        s = assert_scenario_access(db, current_user, sid)
        a = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == s.analysis_id).first()
        if not a:
            continue
        candidates.append({
            "scenario_id": s.id,
            "scenario_name": s.name,
            "cost_increase": float(a.cost_increase or 0),
            "time_increase": int(a.time_increase or 0),
            "risk_score": int(a.risk_score or 0),
            "currency": a.currency,
        })
    evaluated = ScenarioSimulator.pareto_frontier(candidates)
    return {
        "objectives": ["minimize cost_increase", "minimize time_increase", "minimize risk_score"],
        "scenarios": evaluated,
        "pareto_optimal_count": sum(1 for c in evaluated if c["is_pareto_optimal"]),
    }


class MultiCRSimulationRequest(BaseModel):
    project_id: int
    change_request_ids: list[int] = Field(min_length=2, max_length=10)


@router.post("/simulate-multi")
async def simulate_multiple_change_requests(
    data: MultiCRSimulationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project = assert_project_access(db, current_user, data.project_id)
    changes: list[dict] = []
    for cr_id in data.change_request_ids:
        cr = db.query(ChangeRequest).filter(ChangeRequest.id == cr_id).first()
        if not cr:
            raise HTTPException(404, f"ChangeRequest #{cr_id} not found")
        req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
        if not req or req.project_id != project.id:
            raise HTTPException(403, f"ChangeRequest #{cr_id} does not belong to project #{project.id}")
        changes.append({
            "requirement_id": cr.requirement_id,
            "change_type": cr.change_type,
            "priority": cr.priority,
            "complexity": cr.complexity,
            "affected_modules": json.loads(cr.affected_modules or "[]"),
        })
    project_ctx = {
        "project_id": project.id,
        "team_size": project.team_size or 5,
        "total_budget": float(project.budget or 0),
        "timeline_days": project.initial_duration or 30,
        "stage": project.stage or "mid",
    }
    return ScenarioSimulator.simulate_multiple(project_ctx, changes, currency=project.currency or "INR")


class CPMTaskInput(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    duration_hours: float = Field(ge=0, le=10000)
    depends_on: list[str] = []


class CPMScheduleRequest(BaseModel):
    project_id: int
    tasks: list[CPMTaskInput] = Field(min_length=1, max_length=100)


@router.post("/cpm-schedule")
async def compute_cpm_schedule(
    data: CPMScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, data.project_id)
    result = ScenarioSimulator.compute_cpm_schedule([t.model_dump() for t in data.tasks])
    if result.get("has_cycle"):
        raise HTTPException(
            status_code=400,
            detail="Cyclic task dependencies cannot produce a valid Critical Path schedule.",
        )
    return {
        "project_id": data.project_id,
        "duration_unit": "hours",
        **result,
    }


class RCPSPScheduleRequest(BaseModel):
    project_id: int
    tasks: list[CPMTaskInput] = Field(min_length=1, max_length=100)
    max_parallel_tasks: int = Field(default=2, ge=1, le=50)
    delay_cost_per_day: float = Field(default=0.0, ge=0.0)


@router.post("/rcpsp-schedule")
async def compute_rcpsp_schedule(
    data: RCPSPScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assert_project_access(db, current_user, data.project_id)
    result = ScenarioSimulator.compute_rcpsp_schedule(
        [t.model_dump() for t in data.tasks],
        max_parallel_tasks=data.max_parallel_tasks,
        delay_cost_per_day=data.delay_cost_per_day,
    )
    if result.get("has_cycle"):
        raise HTTPException(
            status_code=400,
            detail="Cyclic task dependencies cannot produce a valid resource-constrained schedule.",
        )
    return {
        "project_id": data.project_id,
        "duration_unit": "hours",
        **result,
    }
