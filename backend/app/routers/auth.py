"""
Impact Grid v6.0 - Auth Router
Supports registration, email OTP verification, password/2FA login,
single-device session enforcement, and atomic refresh token rotation with replay detection.
"""

import json
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_verification_token,
    hash_password,
    verify_password,
)
from ..core.config import get_settings
from ..database import get_db
from ..dependencies import get_current_user
from ..models import TFASecret, User, UserSession
from ..real_ip import get_client_ip
from ..schemas import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    RefreshTokenRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    UserProfileUpdate,
    UserRegister,
    VerifyEmailRequest,
)
from ..utils.audit import log_audit
from ..utils.email import (
    send_password_reset_email,
    send_verification_email,
    send_welcome_email,
)
from ..websocket_manager import manager
from .tfa import verify_user_2fa_code

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

REFRESH_COOKIE_NAME = "impact_grid_refresh"
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60
_login_attempt_cache: dict[str, list[float]] = {}
_MAX_LOGIN_CACHE_KEYS = 5000


def _set_refresh_cookie(response: Response, refresh_token: str, expires_days: int) -> None:
    cfg = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=cfg.is_production,
        samesite="none" if cfg.is_production else "lax",
        max_age=expires_days * 86400,
        path="/api/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    cfg = get_settings()
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/auth",
        secure=cfg.is_production,
        samesite="none" if cfg.is_production else "lax",
    )


def _verify_cookie_csrf(request: Request) -> None:
    cfg = get_settings()
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin and origin not in cfg.cors_origins_list:
        raise HTTPException(status_code=403, detail="Cross-origin refresh rejected")
    if cfg.is_production and not request.headers.get("x-requested-with") and not origin:
        raise HTTPException(status_code=403, detail="CSRF header or Origin required for cookie refresh")

VERIFY_CODE_TTL_MINUTES = 15
RESEND_MIN_SECONDS = 60
RESEND_MAX_PER_HOUR = 3
RESET_CODE_TTL_MINUTES = 10


def _require_email_verification(db: Session) -> bool:
    from ..models import SystemSetting

    setting = (
        db.query(SystemSetting)
        .filter(SystemSetting.key == "auth.require_email_verification")
        .first()
    )
    return setting.value.lower() == "true" if setting and setting.value else False


def _load_prefs(user: User) -> dict:
    try:
        parsed = json.loads(user.preferences or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _save_prefs(user: User, prefs: dict) -> None:
    user.preferences = json.dumps(prefs)


def _set_verification_meta(user: User) -> None:
    prefs = _load_prefs(user)
    now = datetime.utcnow()
    prefs.setdefault("email_verification", {})
    prefs["email_verification"]["expires_at"] = (
        now + timedelta(minutes=VERIFY_CODE_TTL_MINUTES)
    ).isoformat()
    prefs["email_verification"]["last_sent_at"] = now.isoformat()
    _save_prefs(user, prefs)


def _can_resend_verification(user: User) -> tuple[bool, str | None]:
    prefs = _load_prefs(user)
    meta = (prefs.get("email_verification") or {}) if isinstance(prefs, dict) else {}
    now = datetime.utcnow()

    last_sent_raw = meta.get("last_sent_at")
    if last_sent_raw:
        try:
            last_sent = datetime.fromisoformat(last_sent_raw)
            if (now - last_sent).total_seconds() < RESEND_MIN_SECONDS:
                return False, "Please wait before requesting another code."
        except ValueError:
            pass

    window_start_raw = meta.get("window_start_at")
    count = int(meta.get("send_count") or 0)
    if window_start_raw:
        try:
            window_start = datetime.fromisoformat(window_start_raw)
            if (now - window_start).total_seconds() >= 3600:
                window_start = now
                count = 0
        except ValueError:
            window_start = now
            count = 0
    else:
        window_start = now
        count = 0

    if count >= RESEND_MAX_PER_HOUR:
        return False, "Too many verification requests. Please try again later."

    meta["window_start_at"] = window_start.isoformat()
    meta["send_count"] = count + 1
    prefs["email_verification"] = meta
    _save_prefs(user, prefs)
    return True, None


def _verification_not_expired(user: User) -> bool:
    prefs = _load_prefs(user)
    meta = (prefs.get("email_verification") or {}) if isinstance(prefs, dict) else {}
    expires_raw = meta.get("expires_at")
    if not expires_raw:
        return True
    try:
        expires = datetime.fromisoformat(expires_raw)
        return expires >= datetime.utcnow()
    except ValueError:
        return True


def _is_2fa_enabled(db: Session, user: User) -> bool:
    row = db.query(TFASecret).filter(TFASecret.user_id == user.id).first()
    if row:
        return bool(row.enabled and row.secret)
    prefs = _load_prefs(user)
    tfa_data = prefs.get("tfa", {}) if isinstance(prefs, dict) else {}
    return bool(tfa_data.get("enabled") and tfa_data.get("secret"))


@router.post("/register")
async def register(data: UserRegister, request: Request, db: Session = Depends(get_db)):
    normalized_email = data.email.strip().lower()
    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    verification_token = generate_verification_token()
    user = User(
        email=normalized_email,
        original_email=normalized_email,
        password_hash=hash_password(data.password),
        full_name=data.full_name.strip(),
        designation=data.designation,
        email_verification_token=verification_token,
        is_verified=False,
        role="unknown",
    )
    _set_verification_meta(user)
    db.add(user)
    db.commit()
    db.refresh(user)

    send_verification_email(normalized_email, verification_token)

    log_audit(
        db,
        user.id,
        "REGISTER",
        "user",
        user.id,
        ip_address=get_client_ip(request),
        details=f"New user: {normalized_email} (pending email verification & admin role assignment)",
    )

    return {
        "message": "Registration successful. Please verify your email before signing in.",
        "user_id": user.id,
        "email": user.email,
        "verification_required": True,
    }


class LoginRequest(BaseModel):
    email: str
    password: str | None = None
    remember_me: bool = False
    tfa_mode: bool = False
    tfa_code: str | None = None
    login_role: str | None = None


@router.post("/login")
async def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    client_ip = get_client_ip(request)
    email_norm = data.email.strip().lower()
    attempt_key = f"{client_ip}:{email_norm}"
    now = time.time()
    if len(_login_attempt_cache) > _MAX_LOGIN_CACHE_KEYS:
        stale = [k for k, v in _login_attempt_cache.items() if not v or (now - v[-1]) >= LOGIN_WINDOW_SECONDS][:1000]
        for k in stale:
            _login_attempt_cache.pop(k, None)
    recent_attempts = [
        ts for ts in _login_attempt_cache.get(attempt_key, []) if (now - ts) < LOGIN_WINDOW_SECONDS
    ]
    _login_attempt_cache[attempt_key] = recent_attempts
    if len(recent_attempts) >= MAX_LOGIN_ATTEMPTS:
        retry_after = int(LOGIN_WINDOW_SECONDS - (now - recent_attempts[0]))
        raise HTTPException(
            status_code=429,
            detail=f"Too many login attempts. Try again in {max(retry_after, 1)} seconds.",
        )

    user = db.query(User).filter(User.email == email_norm).first()

    if data.tfa_mode:
        if not user:
            recent_attempts.append(now)
            _login_attempt_cache[attempt_key] = recent_attempts
            raise HTTPException(status_code=401, detail="Invalid email or 2FA code")
    else:
        if not data.password:
            raise HTTPException(status_code=400, detail="Password is required")
        if not user or not verify_password(data.password, user.password_hash):
            recent_attempts.append(now)
            _login_attempt_cache[attempt_key] = recent_attempts
            raise HTTPException(status_code=401, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="Account is deactivated. Contact your administrator.",
        )
    if not user.role or user.role == "unknown":
        raise HTTPException(
            status_code=403,
            detail="Account pending admin verification. Please contact your administrator.",
        )
    if not user.is_verified:
        raise HTTPException(
            status_code=403,
            detail="Email not verified. Please check your inbox and enter the verification code.",
        )

    if data.login_role and data.login_role != "auto" and user.role != data.login_role:
        raise HTTPException(
            status_code=403,
            detail=f"This account does not have the '{data.login_role.replace('_', ' ')}' role. Please use the correct login tab.",
        )

    tfa_enabled = _is_2fa_enabled(db, user)
    if data.tfa_mode:
        if not tfa_enabled:
            raise HTTPException(status_code=400, detail="2FA is not set up for this account")
        if not data.tfa_code or not verify_user_2fa_code(user, data.tfa_code, db):
            recent_attempts.append(now)
            _login_attempt_cache[attempt_key] = recent_attempts
            raise HTTPException(status_code=401, detail="Invalid email or 2FA code")
    elif tfa_enabled:
        if not data.tfa_code:
            raise HTTPException(
                status_code=400,
                detail="2FA code required. Please enter your TOTP code from your authenticator app.",
            )
        if not verify_user_2fa_code(user, data.tfa_code, db):
            recent_attempts.append(now)
            _login_attempt_cache[attempt_key] = recent_attempts
            raise HTTPException(status_code=400, detail="Invalid 2FA code")

    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "tfa_verified": True,
    }
    access_token, access_jti = create_access_token(token_data)
    refresh_days = 30 if data.remember_me else 7
    refresh_token = create_refresh_token(token_data, expires_days=refresh_days)

    # Single-device session enforcement
    db.query(UserSession).filter(UserSession.user_id == user.id).delete()
    prefs = _load_prefs(user)
    prefs["active_jti"] = access_jti
    _save_prefs(user, prefs)

    user.last_login = datetime.utcnow()
    session_duration = timedelta(days=30) if data.remember_me else timedelta(days=1)
    session = UserSession(
        user_id=user.id,
        token=refresh_token,
        ip_address=client_ip,
        user_agent=request.headers.get("user-agent"),
        expires_at=datetime.utcnow() + session_duration,
    )
    db.add(session)
    db.commit()
    _login_attempt_cache.pop(attempt_key, None)

    log_audit(db, user.id, "LOGIN", "user", user.id, ip_address=client_ip, company_id=user.company_id)

    resp = JSONResponse(
        content={
            "access_token": access_token,
            "refresh_token": refresh_token,
            "requires_2fa": tfa_enabled,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "role": user.role,
                "avatar_url": user.avatar_url,
                "department": user.department,
                "designation": user.designation,
                "company_id": user.company_id,
                "client_id": user.client_id,
                "is_verified": user.is_verified,
                "force_password_change": user.force_password_change,
            },
        }
    )
    _set_refresh_cookie(resp, refresh_token, refresh_days)
    return resp


@router.post("/refresh")
async def refresh_token(
    request: Request,
    data: RefreshTokenRequest | None = Body(default=None),
    db: Session = Depends(get_db),
):
    raw_refresh = data.refresh_token if (data and data.refresh_token) else None
    used_cookie = False
    if not raw_refresh:
        raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
        used_cookie = True
    if not raw_refresh:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    if used_cookie:
        _verify_cookie_csrf(request)

    payload = decode_token(raw_refresh, expected_type="refresh")
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    try:
        uid = int(payload.get("sub", 0))
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user = db.query(User).filter(User.id == uid).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    if _require_email_verification(db) and not user.is_verified:
        raise HTTPException(status_code=403, detail="Email verification required")

    session = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user.id,
            UserSession.token == raw_refresh,
        )
        .first()
    )
    if not session:
        # Replay / rotated token reuse: revoke active sessions for safety
        db.query(UserSession).filter(UserSession.user_id == user.id).delete()
        prefs = _load_prefs(user)
        prefs.pop("active_jti", None)
        _save_prefs(user, prefs)
        db.commit()
        await manager.disconnect_user(user.id, code=1008, reason="Session revoked due to refresh replay")
        log_audit(
            db,
            user.id,
            "SECURITY_REFRESH_REPLAY",
            "user",
            user.id,
            ip_address=get_client_ip(request),
            details="Detected reuse of rotated/revoked refresh token; revoked all sessions",
        )
        err_resp = JSONResponse(
            status_code=401,
            content={"detail": "Refresh token has been rotated or revoked"},
        )
        _clear_refresh_cookie(err_resp)
        return err_resp

    if session.expires_at and session.expires_at < datetime.utcnow():
        db.delete(session)
        db.commit()
        err_resp = JSONResponse(status_code=401, content={"detail": "Refresh token expired"})
        _clear_refresh_cookie(err_resp)
        return err_resp

    token_data = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "tfa_verified": payload.get("tfa_verified") is True,
    }
    new_access, new_jti = create_access_token(token_data)
    new_refresh = create_refresh_token(token_data)

    session.token = new_refresh
    session.expires_at = datetime.utcnow() + timedelta(days=7)
    prefs = _load_prefs(user)
    prefs["active_jti"] = new_jti
    _save_prefs(user, prefs)
    user.last_login = datetime.utcnow()
    db.commit()

    resp = JSONResponse(
        content={
            "access_token": new_access,
            "refresh_token": new_refresh,
            "token_type": "bearer",
        }
    )
    _set_refresh_cookie(resp, new_refresh, 7)
    return resp


@router.post("/logout")
async def logout(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    db.query(UserSession).filter(UserSession.user_id == current_user.id).delete()
    prefs = _load_prefs(current_user)
    prefs.pop("active_jti", None)
    _save_prefs(current_user, prefs)
    db.commit()
    await manager.disconnect_user(current_user.id, code=1000, reason="Logged out")
    log_audit(db, current_user.id, "LOGOUT", "user", current_user.id)
    resp = JSONResponse(content={"message": "Logged out successfully"})
    _clear_refresh_cookie(resp)
    return resp


@router.post("/verify-email")
async def verify_email(data: VerifyEmailRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email_verification_token == data.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid verification code")
    if not _verification_not_expired(user):
        raise HTTPException(status_code=400, detail="Verification code expired")
    user.is_verified = True
    user.email_verification_token = None
    prefs = _load_prefs(user)
    if "email_verification" in prefs:
        prefs.pop("email_verification", None)
        _save_prefs(user, prefs)
    db.commit()
    send_welcome_email(user.email, user.full_name)
    log_audit(db, user.id, "VERIFY_EMAIL", "user", user.id)
    return {"message": "Email verified! You can now login."}


@router.post("/resend-verification")
async def resend_verification(
    data: ResendVerificationRequest, db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.email == data.email.strip().lower()).first()
    if not user or user.is_verified:
        return {"message": "If the email exists and is unverified, a code has been sent."}
    if not _require_email_verification(db):
        return {"message": "Email verification is not required."}
    ok, reason = _can_resend_verification(user)
    if not ok:
        raise HTTPException(status_code=429, detail=reason or "Too many requests")
    token = generate_verification_token()
    user.email_verification_token = token
    _set_verification_meta(user)
    db.commit()
    send_verification_email(user.email, token)
    return {"message": "Verification email sent"}


@router.post("/forgot-password")
async def forgot_password(data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email.strip().lower()).first()
    if user:
        token = generate_verification_token()
        user.password_reset_token = token
        user.password_reset_expires = datetime.utcnow() + timedelta(minutes=RESET_CODE_TTL_MINUTES)
        db.commit()
        send_password_reset_email(user.email, token)
    return {"message": "If the email exists, a reset code has been sent."}


@router.post("/reset-password")
async def reset_password(data: ResetPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.password_reset_token == data.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset code")
    if user.password_reset_expires and user.password_reset_expires < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Reset code expired (valid for 10 minutes)")
    user.password_hash = hash_password(data.new_password)
    user.password_reset_token = None
    user.password_reset_expires = None
    user.force_password_change = False
    # Invalidate existing sessions on password reset
    db.query(UserSession).filter(UserSession.user_id == user.id).delete()
    prefs = _load_prefs(user)
    prefs.pop("active_jti", None)
    _save_prefs(user, prefs)
    db.commit()
    await manager.disconnect_user(user.id, code=1008, reason="Password reset")
    log_audit(db, user.id, "RESET_PASSWORD", "user", user.id)
    return {"message": "Password reset successfully."}


@router.get("/me")
async def get_me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "company_id": current_user.company_id,
        "department": current_user.department,
        "designation": current_user.designation,
        "phone": current_user.phone,
        "avatar_url": current_user.avatar_url,
        "is_active": current_user.is_active,
        "is_verified": current_user.is_verified,
        "force_password_change": current_user.force_password_change,
        "client_id": current_user.client_id,
        "last_login": current_user.last_login,
        "created_at": current_user.created_at,
    }


@router.put("/me")
async def update_profile(
    data: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(current_user, key, value)
    current_user.updated_at = datetime.utcnow()
    db.commit()
    log_audit(
        db,
        current_user.id,
        "UPDATE",
        "user",
        current_user.id,
        details="Profile updated",
    )
    return {"message": "Profile updated successfully"}


@router.post("/change-password")
async def change_password(
    data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(data.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    current_user.password_hash = hash_password(data.new_password)
    current_user.force_password_change = False
    current_user.updated_at = datetime.utcnow()
    db.commit()
    log_audit(db, current_user.id, "CHANGE_PASSWORD", "user", current_user.id)
    return {"message": "Password changed successfully"}
