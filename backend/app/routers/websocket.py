"""
Authenticated & Tenant-Scoped WebSocket Router (/ws/{user_id})
Supports DB-backed single-use tickets, active session revocation, room authorization, and bounded payloads.
"""

import asyncio
import hashlib
import json
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from ..auth import decode_token
from ..core.config import get_settings
from ..database import SessionLocal, get_db
from ..dependencies import get_current_user
from ..models import User, WebSocketTicket
from ..services.authz import (
    assert_analysis_access,
    assert_change_request_access,
    assert_project_access,
)
from ..websocket_manager import manager

router = APIRouter(tags=["WebSocket"])

_MAX_TICKETS = 2000
_MAX_WS_MESSAGE_BYTES = 65536


def _hash_ticket(raw_ticket: str) -> str:
    return hashlib.sha256(raw_ticket.encode("utf-8")).hexdigest()


@router.post("/api/ws/ticket")
async def issue_ws_ticket(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Issue a short-lived (60s), single-use, DB-backed WebSocket connection ticket."""
    now = datetime.utcnow()
    db.query(WebSocketTicket).filter(
        (WebSocketTicket.expires_at < now) | (WebSocketTicket.used_at.isnot(None))
    ).delete(synchronize_session=False)

    total = db.query(WebSocketTicket).count()
    if total >= _MAX_TICKETS:
        oldest = db.query(WebSocketTicket).order_by(WebSocketTicket.created_at.asc()).first()
        if oldest:
            db.delete(oldest)

    try:
        prefs = json.loads(current_user.preferences or "{}")
        active_jti = prefs.get("active_jti")
    except (ValueError, TypeError):
        active_jti = None

    raw_ticket = secrets.token_urlsafe(32)
    db_ticket = WebSocketTicket(
        ticket_hash=_hash_ticket(raw_ticket),
        user_id=current_user.id,
        jti=active_jti,
        expires_at=now + timedelta(seconds=60),
    )
    db.add(db_ticket)
    db.commit()
    return {"ticket": raw_ticket, "expires_in_seconds": 60}


def _authorize_room(db: Session, user: User, room: str) -> bool:
    if ":" not in room:
        return False
    prefix, raw_id = room.split(":", 1)
    try:
        entity_id = int(raw_id)
    except ValueError:
        return False
    try:
        if prefix == "project":
            assert_project_access(db, user, entity_id)
            return True
        if prefix == "analysis":
            assert_analysis_access(db, user, entity_id)
            return True
        if prefix == "change_request":
            assert_change_request_access(db, user, entity_id)
            return True
        if prefix == "user":
            return entity_id == user.id
    except Exception:
        return False
    return False


def _validate_live_session(user_id: int, expected_jti: str | None) -> tuple[bool, str, str]:
    """Verify user is still active and session JTI has not been revoked/rotated."""
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            return False, "Account inactive or not found", ""
        try:
            prefs = json.loads(user.preferences or "{}")
            active_jti = prefs.get("active_jti")
        except (ValueError, TypeError):
            active_jti = None
        if not active_jti or (expected_jti and expected_jti != active_jti):
            return False, "Session expired or revoked", ""
        return True, "", user.full_name or f"User {user_id}"
    finally:
        db.close()


@router.websocket("/ws/{user_id}")
async def websocket_endpoint(
    websocket: WebSocket,
    user_id: int,
    ticket: str | None = Query(default=None),
    token: str | None = Query(default=None),
):
    settings = get_settings()
    origin = (websocket.headers.get("origin") or "").rstrip("/")
    if settings.is_production and origin and origin not in settings.cors_origins_list:
        await websocket.close(code=1008, reason="Origin not allowed")
        return

    ticket_jti: str | None = None
    authenticated_via_ticket = False
    db = SessionLocal()
    try:
        if ticket:
            now = datetime.utcnow()
            t_hash = _hash_ticket(ticket)
            entry = (
                db.query(WebSocketTicket)
                .filter(
                    WebSocketTicket.ticket_hash == t_hash,
                    WebSocketTicket.user_id == user_id,
                    WebSocketTicket.used_at.is_(None),
                    WebSocketTicket.expires_at >= now,
                )
                .first()
            )
            if not entry:
                await websocket.close(code=1008, reason="Invalid or expired WebSocket ticket")
                return
            entry.used_at = now
            db.commit()
            ticket_jti = entry.jti
            authenticated_via_ticket = True
        else:
            raw_token = token
            if not raw_token:
                auth_header = websocket.headers.get("authorization", "")
                if auth_header.lower().startswith("bearer "):
                    raw_token = auth_header[7:].strip()

            payload = decode_token(raw_token or "", expected_type="access")
            if not payload or str(payload.get("sub")) != str(user_id):
                await websocket.close(code=1008, reason="Unauthorized")
                return
            ticket_jti = payload.get("jti")

        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            await websocket.close(code=1008, reason="Unauthorized")
            return
        try:
            prefs = json.loads(user.preferences or "{}")
            active_jti = prefs.get("active_jti")
        except (ValueError, TypeError):
            active_jti = None
        if not active_jti or (ticket_jti != active_jti):
            await websocket.close(code=1008, reason="Session expired")
            return
        if not authenticated_via_ticket and settings.is_production and not websocket.headers.get("authorization"):
            await websocket.close(code=1008, reason="Use WebSocket ticket in production")
            return
    finally:
        db.close()

    await manager.connect(websocket, user_id)
    if not manager.is_connected(user_id):
        return
    try:
        await manager.send_to_user(
            user_id,
            manager.make_event(
                "connected",
                {
                    "user_id": user_id,
                    "online_count": manager.connected_count(),
                    "message": "Connected to Impact Grid real-time server",
                },
            ),
        )

        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=30.0)
            except asyncio.TimeoutError:
                ok, reason, _ = _validate_live_session(user_id, ticket_jti)
                if not ok:
                    await manager.disconnect_user(user_id, code=1008, reason=reason)
                    return
                continue

            ok, reason, safe_name = _validate_live_session(user_id, ticket_jti)
            if not ok:
                await manager.disconnect_user(user_id, code=1008, reason=reason)
                return

            if len(raw.encode("utf-8", errors="ignore")) > _MAX_WS_MESSAGE_BYTES:
                await manager.send_to_user(
                    user_id, manager.make_event("error", {"detail": "Message too large"})
                )
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type", "")
            payload_data = msg.get("payload", {}) or {}

            if msg_type == "ping":
                await manager.send_to_user(
                    user_id, manager.make_event("pong", {"user_id": user_id})
                )

            elif msg_type == "join_room":
                room = str(payload_data.get("room", ""))
                db_check = SessionLocal()
                try:
                    u = db_check.query(User).filter(User.id == user_id).first()
                    allowed = u is not None and u.is_active and _authorize_room(db_check, u, room)
                finally:
                    db_check.close()
                if not allowed:
                    await manager.send_to_user(
                        user_id,
                        manager.make_event("error", {"detail": "Room access denied", "room": room}),
                    )
                    continue
                manager.join_room(user_id, room)
                await manager.broadcast_to_room(
                    room,
                    manager.make_event(
                        "user_joined_room",
                        {
                            "user_id": user_id,
                            "room": room,
                            "viewers": manager.get_room_users(room),
                        },
                    ),
                )

            elif msg_type == "leave_room":
                room = str(payload_data.get("room", ""))
                if room:
                    manager.leave_room(user_id, room)
                    await manager.broadcast_to_room(
                        room,
                        manager.make_event(
                            "user_left_room",
                            {
                                "user_id": user_id,
                                "room": room,
                                "viewers": manager.get_room_users(room),
                            },
                        ),
                    )

            elif msg_type in ("typing_start", "typing_stop"):
                room = str(payload_data.get("room", ""))
                if room and room in manager.user_rooms.get(user_id, set()):
                    db_check = SessionLocal()
                    try:
                        u = db_check.query(User).filter(User.id == user_id).first()
                        still_allowed = u is not None and u.is_active and _authorize_room(db_check, u, room)
                    finally:
                        db_check.close()
                    if not still_allowed:
                        manager.leave_room(user_id, room)
                        await manager.send_to_user(
                            user_id,
                            manager.make_event("error", {"detail": "Room access revoked", "room": room}),
                        )
                        continue
                    event_payload = (
                        {"user_id": user_id, "user_name": safe_name}
                        if msg_type == "typing_start"
                        else {"user_id": user_id}
                    )
                    await manager.broadcast_to_room(
                        room,
                        manager.make_event(msg_type, event_payload),
                        exclude_user=user_id,
                    )

    except WebSocketDisconnect:
        manager.disconnect(user_id)
