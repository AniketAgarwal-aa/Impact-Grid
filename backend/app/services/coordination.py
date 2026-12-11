"""Lightweight database-backed job coordination & idempotency helpers."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import JobCoordinationLock


def try_acquire_job_lock(
    db: Session,
    job_name: str,
    lease_seconds: int = 300,
    min_interval_seconds: int = 60,
) -> bool:
    """Atomically acquire a DB-backed lease for a scheduled/background job."""
    now = datetime.utcnow()
    row = db.query(JobCoordinationLock).filter(JobCoordinationLock.job_name == job_name).first()
    if row is None:
        row = JobCoordinationLock(
            job_name=job_name,
            locked_until=now + timedelta(seconds=lease_seconds),
            last_run_at=now,
            last_status="running",
            last_error=None,
        )
        db.add(row)
        try:
            db.commit()
            return True
        except Exception:
            db.rollback()
            return False

    if row.locked_until and row.locked_until > now:
        return False
    if row.last_run_at and (now - row.last_run_at).total_seconds() < min_interval_seconds and row.last_status == "ok":
        return False

    updated = (
        db.query(JobCoordinationLock)
        .filter(
            JobCoordinationLock.job_name == job_name,
            (JobCoordinationLock.locked_until.is_(None)) | (JobCoordinationLock.locked_until <= now),
        )
        .update(
            {
                "locked_until": now + timedelta(seconds=lease_seconds),
                "last_run_at": now,
                "last_status": "running",
                "last_error": None,
            },
            synchronize_session=False,
        )
    )
    db.commit()
    return updated == 1


def release_job_lock(db: Session, job_name: str, status: str = "ok", error: str | None = None) -> None:
    """Release a DB-backed job lease and record final status."""
    row = db.query(JobCoordinationLock).filter(JobCoordinationLock.job_name == job_name).first()
    if not row:
        return
    row.locked_until = None
    row.last_status = status[:32]
    row.last_error = error[:1000] if error else None
    db.commit()
