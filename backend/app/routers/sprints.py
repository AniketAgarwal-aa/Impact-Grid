"""Sprints Router (v6.0) — Tenant-isolated sprint & task management."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..dependencies import get_current_user
from ..models import Sprint, SprintTask, User
from ..services.authz import (
    assert_project_access,
    assert_project_manage,
    assert_sprint_access,
)

router = APIRouter(prefix="/api/sprints", tags=["Sprints"])


@router.get("/{project_id}")
def get_sprints(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_project_access(db, current_user, project_id)
    sprints = db.query(Sprint).filter(Sprint.project_id == project_id).all()
    return [
        {
            "id": s.id,
            "project_id": s.project_id,
            "name": s.name,
            "goal": s.goal,
            "start_date": s.start_date.isoformat() if s.start_date else None,
            "end_date": s.end_date.isoformat() if s.end_date else None,
            "status": s.status,
        }
        for s in sprints
    ]


@router.post("")
@router.post("/", include_in_schema=False)
def create_sprint(
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project_id = data.get("project_id")
    name = (data.get("name") or "").strip()
    if not project_id or not name:
        raise HTTPException(status_code=400, detail="project_id and name are required")
    assert_project_manage(db, current_user, int(project_id))

    sprint = Sprint(
        project_id=int(project_id),
        name=name,
        goal=data.get("goal"),
        start_date=datetime.strptime(data["start_date"], "%Y-%m-%d").date() if data.get("start_date") else None,
        end_date=datetime.strptime(data["end_date"], "%Y-%m-%d").date() if data.get("end_date") else None,
        status=data.get("status", "planned"),
    )
    db.add(sprint)
    db.commit()
    db.refresh(sprint)
    return {
        "id": sprint.id,
        "project_id": sprint.project_id,
        "name": sprint.name,
        "goal": sprint.goal,
        "start_date": sprint.start_date.isoformat() if sprint.start_date else None,
        "end_date": sprint.end_date.isoformat() if sprint.end_date else None,
        "status": sprint.status,
    }


@router.get("/{sprint_id}/tasks")
def get_sprint_tasks(
    sprint_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_sprint_access(db, current_user, sprint_id)
    tasks = db.query(SprintTask).filter(SprintTask.sprint_id == sprint_id).all()
    return [
        {
            "id": t.id,
            "sprint_id": t.sprint_id,
            "title": t.title,
            "status": t.status,
            "estimated_hours": t.estimated_hours,
            "actual_hours": t.actual_hours,
            "assigned_to": t.assigned_to,
        }
        for t in tasks
    ]


@router.post("/{sprint_id}/tasks")
def create_sprint_task(
    sprint_id: int,
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = assert_sprint_access(db, current_user, sprint_id)
    assert_project_manage(db, current_user, sprint.project_id)
    title = (data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    task = SprintTask(
        sprint_id=sprint_id,
        change_request_id=data.get("change_request_id"),
        title=title,
        status=data.get("status", "todo"),
        estimated_hours=data.get("estimated_hours"),
        assigned_to=data.get("assigned_to"),
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return {
        "id": task.id,
        "sprint_id": task.sprint_id,
        "title": task.title,
        "status": task.status,
        "estimated_hours": task.estimated_hours,
        "actual_hours": task.actual_hours,
        "assigned_to": task.assigned_to,
    }


@router.put("/{sprint_id}/tasks/{task_id}")
def update_sprint_task(
    sprint_id: int,
    task_id: int,
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    sprint = assert_sprint_access(db, current_user, sprint_id)
    assert_project_manage(db, current_user, sprint.project_id)
    task = (
        db.query(SprintTask)
        .filter(SprintTask.id == task_id, SprintTask.sprint_id == sprint_id)
        .first()
    )
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if "status" in data:
        task.status = data["status"]
    if "actual_hours" in data:
        task.actual_hours = data["actual_hours"]
    if "title" in data:
        task.title = data["title"]
    db.commit()
    db.refresh(task)
    return {
        "id": task.id,
        "sprint_id": task.sprint_id,
        "title": task.title,
        "status": task.status,
        "estimated_hours": task.estimated_hours,
        "actual_hours": task.actual_hours,
        "assigned_to": task.assigned_to,
    }
