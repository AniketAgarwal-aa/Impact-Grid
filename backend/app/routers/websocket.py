"""
Authenticated & Tenant-Scoped WebSocket Router (/ws/{user_id})
"""

import json

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from ..auth import decode_token
from ..database import SessionLocal
from ..models import User
from ..services.authz import (
    assert_analysis_access,
    assert_change_request_access,
    assert_project_access,
)
from ..websocket_manager import manager

router = APIRouter(tags=["WebSocket"])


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
    token: str | None = Query(default=None),
):
    raw_token = token
    if not raw_token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            raw_token = auth_header[7:].strip()

    payload = decode_token(raw_token or "", expected_type="access")
    if not payload or str(payload.get("sub")) != str(user_id):
        await websocket.close(code=1008, reason="Unauthorized")
        return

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
        if active_jti and payload.get("jti") != active_jti:
            await websocket.close(code=1008, reason="Session expired")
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
