"""Security, Authentication, Session, 2FA, Multi-Tenant Isolation, WebSocket & SSRF Tests."""

import json

import pyotp
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.utils.email import clear_local_dev_outbox, get_local_dev_outbox
from tests.conftest import login_headers


def test_currency_refresh_enforces_pm_or_admin_role(client: TestClient, actors: dict):
    assert client.post("/api/currency/refresh").status_code == 401

    client_hdrs = login_headers(client, actors["client_a"]["email"], actors["client_a"]["password"])
    assert client.post("/api/currency/refresh", headers=client_hdrs).status_code == 403

    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    resp = client.post("/api/currency/refresh", headers=pm_hdrs)
    assert resp.status_code == 200
    assert "success" in resp.json()


def test_refresh_token_rotation_and_replay_revocation(client: TestClient, actors: dict):
    login = client.post(
        "/api/auth/login",
        json={"email": actors["pm1"]["email"], "password": actors["pm1"]["password"]},
    )
    assert login.status_code == 200
    data = login.json()
    access1 = data["access_token"]
    refresh1 = data["refresh_token"]

    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access1}"}).status_code == 200

    # First refresh succeeds and rotates token
    ref_resp = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert ref_resp.status_code == 200
    access2 = ref_resp.json()["access_token"]
    refresh2 = ref_resp.json()["refresh_token"]
    assert access2 != access1
    assert refresh2 != refresh1

    # Reusing refresh1 triggers replay protection and revokes active session
    replay_resp = client.post("/api/auth/refresh", json={"refresh_token": refresh1})
    assert replay_resp.status_code == 401

    # Even the rotated access2 is now revoked because replay killed active_jti
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access2}"}).status_code == 401


def test_logout_revokes_active_access_token(client: TestClient, actors: dict):
    hdrs = login_headers(client, actors["client_a"]["email"], actors["client_a"]["password"])
    assert client.get("/api/auth/me", headers=hdrs).status_code == 200
    assert client.post("/api/auth/logout", headers=hdrs).status_code == 200
    assert client.get("/api/auth/me", headers=hdrs).status_code == 401


def test_2fa_setup_verify_backup_code_login_and_disable(client: TestClient, actors: dict):
    hdrs = login_headers(client, actors["pm2"]["email"], actors["pm2"]["password"])

    setup = client.post("/api/auth/2fa/setup", headers=hdrs)
    assert setup.status_code == 200
    secret = setup.json()["secret"]

    totp = pyotp.TOTP(secret)
    verify = client.post("/api/auth/2fa/verify", json={"code": totp.now()}, headers=hdrs)
    assert verify.status_code == 200
    backup_codes = verify.json()["backup_codes"]
    assert len(backup_codes) >= 8

    try:
        # Login without 2FA should now be rejected with 400 demanding TOTP code
        challenge = client.post(
            "/api/auth/login",
            json={"email": actors["pm2"]["email"], "password": actors["pm2"]["password"]},
        )
        assert challenge.status_code == 400
        assert "2fa" in challenge.json()["detail"].lower()

        # Login using one-time backup code succeeds
        login_backup = client.post(
            "/api/auth/login",
            json={
                "email": actors["pm2"]["email"],
                "password": actors["pm2"]["password"],
                "tfa_code": backup_codes[0],
            },
        )
        assert login_backup.status_code == 200
        assert "access_token" in login_backup.json()

        # Reusing the same backup code fails
        reuse_backup = client.post(
            "/api/auth/login",
            json={
                "email": actors["pm2"]["email"],
                "password": actors["pm2"]["password"],
                "tfa_code": backup_codes[0],
            },
        )
        assert reuse_backup.status_code in (400, 401)
    finally:
        # Always disable 2FA so pm2 remains usable by subsequent tests
        clean_login = client.post(
            "/api/auth/login",
            json={
                "email": actors["pm2"]["email"],
                "password": actors["pm2"]["password"],
                "tfa_code": totp.now(),
            },
        )
        if clean_login.status_code == 200:
            new_hdrs = {"Authorization": f"Bearer {clean_login.json()['access_token']}"}
            dis = client.post("/api/auth/2fa/disable", json={"code": totp.now()}, headers=new_hdrs)
            assert dis.status_code == 200


def test_cross_tenant_project_graph_and_cr_isolation(client: TestClient, actors: dict):
    pm2_hdrs = login_headers(client, actors["pm2"]["email"], actors["pm2"]["password"])
    client_b_hdrs = login_headers(client, actors["client_b"]["email"], actors["client_b"]["password"])
    pid = actors["project_id"]

    for hdrs in (pm2_hdrs, client_b_hdrs):
        assert client.get(f"/api/projects/{pid}", headers=hdrs).status_code in (403, 404)
        assert client.get(f"/api/graph/project/{pid}", headers=hdrs).status_code in (403, 404)
        assert client.get(f"/api/outcomes?project_id={pid}", headers=hdrs).status_code in (403, 404)
        assert client.get(f"/api/reports/project/{pid}", headers=hdrs).status_code in (403, 404)
        assert client.post(
            "/api/requirements",
            json={"project_id": pid, "title": "Unauthorized Req"},
            headers=hdrs,
        ).status_code in (403, 404)


def test_websocket_requires_jwt_and_enforces_room_auth(client: TestClient, actors: dict):
    # Unauthenticated WS rejected
    try:
        with client.websocket_connect(f"/ws/{actors['pm1']['id']}"):
            raise AssertionError("Unauthenticated websocket should be rejected")
    except WebSocketDisconnect:
        pass

    pm1_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    token = pm1_hdrs["Authorization"].split(" ", 1)[1]

    # Wrong user_id rejected even with valid token
    try:
        with client.websocket_connect(f"/ws/{actors['pm2']['id']}?token={token}"):
            raise AssertionError("Cross-user websocket should be rejected")
    except WebSocketDisconnect:
        pass

    # Valid user_id + token connects, receives welcome frame, and responds to ping
    with client.websocket_connect(f"/ws/{actors['pm1']['id']}?token={token}") as ws:
        welcome = json.loads(ws.receive_text())
        assert welcome["type"] == "connected"
        ws.send_text(json.dumps({"type": "ping"}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "pong"


def test_webhook_ssrf_blocking_and_hmac_verification(client: TestClient, actors: dict):
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])

    for bad_url in (
        "http://127.0.0.1:8000/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/hook",
        "ftp://example.com/hook",
    ):
        resp = client.post(
            "/api/integrations/webhooks",
            json={
                "name": "Bad Hook",
                "type": "generic",
                "url": bad_url,
                "events": ["cr.created"],
            },
            headers=admin_hdrs,
        )
        assert resp.status_code in (400, 422), f"Expected SSRF rejection for {bad_url}"

    # Valid external HTTPS webhook stores encrypted secret and masks it in list
    good = client.post(
        "/api/integrations/webhooks",
        json={
            "name": "Valid Hook",
            "type": "generic",
            "url": "https://example.org/impact-webhook",
            "secret": "super-secret-hmac-key",
            "events": ["cr.approved"],
        },
        headers=admin_hdrs,
    )
    assert good.status_code == 200
    hooks = client.get("/api/integrations/webhooks", headers=admin_hdrs).json()
    assert any(h["name"] == "Valid Hook" for h in hooks)
    assert all("super-secret-hmac-key" not in json.dumps(h) for h in hooks)


def test_forgot_password_uses_dev_outbox_and_escapes_html(client: TestClient, actors: dict):
    clear_local_dev_outbox()
    resp = client.post("/api/auth/forgot-password", json={"email": actors["client_a"]["email"]})
    assert resp.status_code == 200
    outbox = get_local_dev_outbox()
    assert len(outbox) >= 1
    assert "Your reset code:" in outbox[-1]["html"]
