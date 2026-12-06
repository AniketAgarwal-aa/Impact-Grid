"""Centralized tenant-isolated, role-aware, object-level authorization."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import (
    ChangeRequest,
    ImpactAnalysis,
    Project,
    ProjectAssignment,
    ProjectClient,
    Requirement,
    Scenario,
    Sprint,
    User,
)


def is_platform_admin(user: User) -> bool:
    return user.role == "admin"


def is_pm_or_admin(user: User) -> bool:
    return user.role in ("admin", "project_manager")


def get_accessible_project_ids(db: Session, user: User) -> list[int] | None:
    """Return list of accessible project IDs, or None for platform admin (all projects)."""
    if is_platform_admin(user):
        return None
    if user.role == "project_manager":
        if user.company_id is None:
            rows = db.query(Project.id).filter(Project.owner_id == user.id).all()
        else:
            rows = db.query(Project.id).filter(Project.company_id == user.company_id).all()
        return [r[0] for r in rows]

    assigned = db.query(ProjectAssignment.project_id).filter(ProjectAssignment.user_id == user.id).all()
    linked = db.query(ProjectClient.project_id).filter(ProjectClient.client_id == user.id).all()
    owned = db.query(Project.id).filter(Project.owner_id == user.id).all()
    return sorted({r[0] for r in (*assigned, *linked, *owned)})


def assert_project_access(db: Session, user: User, project_id: int) -> Project:
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if is_platform_admin(user):
        return project
    if user.role == "project_manager":
        if user.company_id is not None and project.company_id == user.company_id:
            return project
        if project.owner_id == user.id:
            return project
        raise HTTPException(status_code=403, detail="Access denied")

    if project.owner_id == user.id:
        return project
    assigned = (
        db.query(ProjectAssignment)
        .filter(ProjectAssignment.project_id == project_id, ProjectAssignment.user_id == user.id)
        .first()
    )
    if assigned:
        return project
    linked = (
        db.query(ProjectClient)
        .filter(ProjectClient.project_id == project_id, ProjectClient.client_id == user.id)
        .first()
    )
    if linked:
        return project
    raise HTTPException(status_code=403, detail="Access denied")


def assert_project_manage(db: Session, user: User, project_id: int) -> Project:
    project = assert_project_access(db, user, project_id)
    if not is_pm_or_admin(user):
        raise HTTPException(status_code=403, detail="Project Manager or Admin access required")
    return project


def assert_requirement_access(db: Session, user: User, requirement_id: int) -> Requirement:
    req = db.query(Requirement).filter(Requirement.id == requirement_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    assert_project_access(db, user, req.project_id)
    return req


def assert_change_request_access(db: Session, user: User, cr_id: int) -> ChangeRequest:
    cr = db.query(ChangeRequest).filter(ChangeRequest.id == cr_id).first()
    if not cr:
        raise HTTPException(status_code=404, detail="Change request not found")
    req = db.query(Requirement).filter(Requirement.id == cr.requirement_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Parent requirement not found")
    assert_project_access(db, user, req.project_id)
    return cr


def assert_analysis_access(db: Session, user: User, analysis_id: int) -> ImpactAnalysis:
    analysis = db.query(ImpactAnalysis).filter(ImpactAnalysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")
    assert_change_request_access(db, user, analysis.change_request_id)
    return analysis


def assert_scenario_access(db: Session, user: User, scenario_id: int) -> Scenario:
    scenario = db.query(Scenario).filter(Scenario.id == scenario_id).first()
    if not scenario:
        raise HTTPException(status_code=404, detail="Scenario not found")
    if scenario.project_id:
        assert_project_access(db, user, scenario.project_id)
    elif scenario.analysis_id:
        assert_analysis_access(db, user, scenario.analysis_id)
    elif not is_platform_admin(user) and scenario.created_by != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return scenario


def assert_sprint_access(db: Session, user: User, sprint_id: int) -> Sprint:
    sprint = db.query(Sprint).filter(Sprint.id == sprint_id).first()
    if not sprint:
        raise HTTPException(status_code=404, detail="Sprint not found")
    assert_project_access(db, user, sprint.project_id)
    return sprint
