"""ML Research, Evaluation, Hybrid Prediction & Historical Similarity Router (v6.0)."""

import json
import math

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..engines.hybrid_predictor import (
    EVAL_REPORT_PATH,
    HistoricalSimilarityRetriever,
    HybridImpactPredictor,
    ModelRegistryLoader,
)
from ..models import Project, User
from ..services.authz import assert_project_access, assert_requirement_access, get_accessible_project_ids

router = APIRouter(prefix="/api/ml", tags=["ML & Hybrid Prediction"])


class HybridPredictRequest(BaseModel):
    project_id: int | None = None
    team_size: int = Field(default=5, ge=1)
    total_budget: float = Field(default=500000, ge=0)
    timeline_days: int = Field(default=30, ge=1)
    stage: str = "mid"
    currency: str = "INR"
    requirement_id: int | None = None
    change_type: str = "modification"
    priority: str = "medium"
    complexity: str | None = None
    affected_modules: list[str] = []
    description: str = ""
    kloc: float | None = Field(default=None, gt=0, le=100000)
    cocomo_drivers: dict[str, float] | None = None
    repo_metrics: dict[str, float] | None = None

    @field_validator("cocomo_drivers", "repo_metrics")
    @classmethod
    def check_finite_dicts(cls, v: dict[str, float] | None) -> dict[str, float] | None:
        if v is None:
            return v
        for k, val in v.items():
            if not math.isfinite(val):
                raise ValueError(f"Non-finite value for metric '{k}'")
        return v


class SimilarityQuery(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=20)


@router.get("/models")
async def list_ml_models(current_user: User = Depends(get_current_user)):
    return ModelRegistryLoader.get_registry()


@router.get("/evaluation")
async def get_ml_evaluation_report(current_user: User = Depends(get_current_user)):
    if not EVAL_REPORT_PATH.exists():
        raise HTTPException(404, "Evaluation report not generated yet")
    return json.loads(EVAL_REPORT_PATH.read_text(encoding="utf-8"))


@router.post("/similarity")
async def search_similar_changes(
    data: SimilarityQuery,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    accessible = get_accessible_project_ids(db, current_user)
    matches = HistoricalSimilarityRetriever.find_similar_changes(
        db, data.query, accessible, top_k=data.top_k
    )
    return {"query": data.query, "matches": matches, "count": len(matches)}


@router.post("/predict-hybrid")
async def predict_hybrid(
    data: HybridPredictRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project_ctx = {
        "project_id": data.project_id,
        "team_size": data.team_size,
        "total_budget": data.total_budget,
        "timeline_days": data.timeline_days,
        "stage": data.stage,
    }
    currency = data.currency
    if data.project_id:
        p: Project = assert_project_access(db, current_user, data.project_id)
        project_ctx.update({
            "project_id": p.id,
            "team_size": p.team_size or data.team_size,
            "total_budget": float(p.budget or data.total_budget),
            "timeline_days": p.initial_duration or data.timeline_days,
            "stage": p.stage or data.stage,
        })
        currency = p.currency or currency
    if data.requirement_id:
        req = assert_requirement_access(db, current_user, data.requirement_id)
        if data.project_id and req.project_id != data.project_id:
            raise HTTPException(400, "Requirement does not belong to specified project")

    change_ctx = {
        "requirement_id": data.requirement_id,
        "change_type": data.change_type,
        "priority": data.priority,
        "complexity": data.complexity,
        "affected_modules": data.affected_modules,
        "description": data.description,
    }
    accessible = get_accessible_project_ids(db, current_user)
    return HybridImpactPredictor.predict(
        project_ctx,
        change_ctx,
        currency=currency,
        db=db,
        accessible_project_ids=accessible,
        repo_metrics=data.repo_metrics,
        kloc=data.kloc,
        cocomo_drivers=data.cocomo_drivers,
    )
