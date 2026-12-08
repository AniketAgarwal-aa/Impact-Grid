"""
Authenticated & Tenant-Scoped WebSocket Router (/ws/{user_id})
"""

import json
import secrets
import time

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect

from ..auth import decode_token
from ..core.config import get_settings
from ..database import SessionLocal
from ..dependencies import get_current_user
from ..models import User
from ..services.authz import (
    assert_analysis_access,
    assert_change_request_access,
    assert_project_access,
)
from ..websocket_manager import manager

router = APIRouter(tags=["WebSocket"])

_WS_TICKETS: dict[str, dict] = {}
_MAX_TICKETS = 2000
_MAX_WS_MESSAGE_BYTES = 65536


@router.post("/api/ws/ticket")
async def issue_ws_ticket(current_user: User = Depends(get_current_user)):
    """Issue a short-lived (60s), single-use WebSocket connection ticket."""
    now = time.time()
    # Prune expired tickets
    expired = [k for k, v in _WS_TICKETS.items() if v["exp"] < now]
    for k in expired:
        _WS_TICKETS.pop(k, None)
    if len(_WS_TICKETS) >= _MAX_TICKETS:
        oldest = next(iter(_WS_TICKETS))
        _WS_TICKETS.pop(oldest, None)

    try:
        prefs = json.loads(current_user.preferences or "{}")
        active_jti = prefs.get("active_jti")
    except (ValueError, TypeError):
        active_jti = None

    ticket = secrets.token_urlsafe(32)
    _WS_TICKETS[ticket] = {
        "user_id": current_user.id,
        "jti": active_jti,
        "exp": now + 60.0,
    }
    return {"ticket": ticket, "expires_in_seconds": 60}


def _authorize_room(db, user: User, room: str) -> bool:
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
    if ticket:
        entry = _WS_TICKETS.pop(ticket, None)
        if not entry or entry["exp"] < time.time() or str(entry["user_id"]) != str(user_id):
            await websocket.close(code=1008, reason="Invalid or expired WebSocket ticket")
            return
        ticket_jti = entry.get("jti")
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

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            await websocket.close(code=1008, reason="Unauthorized")
            return
        try:
            prefs = json.loads(user.preferences or "{}")
            active_jti = prefs.get("active_jti")
        except (ValueError, TypeError):
            active_jti = None
        if active_jti and ticket_jti != active_jti:
            await websocket.close(code=1008, reason="Session expired")
            return
        if not authenticated_via_ticket and settings.is_production and not websocket.headers.get("authorization"):
            await websocket.close(code=1008, reason="Use WebSocket ticket in production")
            return
    finally:
        db.close()

    await manager.connect(websocket, user_id)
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
            raw = await websocket.receive_text()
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
                    allowed = u is not None and _authorize_room(db_check, u, room)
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

            elif msg_type == "typing_start":
                room = str(payload_data.get("room", ""))
                if room and room in manager.user_rooms.get(user_id, set()):
                    await manager.broadcast_to_room(
                        room,
                        manager.make_event(
                            "typing_start",
                            {
                                "user_id": user_id,
                                "user_name": payload_data.get("user_name", f"User {user_id}"),
                            },
                        ),
                        exclude_user=user_id,
                    )

            elif msg_type == "typing_stop":
                room = str(payload_data.get("room", ""))
                if room and room in manager.user_rooms.get(user_id, set()):
                    await manager.broadcast_to_room(
                        room,
                        manager.make_event("typing_stop", {"user_id": user_id}),
                        exclude_user=user_id,
                    )

    except WebSocketDisconnect:
        manager.disconnect(user_id)
