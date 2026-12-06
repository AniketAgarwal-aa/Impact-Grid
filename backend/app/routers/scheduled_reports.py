"""
Scheduled Reports Router (v6.0)
Tenant-isolated CRUD and manual execution trigger for scheduled report configurations.
"""

import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import require_pm_or_admin
from ..models import Project, ScheduledReport, User
from ..services.authz import get_accessible_project_ids
from ..utils.audit import log_audit
from ..utils.email import _send

router = APIRouter(prefix="/api/reports/scheduled", tags=["Scheduled Reports"])


def _compute_next_run(frequency: str, now: datetime) -> datetime:
    if frequency == "daily":
        return now + timedelta(days=1)
    if frequency == "monthly":
        return now + timedelta(days=30)
    return now + timedelta(weeks=1)


@router.get("")
async def list_scheduled_reports(
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    q = db.query(ScheduledReport)
    if current_user.role != "admin":
        if current_user.company_id is not None:
            q = q.filter(ScheduledReport.company_id == current_user.company_id)
        else:
            q = q.filter(ScheduledReport.created_by == current_user.id)
    reports = q.order_by(ScheduledReport.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "frequency": r.frequency,
            "recipients": json.loads(r.recipients or "[]"),
            "format": r.format,
            "enabled": r.enabled,
            "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
            "next_run_at": r.next_run_at.isoformat() if r.next_run_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in reports
    ]


@router.post("")
async def create_scheduled_report(
    data: dict,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    name = (data.get("name") or "").strip()
    frequency = (data.get("frequency") or "").strip().lower()
    if not name or frequency not in ("daily", "weekly", "monthly"):
        raise HTTPException(400, "Valid name and frequency (daily|weekly|monthly) are required")

    now = datetime.utcnow()
    report = ScheduledReport(
        company_id=current_user.company_id,
        name=name,
        frequency=frequency,
        recipients=json.dumps(data.get("recipients", [])),
        format=data.get("format", "pdf"),
        config=json.dumps(data.get("config", {})),
        enabled=bool(data.get("enabled", True)),
        created_by=current_user.id,
        next_run_at=_compute_next_run(frequency, now),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    log_audit(db, current_user.id, "CREATE", "scheduled_report", report.id, company_id=current_user.company_id)
    return {"id": report.id, "message": "Scheduled report created"}


@router.put("/{report_id}")
async def update_scheduled_report(
    report_id: int,
    data: dict,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    report = db.query(ScheduledReport).filter(ScheduledReport.id == report_id).first()
    if not report:
        raise HTTPException(404, "Report not found")
    if current_user.role != "admin" and report.company_id != current_user.company_id and report.created_by != current_user.id:
        raise HTTPException(403, "Access denied")

    if "name" in data:
        report.name = data["name"]
    if "frequency" in data:
        report.frequency = data["frequency"]
    if "recipients" in data:
        report.recipients = json.dumps(data["recipients"])
    if "format" in data:
        report.format = data["format"]
    if "enabled" in data:
        report.enabled = bool(data["enabled"])
    if "config" in data:
        report.config = json.dumps(data["config"])

    db.commit()
    log_audit(db, current_user.id, "UPDATE", "scheduled_report", report_id)
    return {"message": "Report updated"}


@router.delete("/{report_id}")
async def delete_scheduled_report(
    report_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    report = db.query(ScheduledReport).filter(ScheduledReport.id == report_id).first()
    if not report:
        raise HTTPException(404, "Report not found")
    if current_user.role != "admin" and report.company_id != current_user.company_id and report.created_by != current_user.id:
        raise HTTPException(403, "Access denied")
    db.delete(report)
    db.commit()
    log_audit(db, current_user.id, "DELETE", "scheduled_report", report_id)
    return {"message": "Report deleted"}


@router.post("/{report_id}/run")
async def run_scheduled_report_now(
    report_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    report = db.query(ScheduledReport).filter(ScheduledReport.id == report_id).first()
    if not report:
        raise HTTPException(404, "Report not found")
    if current_user.role != "admin" and report.company_id != current_user.company_id and report.created_by != current_user.id:
        raise HTTPException(403, "Access denied")

    accessible = get_accessible_project_ids(db, current_user)
    proj_count = (
        db.query(Project).count()
        if accessible is None
        else len(accessible)
    )
    recipients = json.loads(report.recipients or "[]")
    for email in recipients:
        if isinstance(email, str) and "@" in email:
            _send(
                email,
                f"Impact Grid Scheduled Report: {report.name}",
                f"<h2>{report.name}</h2><p>Frequency: {report.frequency} | Format: {report.format}</p>"
                f"<p>Active scoped projects: {proj_count}</p>",
            )

    now = datetime.utcnow()
    report.last_run_at = now
    report.next_run_at = _compute_next_run(report.frequency, now)
    db.commit()
    log_audit(db, current_user.id, "RUN", "scheduled_report", report_id)
    return {"message": "Scheduled report executed", "recipients_notified": len(recipients)}
