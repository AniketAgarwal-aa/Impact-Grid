"""
Webhooks / Integrations Router (v6.0)
DB-persisted WebhookConfig & WebhookDelivery with SSRF protection,
HMAC-SHA256 outbound signatures, and inbound signature verification.
"""

import hashlib
import hmac
import ipaddress
import json
import os
import socket
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..core.config import get_settings
from ..database import SessionLocal, get_db
from ..dependencies import require_pm_or_admin
from ..models import IntegrationLog, User, WebhookConfig, WebhookDelivery
from ..utils.audit import log_audit
from ..utils.encryption import decrypt_value, encrypt_value

router = APIRouter(prefix="/api/integrations", tags=["Integrations"])


class WebhookCreate(BaseModel):
    name: str
    type: str  # slack | jira | github | zapier | generic
    url: str
    secret: str | None = None
    events: list[str] = []
    enabled: bool = True
    headers: dict[str, str] = {}


class WebhookTrigger(BaseModel):
    event: str
    payload: dict[str, Any] = {}


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_outbound_webhook_url(url: str) -> str:
    settings = get_settings()
    parsed = urlparse(url.strip())
    allowed_schemes = ("https", "http") if (not settings.is_production or settings.OUTBOUND_WEBHOOK_ALLOW_HTTP) else ("https",)
    if parsed.scheme not in allowed_schemes:
        raise HTTPException(status_code=400, detail=f"Webhook URL scheme must be one of: {', '.join(allowed_schemes)}")
    if not parsed.hostname:
        raise HTTPException(status_code=400, detail="Webhook URL must include a valid hostname")

    if not settings.OUTBOUND_WEBHOOK_ALLOW_PRIVATE_IPS:
        host = parsed.hostname
        try:
            ipaddress.ip_address(host)
            is_ip_literal = True
        except ValueError:
            is_ip_literal = False
        if is_ip_literal and _is_forbidden_ip(host):
            raise HTTPException(status_code=400, detail="Webhook URL targets a restricted/private IP address")
        try:
            addr_info = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
            for info in addr_info:
                ip_resolved = info[4][0]
                if _is_forbidden_ip(ip_resolved):
                    raise HTTPException(status_code=400, detail="Webhook URL resolves to a restricted/private IP address")
        except socket.gaierror:
            # Allow unresolved hostnames in offline unit tests unless strict DNS resolution fails at send time
            if settings.is_production:
                raise HTTPException(status_code=400, detail="Webhook hostname could not be resolved")

    return url.strip()


def _sign_payload(secret: str | None, timestamp: str, body_bytes: bytes) -> str | None:
    if not secret:
        return None
    msg = f"{timestamp}.".encode("utf-8") + body_bytes
    digest = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def _deliver_webhook(
    webhook_id: int | None,
    url: str,
    event: str,
    payload: dict,
    headers: dict[str, str] | None = None,
    secret: str | None = None,
) -> dict:
    try:
        validate_outbound_webhook_url(url)
    except HTTPException as exc:
        return {"success": False, "error": exc.detail, "url": url}

    body_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ts = str(int(time.time()))
    req_headers = {
        "Content-Type": "application/json",
        "User-Agent": "ImpactGrid-Webhook/6.0",
        "X-ImpactGrid-Event": event,
        "X-ImpactGrid-Timestamp": ts,
        **(headers or {}),
    }
    sig = _sign_payload(secret, ts, body_bytes)
    if sig:
        req_headers["X-ImpactGrid-Signature"] = sig

    status_code = None
    resp_body = ""
    success = False
    error_msg = None

    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            resp = await client.post(url, content=body_bytes, headers=req_headers)
            status_code = resp.status_code
            resp_body = resp.text[:1000]
            success = 200 <= resp.status_code < 300
    except Exception as exc:
        error_msg = str(exc)
        resp_body = error_msg[:1000]

    if webhook_id is not None:
        db = SessionLocal()
        try:
            db.add(
                WebhookDelivery(
                    webhook_id=webhook_id,
                    event=event,
                    payload=body_bytes.decode("utf-8")[:4000],
                    status_code=status_code,
                    response_body=resp_body,
                    success=success,
                )
            )
            db.commit()
        finally:
            db.close()

    res = {"success": success, "status_code": status_code, "url": url}
    if error_msg:
        res["error"] = error_msg
    return res


async def _fan_out_event(event: str, payload: dict, company_id: int | None) -> None:
    db = SessionLocal()
    try:
        q = db.query(WebhookConfig).filter(WebhookConfig.enabled == True)
        if company_id is not None:
            q = q.filter(WebhookConfig.company_id == company_id)
        hooks = q.all()
        targets = []
        for wh in hooks:
            events = json.loads(wh.events or "[]")
            if events and event not in events:
                continue
            targets.append(
                (
                    wh.id,
                    wh.url,
                    json.loads(wh.headers or "{}"),
                    decrypt_value(wh.secret) if wh.secret else None,
                )
            )
    finally:
        db.close()

    for wh_id, url, hdrs, sec in targets:
        await _deliver_webhook(
            wh_id, url, event, {"event": event, "data": payload}, headers=hdrs, secret=sec
        )


def _serialize_webhook(wh: WebhookConfig) -> dict:
    return {
        "id": wh.id,
        "company_id": wh.company_id,
        "name": wh.name,
        "type": wh.type,
        "url": wh.url,
        "has_secret": bool(wh.secret),
        "events": json.loads(wh.events or "[]"),
        "enabled": wh.enabled,
        "headers": json.loads(wh.headers or "{}"),
        "created_at": wh.created_at.isoformat() if wh.created_at else None,
    }


@router.get("/webhooks")
async def list_webhooks(
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    q = db.query(WebhookConfig)
    if current_user.role != "admin":
        q = q.filter(WebhookConfig.company_id == current_user.company_id)
    return [_serialize_webhook(w) for w in q.order_by(WebhookConfig.created_at.desc()).all()]


@router.post("/webhooks")
async def create_webhook(
    data: WebhookCreate,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    validated_url = validate_outbound_webhook_url(data.url)
    encrypted_secret = encrypt_value(data.secret) if data.secret else None
    wh = WebhookConfig(
        company_id=current_user.company_id,
        name=data.name.strip(),
        type=data.type.strip().lower(),
        url=validated_url,
        secret=encrypted_secret,
        events=json.dumps(data.events),
        enabled=data.enabled,
        headers=json.dumps(data.headers),
        created_by=current_user.id,
    )
    db.add(wh)
    db.commit()
    db.refresh(wh)
    log_audit(db, current_user.id, "CREATE", "webhook_config", wh.id, company_id=current_user.company_id)
    return {"id": wh.id, "message": "Webhook registered", "webhook": _serialize_webhook(wh)}


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(
    webhook_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    wh = db.query(WebhookConfig).filter(WebhookConfig.id == webhook_id).first()
    if not wh:
        raise HTTPException(404, "Webhook not found")
    if current_user.role != "admin" and wh.company_id != current_user.company_id:
        raise HTTPException(403, "Access denied")
    db.delete(wh)
    db.commit()
    log_audit(db, current_user.id, "DELETE", "webhook_config", webhook_id, company_id=current_user.company_id)
    return {"message": "Deleted"}


@router.post("/webhooks/{webhook_id}/test")
async def test_webhook(
    webhook_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    wh = db.query(WebhookConfig).filter(WebhookConfig.id == webhook_id).first()
    if not wh:
        raise HTTPException(404, "Webhook not found")
    if current_user.role != "admin" and wh.company_id != current_user.company_id:
        raise HTTPException(403, "Access denied")

    return await _deliver_webhook(
        wh.id,
        wh.url,
        "test",
        {"event": "test", "data": {"message": "Test from Impact Grid", "timestamp": datetime.utcnow().isoformat()}},
        headers=json.loads(wh.headers or "{}"),
        secret=decrypt_value(wh.secret) if wh.secret else None,
    )


@router.get("/webhooks/{webhook_id}/deliveries")
async def list_webhook_deliveries(
    webhook_id: int,
    current_user: User = Depends(require_pm_or_admin),
    db: Session = Depends(get_db),
):
    wh = db.query(WebhookConfig).filter(WebhookConfig.id == webhook_id).first()
    if not wh:
        raise HTTPException(404, "Webhook not found")
    if current_user.role != "admin" and wh.company_id != current_user.company_id:
        raise HTTPException(403, "Access denied")
    rows = (
        db.query(WebhookDelivery)
        .filter(WebhookDelivery.webhook_id == webhook_id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "event": r.event,
            "status_code": r.status_code,
            "success": r.success,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/trigger/{event}")
async def trigger_event(
    event: str,
    data: WebhookTrigger,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(require_pm_or_admin),
):
    background_tasks.add_task(_fan_out_event, event, data.payload, current_user.company_id)
    return {"queued": True, "event": event}


def _verify_hmac_sha256(secret: str, body: bytes, signature_header: str | None) -> bool:
    if not secret or not signature_header:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


@router.post("/jira/webhook")
async def jira_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    body = await request.body()
    secret = os.getenv("JIRA_WEBHOOK_SECRET", "")
    if secret and not _verify_hmac_sha256(secret, body, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid Jira webhook signature")
    if get_settings().is_production and not secret:
        raise HTTPException(status_code=503, detail="Jira webhook secret not configured")
    payload = json.loads(body or b"{}")
    event_type = payload.get("webhookEvent", "unknown")
    issue = payload.get("issue", {})
    db.add(
        IntegrationLog(
            company_id=None,
            integration_type="jira",
            action=event_type,
            status="received",
            details=json.dumps({"issue_key": issue.get("key")}),
        )
    )
    db.commit()
    return {"received": True, "event": event_type}


@router.post("/slack/webhook")
async def slack_webhook(
    request: Request,
    x_slack_signature: str | None = Header(default=None),
    x_slack_request_timestamp: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    body = await request.body()
    secret = os.getenv("SLACK_SIGNING_SECRET", "")
    if secret:
        if not x_slack_signature or not x_slack_request_timestamp:
            raise HTTPException(status_code=401, detail="Missing Slack signature headers")
        try:
            ts = int(x_slack_request_timestamp)
        except ValueError:
            raise HTTPException(status_code=401, detail="Invalid Slack timestamp")
        if abs(time.time() - ts) > 300:
            raise HTTPException(status_code=401, detail="Slack request timestamp expired")
        basestring = f"v0:{x_slack_request_timestamp}:".encode("utf-8") + body
        expected = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, x_slack_signature):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")
    elif get_settings().is_production:
        raise HTTPException(status_code=503, detail="Slack signing secret not configured")

    payload = json.loads(body or b"{}")
    if "challenge" in payload:
        return {"challenge": payload["challenge"]}
    ev_type = (payload.get("event") or {}).get("type", "unknown")
    db.add(
        IntegrationLog(
            company_id=None,
            integration_type="slack",
            action=ev_type,
            status="received",
            details="{}",
        )
    )
    db.commit()
    return {"ok": True}


@router.post("/github/webhook")
async def github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    body = await request.body()
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    if secret and not _verify_hmac_sha256(secret, body, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid GitHub webhook signature")
    if get_settings().is_production and not secret:
        raise HTTPException(status_code=503, detail="GitHub webhook secret not configured")
    payload = json.loads(body or b"{}")
    action = payload.get("action") or "event"
    pr = payload.get("pull_request") or {}
    db.add(
        IntegrationLog(
            company_id=None,
            integration_type="github",
            action=action,
            status="received",
            details=json.dumps({"pr_title": pr.get("title")}),
        )
    )
    db.commit()
    return {"received": True, "action": action}
