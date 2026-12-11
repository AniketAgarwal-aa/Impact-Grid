"""
Impact Grid - Admin Router (v6.0)
User mgmt + Analytics + Audit + Settings + IP Whitelist (IpWhitelist table) + Encryption
"""

import ipaddress
import json
import os
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from ..auth import generate_verification_token, hash_password
from ..constants import is_protected_admin
from ..database import get_db
from ..dependencies import require_admin
from ..models import (
    AuditLog,
    ChangeRequest,
    Company,
    ImpactAnalysis,
    IpWhitelist,
    Project,
    SystemSetting,
    User,
    UserSession,
)
from ..schemas import AdminUserCreate, AdminUserUpdate, RoleUpdate, SettingUpdate
from ..utils.audit import log_audit
from ..utils.email import send_verification_email
from ..websocket_manager import manager

router = APIRouter(prefix="/api/admin", tags=["Admin"])


def _assert_can_modify_role(actor: User, target: User) -> None:
    if is_protected_admin(target.email):
        raise HTTPException(
            status_code=403,
            detail="Super admin accounts cannot be modified or downgraded.",
        )


@router.patch("/users/{user_id}/verify")
async def verify_user(
    user_id: int,
    role: str | None = Query(default=None),
    body: RoleUpdate | None = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    """Admin verifies a user and assigns their role (supports query param or JSON body)."""
    chosen_role = (body.role if body else None) or role
    valid_roles = ("client", "project_manager", "admin")
    if chosen_role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Role must be one of: {valid_roles}")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    _assert_can_modify_role(current_user, user)

    user.is_verified = True
    user.role = chosen_role
    user.updated_at = datetime.utcnow()
    db.commit()

    log_audit(
        db,
        current_user.id,
        "VERIFY_USER",
        "user",
        user_id,
        details=f"Admin verified user {user.email} and assigned role: {chosen_role}",
    )
    return {"message": f"User verified and assigned role: {chosen_role}", "role": chosen_role}


@router.get("/users")
async def list_users(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    search: str = Query(""),
    role: str = Query(""),
    company_id: int | None = Query(None),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if search:
        query = query.filter(
            (User.full_name.ilike(f"%{search}%")) | (User.email.ilike(f"%{search}%"))
        )
    if role:
        query = query.filter(User.role == role)
    if company_id:
        query = query.filter(User.company_id == company_id)
    total = query.count()
    users = (
        query.order_by(desc(User.created_at))
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return {
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role,
                "company_id": u.company_id,
                "department": u.department,
                "designation": u.designation,
                "is_active": u.is_active,
                "is_verified": u.is_verified,
                "client_id": u.client_id,
                "last_login": u.last_login,
                "created_at": u.created_at,
            }
            for u in users
        ],
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit,
    }


@router.post("/users")
async def create_user(
    data: AdminUserCreate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email_norm = data.email.strip().lower()
    if db.query(User).filter(User.email == email_norm).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    if data.role not in ("client", "project_manager", "admin"):
        raise HTTPException(status_code=400, detail="Invalid role")
    if data.role == "admin" and is_protected_admin(email_norm):
        raise HTTPException(status_code=400, detail="Cannot create super admin accounts")

    verification_token = generate_verification_token()
    user = User(
        email=email_norm,
        original_email=email_norm,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        role=data.role,
        company_id=data.company_id,
        department=data.department,
        designation=data.designation,
        is_verified=bool(data.is_verified),
        email_verification_token=None if data.is_verified else verification_token,
        is_active=True,
        force_password_change=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    log_audit(
        db,
        current_user.id,
        "CREATE",
        "user",
        user.id,
        new_values={"email": email_norm, "role": data.role},
    )
    if not data.is_verified:
        send_verification_email(email_norm, verification_token)
    return {
        "id": user.id,
        "message": "User created." + ("" if data.is_verified else " Verification code sent to email."),
    }


@router.put("/users/{user_id}")
async def update_user(
    user_id: int,
    data: AdminUserUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    incoming = data.model_dump(exclude_unset=True)
    if "role" in incoming:
        if incoming["role"] not in ("client", "project_manager", "admin"):
            raise HTTPException(status_code=400, detail="Invalid role")
        _assert_can_modify_role(current_user, user)
    old = {"role": user.role, "is_active": user.is_active}
    for k, v in incoming.items():
        setattr(user, k, v)
    user.updated_at = datetime.utcnow()
    revoked = (
        ("is_active" in incoming and not user.is_active)
        or ("role" in incoming and incoming["role"] != old["role"])
        or ("company_id" in incoming)
    )
    if revoked:
        db.query(UserSession).filter(UserSession.user_id == user.id).delete()
        try:
            prefs = json.loads(user.preferences or "{}")
            prefs.pop("active_jti", None)
            user.preferences = json.dumps(prefs)
        except (ValueError, TypeError):
            pass
    db.commit()
    if revoked:
        await manager.disconnect_user(user_id, code=1008, reason="Account permissions or status changed")
    log_audit(
        db,
        current_user.id,
        "UPDATE",
        "user",
        user_id,
        old_values=old,
        new_values=incoming,
    )
    return {"message": "User updated"}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot delete own account")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if is_protected_admin(user.email):
        raise HTTPException(status_code=403, detail="Super admin accounts cannot be deleted")
    log_audit(db, current_user.id, "DELETE", "user", user_id, details=f"Deleted: {user.email}")
    db.delete(user)
    db.commit()
    return {"message": "User deleted"}


@router.put("/users/{user_id}/role")
async def update_role(
    user_id: int,
    data: RoleUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    valid_roles = ["client", "project_manager", "admin"]
    if data.role not in valid_roles:
        raise HTTPException(status_code=400, detail=f"Role must be one of: {valid_roles}")
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    _assert_can_modify_role(current_user, user)
    old_role = user.role
    user.role = data.role
    user.updated_at = datetime.utcnow()
    db.commit()
    log_audit(
        db,
        current_user.id,
        "UPDATE",
        "user",
        user_id,
        old_values={"role": old_role},
        new_values={"role": data.role},
    )
    return {"message": f"Role updated to {data.role}"}


@router.get("/analytics/overview")
async def analytics_overview(
    current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    total_users = db.query(func.count(User.id)).scalar() or 0
    active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0
    total_companies = db.query(func.count(Company.id)).scalar() or 0
    total_projects = db.query(func.count(Project.id)).scalar() or 0
    active_projects = db.query(func.count(Project.id)).filter(Project.status == "active").scalar() or 0
    total_analyses = db.query(func.count(ImpactAnalysis.id)).scalar() or 0
    total_crs = db.query(func.count(ChangeRequest.id)).scalar() or 0
    pending = (
        db.query(func.count(ChangeRequest.id))
        .filter(ChangeRequest.status.in_(["submitted", "under_review"]))
        .scalar()
        or 0
    )
    recent = (
        db.query(func.count(User.id))
        .filter(User.created_at >= datetime.utcnow() - timedelta(days=30))
        .scalar()
        or 0
    )
    roles = db.query(User.role, func.count(User.id)).group_by(User.role).all()
    return {
        "total_users": total_users,
        "active_users": active_users,
        "total_companies": total_companies,
        "total_projects": total_projects,
        "active_projects": active_projects,
        "total_analyses": total_analyses,
        "total_change_requests": total_crs,
        "pending_requests": pending,
        "recent_signups": recent,
        "users_by_role": {r[0]: r[1] for r in roles},
    }


@router.get("/analytics/users")
async def analytics_users(
    period: str = "month",
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    days = {"week": 7, "month": 30, "year": 365}.get(period, 30)
    start = datetime.utcnow() - timedelta(days=days)
    return {
        "period": period,
        "new_users": db.query(func.count(User.id)).filter(User.created_at >= start).scalar() or 0,
        "active_logins": db.query(func.count(User.id)).filter(User.last_login >= start).scalar() or 0,
    }


@router.get("/analytics/projects")
async def analytics_projects(
    current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    statuses = db.query(Project.status, func.count(Project.id)).group_by(Project.status).all()
    stages = db.query(Project.stage, func.count(Project.id)).group_by(Project.stage).all()
    return {
        "by_status": {s[0]: s[1] for s in statuses},
        "by_stage": {s[0]: s[1] for s in stages},
    }


@router.get("/audit-logs")
async def list_audit_logs(
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    action: str = Query(""),
    entity_type: str = Query(""),
    user_id: int | None = Query(None),
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if entity_type:
        query = query.filter(AuditLog.entity_type == entity_type)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    total = query.count()
    logs = (
        query.order_by(desc(AuditLog.created_at))
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    user_ids = {log.user_id for log in logs if log.user_id}
    users_map = {
        u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()
    } if user_ids else {}

    result = []
    for log in logs:
        u = users_map.get(log.user_id) if log.user_id else None
        result.append(
            {
                "id": log.id,
                "user_id": log.user_id,
                "user_name": u.full_name if u else "System",
                "user_email": u.email if u else None,
                "action": log.action,
                "entity_type": log.entity_type,
                "entity_id": log.entity_id,
                "ip_address": log.ip_address,
                "details": log.details,
                "created_at": log.created_at,
            }
        )
    return {
        "logs": result,
        "total": total,
        "page": page,
        "pages": (total + limit - 1) // limit,
    }


@router.get("/settings")
async def get_settings_list(
    current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    settings = db.query(SystemSetting).order_by(SystemSetting.category).all()
    return [
        {
            "id": s.id,
            "key": s.key,
            "value": "***" if "password" in s.key.lower() and s.value else s.value,
            "type": s.type,
            "description": s.description,
            "category": s.category,
        }
        for s in settings
    ]


@router.put("/settings/{key}")
async def update_setting(
    key: str,
    data: SettingUpdate,
    current_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    s = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if not s:
        raise HTTPException(status_code=404, detail="Setting not found")
    old = s.value
    s.value = data.value
    s.updated_by = current_user.id
    s.updated_at = datetime.utcnow()
    db.commit()
    log_audit(
        db,
        current_user.id,
        "UPDATE",
        "system_setting",
        s.id,
        old_values={"value": "***" if "password" in key.lower() else old},
        new_values={"value": "***" if "password" in key.lower() else data.value},
    )
    return {"message": f"Setting '{key}' updated"}


# ── IP Whitelisting (Unified with IpWhitelist DB table) ───────────────────────

@router.get("/ip-whitelist")
async def get_ip_whitelist(
    current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    rows = db.query(IpWhitelist).order_by(IpWhitelist.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "company_id": r.company_id,
            "ip_range": r.ip_range,
            "description": r.description,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/ip-whitelist")
async def add_ip_whitelist(
    data: dict, current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    ip_range = (data.get("ip_range") or "").strip()
    description = (data.get("description") or "").strip()
    if not ip_range:
        raise HTTPException(400, "ip_range is required")
    try:
        normalized = str(ipaddress.ip_network(ip_range, strict=False))
    except ValueError:
        raise HTTPException(400, "Invalid CIDR or IP address format")

    existing = db.query(IpWhitelist).filter(IpWhitelist.ip_range == normalized).first()
    if existing:
        raise HTTPException(400, "IP range already exists")

    entry = IpWhitelist(
        company_id=current_user.company_id,
        ip_range=normalized,
        description=description,
        created_by=current_user.id,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    log_audit(db, current_user.id, "UPDATE", "security", entry.id, details=f"Added IP to whitelist: {normalized}")
    return {
        "id": entry.id,
        "ip_range": entry.ip_range,
        "description": entry.description,
        "created_at": entry.created_at.isoformat() if entry.created_at else None,
    }


@router.delete("/ip-whitelist/{entry_id}")
async def remove_ip_whitelist(
    entry_id: int, current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    entry = db.query(IpWhitelist).filter(IpWhitelist.id == entry_id).first()
    if not entry:
        raise HTTPException(404, "Not found")
    ip_range = entry.ip_range
    db.delete(entry)
    db.commit()
    log_audit(db, current_user.id, "UPDATE", "security", entry_id, details=f"Removed IP from whitelist: {ip_range}")
    return {"message": "IP removed from whitelist"}


@router.get("/encryption/status")
async def get_encryption_status(current_user: User = Depends(require_admin)):
    key = os.getenv("ENCRYPTION_KEY")
    return {
        "enabled": True,
        "algorithm": "Fernet (AES-128-CBC + HMAC-SHA256)",
        "key_configured": bool(key),
        "key_source": "environment" if key else "derived-dev-key",
    }


@router.post("/encryption/rotate-key")
async def rotate_encryption_key(
    current_user: User = Depends(require_admin), db: Session = Depends(get_db)
):
    from cryptography.fernet import Fernet

    from ..utils.encryption import rotate_key

    new_key = Fernet.generate_key().decode()
    rotate_key(new_key)
    log_audit(db, current_user.id, "UPDATE", "security", None, details="Rotated encryption key")
    return {
        "message": "Key rotated in runtime. Persist ENCRYPTION_KEY securely in your environment manager.",
    }
