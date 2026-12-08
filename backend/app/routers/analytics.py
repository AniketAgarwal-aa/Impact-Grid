"""
Advanced Analytics Router (v6.0)
Tenant-isolated historical trends, sprint risk forecasts, Z-score anomalies, VADER sentiment, and usage metrics.
"""

import math
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user, require_pm_or_admin
from ..models import (
    AuditLog,
    ChangeRequest,
    Comment,
    ImpactAnalysis,
    Project,
    Requirement,
    User,
)
from ..services.authz import (
    assert_analysis_access,
    assert_change_request_access,
    assert_project_access,
    get_accessible_project_ids,
)

router = APIRouter(prefix="/api/analytics", tags=["Analytics"])


def _linear_regression(x: list[float], y: list[float]) -> tuple[float, float]:
    n = len(x)
    if n < 2:
        return 0.0, y[0] if y else 0.0
    sx = sum(x)
    sy = sum(y)
    sxy = sum(xi * yi for xi, yi in zip(x, y))
    sx2 = sum(xi ** 2 for xi in x)
    denom = n * sx2 - sx ** 2
    if denom == 0:
        return 0.0, sy / n
    slope = (n * sxy - sx * sy) / denom
    intercept = (sy - slope * sx) / n
    return slope, intercept


def _z_scores(values: list[float]) -> list[float]:
    if len(values) < 2:
        return [0.0] * len(values)
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    std = math.sqrt(variance) if variance > 0 else 1.0
    return [(v - mean) / std for v in values]


def _scoped_analyses_query(db: Session, user: User, project_id: int | None):
    q = (
        db.query(ImpactAnalysis)
        .join(ChangeRequest, ChangeRequest.id == ImpactAnalysis.change_request_id)
        .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
    )
    if project_id is not None:
        assert_project_access(db, user, project_id)
        return q.filter(Requirement.project_id == project_id)

    accessible = get_accessible_project_ids(db, user)
    if accessible is not None:
        if not accessible:
            return None
        q = q.filter(Requirement.project_id.in_(accessible))
    return q


@router.get("/predictions")
async def historical_predictions(
    project_id: int | None = Query(None),
    weeks: int = Query(4, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _scoped_analyses_query(db, current_user, project_id)
    if q is None:
        return {"history": [], "forecast": [], "message": "No accessible data yet"}

    analyses = (
        q.filter(ImpactAnalysis.risk_score.isnot(None))
        .order_by(ImpactAnalysis.created_at)
        .all()
    )
    if not analyses:
        return {"history": [], "forecast": [], "message": "No data yet"}

    weekly: dict[int, list[int]] = {}
    base = analyses[0].created_at or datetime.utcnow()
    for a in analyses:
        week_num = max(0, ((a.created_at or datetime.utcnow()) - base).days // 7)
        weekly.setdefault(week_num, []).append(int(a.risk_score or 0))

    weeks_x = sorted(weekly.keys())
    weeks_y = [sum(weekly[w]) / len(weekly[w]) for w in weeks_x]
    slope, intercept = _linear_regression([float(x) for x in weeks_x], weeks_y)

    history = [
        {
            "week": i,
            "avg_risk": round(weeks_y[i], 1),
            "date": (base + timedelta(weeks=weeks_x[i])).strftime("%Y-%m-%d"),
        }
        for i in range(len(weeks_x))
    ]

    last_week = weeks_x[-1] if weeks_x else 0
    forecast = []
    for fw in range(1, weeks + 1):
        predicted = max(0.0, min(100.0, round(slope * (last_week + fw) + intercept, 1)))
        forecast.append(
            {
                "week": last_week + fw,
                "predicted_risk": predicted,
                "date": (base + timedelta(weeks=last_week + fw)).strftime("%Y-%m-%d"),
                "trend": "rising" if slope > 1 else "falling" if slope < -1 else "stable",
                "note": "Assumption-based linear trend projection; not a calibrated probability.",
            }
        )

    return {
        "history": history,
        "forecast": forecast,
        "slope": round(slope, 4),
        "trend": "rising" if slope > 1 else "falling" if slope < -1 else "stable",
    }


@router.get("/forecast/sprints")
async def sprint_forecast(
    project_id: int | None = Query(None),
    sprints: int = Query(4, ge=1, le=8),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _scoped_analyses_query(db, current_user, project_id)
    recent = q.order_by(ImpactAnalysis.created_at.desc()).limit(20).all() if q is not None else []
    avg_risk = sum(int(a.risk_score or 0) for a in recent) / len(recent) if recent else 0.0
    freq = len(recent) / max(1, (sprints * 2))

    result = []
    for s in range(1, sprints + 1):
        predicted = max(0.0, min(100.0, round(avg_risk * (1 + (freq - 1) * 0.05 * s), 1)))
        level = (
            "critical" if predicted >= 75
            else "high" if predicted >= 55
            else "medium" if predicted >= 35
            else "low"
        )
        sprint_start = datetime.utcnow() + timedelta(weeks=(s - 1) * 2)
        result.append(
            {
                "sprint": s,
                "predicted_risk": predicted,
                "risk_level": level,
                "start_date": sprint_start.strftime("%Y-%m-%d"),
                "end_date": (sprint_start + timedelta(weeks=2)).strftime("%Y-%m-%d"),
                "estimated_changes": round(freq * 2),
            }
        )
    return {"sprints": result, "base_avg_risk": round(avg_risk, 1)}


@router.get("/anomalies")
async def detect_anomalies(
    project_id: int | None = Query(None),
    threshold: float = Query(2.0, description="Z-score threshold"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = _scoped_analyses_query(db, current_user, project_id)
    if q is None:
        return {"anomalies": [], "message": "Need at least 3 analyses for detection"}

    analyses = q.order_by(ImpactAnalysis.created_at).all()
    if len(analyses) < 3:
        return {"anomalies": [], "message": "Need at least 3 analyses for detection"}

    costs = [float(a.cost_increase or 0) for a in analyses]
    times = [float(a.time_increase or 0) for a in analyses]
    risks = [float(a.risk_score or 0) for a in analyses]

    cost_z = _z_scores(costs)
    time_z = _z_scores(times)
    risk_z = _z_scores(risks)

    anomalies = []
    for i, a in enumerate(analyses):
        detected: list[dict[str, Any]] = []
        if abs(cost_z[i]) >= threshold:
            detected.append({"type": "cost_spike", "value": costs[i], "z_score": round(cost_z[i], 2)})
        if abs(time_z[i]) >= threshold:
            detected.append({"type": "time_overrun", "value": times[i], "z_score": round(time_z[i], 2)})
        if abs(risk_z[i]) >= threshold:
            detected.append({"type": "risk_surge", "value": risks[i], "z_score": round(risk_z[i], 2)})
        if detected:
            anomalies.append(
                {
                    "analysis_id": a.id,
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                    "change_size": a.change_size,
                    "risk_level": a.risk_level,
                    "anomalies": detected,
                    "severity": "critical" if any(abs(d["z_score"]) >= 3 for d in detected) else "warning",
                }
            )

    return {
        "anomalies": anomalies,
        "total_analyzed": len(analyses),
        "anomaly_rate": round(len(anomalies) / len(analyses) * 100, 1),
    }


@router.post("/sentiment")
async def analyze_sentiment(
    payload: dict,
    current_user: User = Depends(get_current_user),
):
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

    analyzer = SentimentIntensityAnalyzer()
    text = payload.get("text", "")
    if not text:
        return {"sentiment": "neutral", "scores": {}, "compound": 0}
    scores = analyzer.polarity_scores(text)
    compound = scores["compound"]
    sentiment = "positive" if compound >= 0.05 else "negative" if compound <= -0.05 else "neutral"
    return {
        "sentiment": sentiment,
        "compound": round(compound, 4),
        "scores": {
            "positive": round(scores["pos"], 3),
            "negative": round(scores["neg"], 3),
            "neutral": round(scores["neu"], 3),
        },
        "label": "Positive" if sentiment == "positive" else "Negative" if sentiment == "negative" else "Neutral",
    }


@router.get("/sentiment/thread/{entity_type}/{entity_id}")
async def thread_sentiment(
    entity_type: str,
    entity_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if entity_type == "project":
        assert_project_access(db, current_user, entity_id)
    elif entity_type in ("change_request", "change"):
        assert_change_request_access(db, current_user, entity_id)
    elif entity_type == "analysis":
        assert_analysis_access(db, current_user, entity_id)
    else:
        raise HTTPException(status_code=400, detail="Unsupported entity_type")

    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

    analyzer = SentimentIntensityAnalyzer()
    comments = (
        db.query(Comment)
        .filter(Comment.entity_type == entity_type, Comment.entity_id == entity_id)
        .order_by(Comment.created_at)
        .all()
    )
    if not comments:
        return {"comments": [], "overall": "neutral", "trend": "stable"}

    results = []
    for c in comments:
        scores = analyzer.polarity_scores(c.content or "")
        compound = scores["compound"]
        results.append(
            {
                "comment_id": c.id,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "compound": round(compound, 3),
                "sentiment": "positive" if compound >= 0.05 else "negative" if compound <= -0.05 else "neutral",
            }
        )

    avg_compound = sum(r["compound"] for r in results) / len(results)
    overall = "positive" if avg_compound >= 0.05 else "negative" if avg_compound <= -0.05 else "neutral"
    if len(results) >= 3:
        first_half = sum(r["compound"] for r in results[: len(results) // 2]) / (len(results) // 2)
        second_half = sum(r["compound"] for r in results[len(results) // 2:]) / (len(results) - len(results) // 2)
        trend = "improving" if second_half > first_half + 0.1 else "declining" if second_half < first_half - 0.1 else "stable"
    else:
        trend = "stable"

    return {"comments": results, "overall": overall, "avg_compound": round(avg_compound, 3), "trend": trend}


@router.get("/usage")
async def usage_analytics(
    period: str = Query("month", pattern="^(week|month|quarter)$"),
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    cutoff = {
        "week": datetime.utcnow() - timedelta(weeks=1),
        "month": datetime.utcnow() - timedelta(days=30),
        "quarter": datetime.utcnow() - timedelta(days=90),
    }[period]

    user_q = db.query(User)
    proj_q = db.query(Project)
    audit_q = db.query(AuditLog.action, func.count(AuditLog.id)).filter(AuditLog.created_at >= cutoff)
    if current_user.role != "admin":
        user_q = user_q.filter(User.company_id == current_user.company_id)
        proj_q = proj_q.filter(Project.company_id == current_user.company_id)
        audit_q = audit_q.filter(AuditLog.company_id == current_user.company_id)

    total_users = user_q.count()
    active_users = user_q.filter(User.last_login >= cutoff).count()
    total_projects = proj_q.count()

    accessible = get_accessible_project_ids(db, current_user)
    if accessible is None:
        total_analyses = db.query(func.count(ImpactAnalysis.id)).filter(ImpactAnalysis.created_at >= cutoff).scalar() or 0
        total_crs = db.query(func.count(ChangeRequest.id)).filter(ChangeRequest.created_at >= cutoff).scalar() or 0
    elif not accessible:
        total_analyses = 0
        total_crs = 0
    else:
        total_analyses = (
            db.query(func.count(ImpactAnalysis.id))
            .join(ChangeRequest, ChangeRequest.id == ImpactAnalysis.change_request_id)
            .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
            .filter(Requirement.project_id.in_(accessible), ImpactAnalysis.created_at >= cutoff)
            .scalar()
            or 0
        )
        total_crs = (
            db.query(func.count(ChangeRequest.id))
            .join(Requirement, Requirement.id == ChangeRequest.requirement_id)
            .filter(Requirement.project_id.in_(accessible), ChangeRequest.created_at >= cutoff)
            .scalar()
            or 0
        )

    total_comments = db.query(func.count(Comment.id)).filter(Comment.created_at >= cutoff).scalar() or 0
    audit_counts = audit_q.group_by(AuditLog.action).all()

    return {
        "period": period,
        "users": {
            "total": total_users,
            "active": active_users,
            "retention_pct": round(active_users / max(total_users, 1) * 100, 1),
        },
        "activity": {
            "analyses_run": total_analyses,
            "projects": total_projects,
            "change_requests": total_crs,
            "comments": total_comments,
        },
        "actions_breakdown": {action: count for action, count in audit_counts},
    }


@router.get("/portfolio")
async def portfolio_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Tenant-isolated multi-project portfolio intelligence summary."""
    accessible = get_accessible_project_ids(db, current_user)
    proj_q = db.query(Project)
    if accessible is not None:
        if not accessible:
            return {
                "total_projects": 0,
                "budgets_by_currency": {},
                "total_team_capacity": 0,
                "pending_cr_backlog": 0,
                "approved_crs": 0,
                "projects": [],
            }
        proj_q = proj_q.filter(Project.id.in_(accessible))

    projects = proj_q.order_by(Project.id.asc()).all()
    budgets_by_currency: dict[str, float] = {}
    total_team = 0
    pending_cr_total = 0
    approved_cr_total = 0
    proj_items = []

    for p in projects:
        cur = p.currency or "INR"
        budgets_by_currency[cur] = round(budgets_by_currency.get(cur, 0.0) + float(p.budget or 0), 2)
        total_team += int(p.team_size or 0)
        req_ids = [r.id for r in db.query(Requirement.id).filter(Requirement.project_id == p.id).all()]
        pending_crs = (
            db.query(ChangeRequest)
            .filter(ChangeRequest.requirement_id.in_(req_ids), ChangeRequest.status.in_(["submitted", "analyzed", "under_review"]))
            .count()
            if req_ids
            else 0
        )
        approved_crs = (
            db.query(ChangeRequest)
            .filter(ChangeRequest.requirement_id.in_(req_ids), ChangeRequest.status == "approved")
            .count()
            if req_ids
            else 0
        )
        pending_cr_total += pending_crs
        approved_cr_total += approved_crs
        proj_items.append({
            "id": p.id,
            "name": p.name,
            "stage": p.stage,
            "currency": cur,
            "budget": float(p.budget or 0),
            "team_size": p.team_size,
            "initial_duration": p.initial_duration,
            "pending_cr_backlog": pending_crs,
            "approved_crs": approved_crs,
        })

    return {
        "total_projects": len(projects),
        "budgets_by_currency": budgets_by_currency,
        "total_team_capacity": total_team,
        "pending_cr_backlog": pending_cr_total,
        "approved_crs": approved_cr_total,
        "projects": proj_items,
        "note": "Budgets are grouped by native project currency without implicit FX conversion.",
    }
