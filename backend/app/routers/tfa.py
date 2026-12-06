"""
2FA / TOTP Router (v6.0)
Persists TOTP secret, enabled status, and SHA-256 hashed backup codes in TFASecret table
(with safe fallback migration from legacy user.preferences.tfa).
"""

import base64
import io
import json
import secrets
import string

import pyotp
import qrcode
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import (
    create_access_token,
    create_refresh_token,
    hash_token_value,
    verify_hashed_token_value,
)
from ..database import get_db
from ..dependencies import get_current_user, get_current_user_allow_pending_2fa
from ..models import TFASecret, User, UserSession
from ..utils.audit import log_audit

router = APIRouter(prefix="/api/auth/2fa", tags=["2FA"])

APP_NAME = "Impact Grid"
BACKUP_CODE_COUNT = 8


class TFAVerifyRequest(BaseModel):
    code: str


class TFADisableRequest(BaseModel):
    code: str


def _generate_backup_codes() -> list[str]:
    alphabet = string.ascii_uppercase + string.digits
    return ["".join(secrets.choice(alphabet) for _ in range(8)) for _ in range(BACKUP_CODE_COUNT)]


def _get_or_migrate_tfa_row(user: User, db: Session) -> TFASecret | None:
    row = db.query(TFASecret).filter(TFASecret.user_id == user.id).first()
    if row:
        return row
    try:
        prefs = json.loads(user.preferences or "{}")
        legacy_tfa = prefs.get("tfa") if isinstance(prefs, dict) else None
    except (ValueError, TypeError):
        legacy_tfa = None
    if legacy_tfa and legacy_tfa.get("secret"):
        raw_codes = legacy_tfa.get("backup_codes") or []
        hashed = [
            c if len(c) == 64 else hash_token_value(c)
            for c in raw_codes
            if isinstance(c, str) and c
        ]
        row = TFASecret(
            user_id=user.id,
            secret=legacy_tfa["secret"],
            enabled=bool(legacy_tfa.get("enabled")),
            backup_codes=json.dumps(hashed),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def verify_user_2fa_code(user: User, code: str, db: Session, consume_backup: bool = True) -> bool:
    """Verify a TOTP code or one-time backup code for a user."""
    if not code:
        return False
    row = _get_or_migrate_tfa_row(user, db)
    if not row or not row.enabled or not row.secret:
        return False

    totp = pyotp.TOTP(row.secret)
    if totp.verify(code.strip(), valid_window=1):
        return True

    try:
        stored_hashes: list[str] = json.loads(row.backup_codes or "[]")
    except (ValueError, TypeError):
        stored_hashes = []

    normalized = code.strip().upper()
    for idx, h in enumerate(stored_hashes):
        if verify_hashed_token_value(normalized, h):
            if consume_backup:
                remaining = [c for i, c in enumerate(stored_hashes) if i != idx]
                row.backup_codes = json.dumps(remaining)
                db.commit()
            return True
    return False


@router.post("/setup")
async def setup_2fa(
    current_user: User = Depends(get_current_user_allow_pending_2fa),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if row and row.enabled:
        raise HTTPException(400, "2FA is already enabled. Disable it first.")

    secret = pyotp.random_base32()
    if row:
        row.secret = secret
        row.enabled = False
        row.backup_codes = json.dumps([])
    else:
        row = TFASecret(
            user_id=current_user.id,
            secret=secret,
            enabled=False,
            backup_codes=json.dumps([]),
        )
        db.add(row)
    db.commit()

    uri = pyotp.TOTP(secret).provisioning_uri(name=current_user.email, issuer_name=APP_NAME)
    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    return {
        "secret": secret,
        "qr_data_url": f"data:image/png;base64,{base64.b64encode(buf.read()).decode('ascii')}",
        "provisioning_uri": uri,
        "message": "Scan the QR code with Google Authenticator, then call /verify to enable.",
    }


@router.get("/qr")
async def get_qr_image(
    current_user: User = Depends(get_current_user_allow_pending_2fa),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if not row or not row.secret:
        raise HTTPException(400, "Run /setup first.")

    uri = pyotp.TOTP(row.secret).provisioning_uri(name=current_user.email, issuer_name=APP_NAME)
    qr = qrcode.QRCode(box_size=8, border=2)
    qr.add_data(uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@router.post("/verify")
async def verify_and_enable_2fa(
    data: TFAVerifyRequest,
    current_user: User = Depends(get_current_user_allow_pending_2fa),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if not row or not row.secret:
        raise HTTPException(400, "Call /setup first.")
    if row.enabled:
        raise HTTPException(400, "2FA already enabled.")

    totp = pyotp.TOTP(row.secret)
    if not totp.verify(data.code.strip(), valid_window=1):
        raise HTTPException(400, "Invalid TOTP code. Please try again.")

    backup_codes = _generate_backup_codes()
    hashed_codes = [hash_token_value(c) for c in backup_codes]

    row.enabled = True
    row.backup_codes = json.dumps(hashed_codes)

    token_data = {
        "sub": str(current_user.id),
        "email": current_user.email,
        "role": current_user.role,
        "tfa_verified": True,
    }
    access_token, access_jti = create_access_token(token_data)
    refresh_token = create_refresh_token(token_data)

    try:
        prefs = json.loads(current_user.preferences or "{}")
        if not isinstance(prefs, dict):
            prefs = {}
    except (ValueError, TypeError):
        prefs = {}
    prefs["active_jti"] = access_jti
    prefs.pop("tfa", None)
    current_user.preferences = json.dumps(prefs)

    db.query(UserSession).filter(UserSession.user_id == current_user.id).delete()
    from datetime import datetime, timedelta
    db.add(
        UserSession(
            user_id=current_user.id,
            token=refresh_token,
            expires_at=datetime.utcnow() + timedelta(days=7),
        )
    )
    db.commit()
    log_audit(db, current_user.id, "ENABLE_2FA", "user", current_user.id)

    return {
        "success": True,
        "backup_codes": backup_codes,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "message": "2FA enabled. Save these backup codes in a safe place!",
    }


@router.get("/status")
async def get_2fa_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if not row:
        return {"enabled": False, "backup_codes_remaining": 0}
    try:
        codes = json.loads(row.backup_codes or "[]")
    except (ValueError, TypeError):
        codes = []
    return {
        "enabled": bool(row.enabled),
        "backup_codes_remaining": len([c for c in codes if c]),
    }


@router.get("/backup-codes")
async def get_backup_codes(
    current_user: User = Depends(get_current_user_allow_pending_2fa),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if not row or not row.enabled:
        raise HTTPException(400, "2FA is not enabled.")

    new_codes = _generate_backup_codes()
    row.backup_codes = json.dumps([hash_token_value(c) for c in new_codes])
    db.commit()
    log_audit(db, current_user.id, "REGENERATE_2FA_BACKUP_CODES", "user", current_user.id)
    return {"backup_codes": new_codes}


@router.post("/disable")
async def disable_2fa(
    data: TFADisableRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _get_or_migrate_tfa_row(current_user, db)
    if not row or not row.enabled:
        raise HTTPException(400, "2FA is not enabled.")

    if not verify_user_2fa_code(current_user, data.code, db, consume_backup=False):
        raise HTTPException(400, "Invalid code.")

    row.enabled = False
    row.secret = ""
    row.backup_codes = json.dumps([])
    db.commit()
    log_audit(db, current_user.id, "DISABLE_2FA", "user", current_user.id)
    return {"success": True, "message": "2FA disabled."}
