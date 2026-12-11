"""Symmetric encryption helper using Fernet (AES-128-CBC + HMAC-SHA256)."""

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from ..core.config import get_settings


def _derive_dev_key() -> str:
    """Derive a stable dev Fernet key from SECRET_KEY so restarts don't break encrypted values."""
    secret = os.getenv("SECRET_KEY") or get_settings().SECRET_KEY
    digest = hashlib.sha256(f"impact-grid-fernet:{secret}".encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii")


def _resolve_key() -> str:
    env_key = os.getenv("ENCRYPTION_KEY") or get_settings().ENCRYPTION_KEY
    if env_key:
        return env_key
    if get_settings().is_production:
        raise RuntimeError("ENCRYPTION_KEY must be set in production")
    return _derive_dev_key()


def _get_fernet() -> Fernet:
    return Fernet(_resolve_key().encode("ascii"))


def encrypt_value(value: str) -> str:
    if not value:
        return value
    return _get_fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_value(encrypted: str) -> str:
    if not encrypted:
        return encrypted
    try:
        return _get_fernet().decrypt(encrypted.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError):
        return encrypted


def rotate_key(new_key: str) -> None:
    os.environ["ENCRYPTION_KEY"] = new_key
