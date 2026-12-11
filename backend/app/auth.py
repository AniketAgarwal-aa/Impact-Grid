"""Impact Grid - JWT & Password Auth Helpers."""

import hashlib
import os
import secrets
import string
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from jwt import InvalidTokenError as JWTError

from .core.config import get_settings

settings = get_settings()

SECRET_KEY = os.getenv("SECRET_KEY", settings.SECRET_KEY)
ALGORITHM = settings.ALGORITHM
ACCESS_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", settings.ACCESS_TOKEN_EXPIRE_MINUTES))
REFRESH_EXPIRE_DAYS = settings.REFRESH_TOKEN_EXPIRE_DAYS
SESSION_TIMEOUT_MINUTES = settings.SESSION_TIMEOUT_MINUTES
BCRYPT_ROUNDS = 12


def _secret() -> str:
    return os.getenv("SECRET_KEY") or get_settings().SECRET_KEY


def hash_password(password: str) -> str:
    return bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt(rounds=BCRYPT_ROUNDS),
    ).decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed or not plain:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def hash_token_value(raw_value: str) -> str:
    """Deterministic SHA-256 hex digest for backup codes / verification tokens."""
    return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()


def verify_hashed_token_value(raw_value: str, stored_hash: str) -> bool:
    if not raw_value or not stored_hash:
        return False
    return secrets.compare_digest(hash_token_value(raw_value), stored_hash)


def create_access_token(data: dict, expires_minutes: int | None = None) -> tuple[str, str]:
    jti = secrets.token_urlsafe(12)
    exp_mins = expires_minutes or int(
        os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", get_settings().ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {
        **data,
        "type": "access",
        "jti": jti,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=exp_mins),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM), jti


def create_refresh_token(data: dict, expires_days: int | None = None) -> str:
    days = expires_days or get_settings().REFRESH_TOKEN_EXPIRE_DAYS
    payload = {
        **data,
        "type": "refresh",
        "jti": secrets.token_urlsafe(16),
        "exp": datetime.now(timezone.utc) + timedelta(days=days),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str | None = None) -> dict | None:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGORITHM])
        if expected_type and payload.get("type") != expected_type:
            return None
        return payload
    except JWTError:
        return None


def generate_verification_token(length: int = 6) -> str:
    """6-digit numeric code for email verification."""
    return "".join(secrets.choice(string.digits) for _ in range(length))


def generate_reset_token() -> str:
    return secrets.token_urlsafe(32)
