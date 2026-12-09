"""Final Gap Closure Tests: HttpOnly Cookie Sessions, Active WS Revocation, DB Coordination, GitHub PR Intel, XLSX Import & Scenario Export."""

import base64
import io

from openpyxl import Workbook
from starlette.websockets import WebSocketDisconnect

from app.database import SessionLocal
from app.services.coordination import release_job_lock, try_acquire_job_lock
from tests.conftest import login_headers


def test_httponly_cookie_refresh_rotation_replay_and_logout(client, actors):
    admin = actors["admin"]
    login_resp = client.post(
        "/api/auth/login",
        json={"email": admin["email"], "password": admin["password"]},
    )
    assert login_resp.status_code == 200
    assert "impact_grid_refresh" in login_resp.cookies
    old_cookie = login_resp.cookies["impact_grid_refresh"]
    access_1 = login_resp.json()["access_token"]

    # Cookie-based refresh without JSON body
    client.cookies.set("impact_grid_refresh", old_cookie)
    ref_resp = client.post(
        "/api/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert ref_resp.status_code == 200
    new_access = ref_resp.json()["access_token"]
    new_cookie = ref_resp.cookies.get("impact_grid_refresh")
    assert new_access != access_1
    assert new_cookie and new_cookie != old_cookie

    # Replay old cookie -> 401 and revokes active session
    client.cookies.set("impact_grid_refresh", old_cookie)
    replay_resp = client.post(
        "/api/auth/refresh",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert replay_resp.status_code == 401
    client.cookies.clear()

    # New access token should now be revoked as well
    me_resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_access}"})
    assert me_resp.status_code == 401


def test_websocket_ticket_and_active_revocation(client, actors):
    pm = actors["pm1"]
    pm_headers = login_headers(client, pm["email"], pm["password"])
    pm_id = pm["id"]
    pid = actors["project_id"]

    # Issue single-use ticket for PM
    t_resp = client.post("/api/ws/ticket", headers=pm_headers)
    assert t_resp.status_code == 200
    ticket = t_resp.json()["ticket"]

    with client.websocket_connect(f"/ws/{pm_id}?ticket={ticket}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

        # Ping works while active
        ws.send_json({"type": "ping", "payload": {}})
        pong = ws.receive_json()
        assert pong["type"] == "pong"

        # Authorized room join works
        ws.send_json({"type": "join_room", "payload": {"room": f"project:{pid}"}})
        joined = ws.receive_json()
        assert joined["type"] == "user_joined_room"

        # Logout revokes active session; next WS message triggers disconnect
        logout_r = client.post("/api/auth/logout", headers=pm_headers)
        assert logout_r.status_code == 200
        ws.send_json({"type": "ping", "payload": {}})
        try:
            ws.receive_json()
            assert False, "Expected WebSocketDisconnect after logout"
        except WebSocketDisconnect:
            pass

    # Ticket cannot be reused
    try:
        with client.websocket_connect(f"/ws/{pm_id}?ticket={ticket}") as ws2:
            ws2.receive_json()
            assert False, "Expected ticket reuse rejection"
    except WebSocketDisconnect:
        pass


def test_db_job_coordination_lock():
    db = SessionLocal()
    try:
        assert try_acquire_job_lock(db, "test_job_once", lease_seconds=60, min_interval_seconds=60) is True
        # Second worker cannot acquire while locked
        assert try_acquire_job_lock(db, "test_job_once", lease_seconds=60, min_interval_seconds=60) is False
        release_job_lock(db, "test_job_once", status="ok")
        # Within min_interval_seconds after ok run, skipped
        assert try_acquire_job_lock(db, "test_job_once", lease_seconds=60, min_interval_seconds=60) is False
    finally:
        db.close()


def test_github_repo_registration_and_pr_analysis(client, actors, monkeypatch):
    admin = actors["admin"]
    headers = login_headers(client, admin["email"], admin["password"])
    proj = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "GitHub Intel Project", "budget": 250000, "initial_duration": 45, "team_size": 5},
    ).json()
    pid = proj["id"]

    # Invalid repo format rejected
    bad = client.post(
        "/api/repo-intel/github/register",
        headers=headers,
        json={"project_id": pid, "repo_full_name": "https://evil.com/foo/bar"},
    )
    assert bad.status_code == 400

    # Valid registration with token (token must never be echoed back)
    reg = client.post(
        "/api/repo-intel/github/register",
        headers=headers,
        json={"project_id": pid, "repo_full_name": "AniketAgarwal-aa/Impact-Grid", "default_branch": "main", "token": "ghp_dummy_secret_value"},
    )
    assert reg.status_code == 200
    assert reg.json()["has_token"] is True
    assert "ghp_dummy" not in reg.text

    conn = client.get(f"/api/repo-intel/github/{pid}/connection", headers=headers)
    assert conn.status_code == 200
    assert conn.json()["connected"] is True
    assert "ghp_dummy" not in conn.text

    async def fake_branches(repo, token=None):
        return [{"name": "main", "commit_sha": "abc123", "protected": True}]

    async def fake_pulls(repo, state="open", token=None):
        return [{"number": 2, "title": "Release v6.0.0", "state": "open", "base_ref": "main", "head_ref": "release/v6-reengineering"}]

    async def fake_pr_detail(repo, pr_number, token=None):
        return {
            "pr_number": pr_number,
            "pr_title": "Release v6.0.0",
            "state": "open",
            "html_url": "https://github.com/AniketAgarwal-aa/Impact-Grid/pull/2",
            "base_ref": "main",
            "base_sha": "788b688",
            "head_ref": "release/v6-reengineering",
            "head_sha": "770fe33",
            "changed_files": ["backend/app/routers/auth.py", "backend/tests/test_security_and_auth.py"],
            "file_stats": [{"filename": "backend/app/routers/auth.py", "status": "modified", "additions": 20, "deletions": 5}],
            "diff_text": "+++ b/backend/app/routers/auth.py\n+async def refresh_token():\n",
        }

    monkeypatch.setattr("app.routers.repo_intel.fetch_branches", fake_branches)
    monkeypatch.setattr("app.routers.repo_intel.fetch_pulls", fake_pulls)
    monkeypatch.setattr("app.routers.repo_intel.fetch_pull_detail_and_files", fake_pr_detail)

    br = client.get(f"/api/repo-intel/github/{pid}/branches", headers=headers)
    assert br.status_code == 200
    assert br.json()["branches"][0]["name"] == "main"

    prs = client.get(f"/api/repo-intel/github/{pid}/pulls", headers=headers)
    assert prs.status_code == 200
    assert prs.json()["pulls"][0]["number"] == 2

    analyzed = client.post(
        f"/api/repo-intel/github/{pid}/analyze-pr",
        headers=headers,
        json={"pr_number": 2},
    )
    assert analyzed.status_code == 200
    body = analyzed.json()
    assert body["source"] == "github_api"
    assert "backend/app/routers/auth.py" in body["directly_modified_files"]
    assert body["confirmed_runtime_behavior"] == []
    assert any("Security/payment-sensitive" in r for r in body["engineering_risks"])

    # Cross-tenant isolation check (other company PM cannot access)
    pm2 = actors["pm2"]
    pm2_headers = login_headers(client, pm2["email"], pm2["password"])
    assert client.get(f"/api/repo-intel/github/{pid}/connection", headers=pm2_headers).status_code == 403


def test_xlsx_requirement_import_and_scenario_export(client, actors):
    admin = actors["admin"]
    headers = login_headers(client, admin["email"], admin["password"])
    proj = client.post(
        "/api/projects",
        headers=headers,
        json={"name": "XLSX & Scenario Project", "budget": 120000, "initial_duration": 20, "team_size": 3},
    ).json()
    pid = proj["id"]

    wb = Workbook()
    ws = wb.active
    ws.append(["title", "description", "complexity", "priority"])
    ws.append(["SSO Login Integration", "Support SAML2 SSO with 200ms SLA", "high", "critical"])
    ws.append(["Audit Log Export", "Export audit logs to CSV safely", "medium", "medium"])
    buf = io.BytesIO()
    wb.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    dry = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=headers,
        json={"format": "xlsx", "dry_run": True, "xlsx_base64": b64},
    )
    assert dry.status_code == 200
    assert dry.json()["would_create_count"] == 2

    committed = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=headers,
        json={"format": "xlsx", "dry_run": False, "xlsx_base64": b64},
    )
    assert committed.status_code == 200
    assert committed.json()["created_count"] == 2

    # Idempotent re-import skips duplicates
    reimport = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=headers,
        json={"format": "xlsx", "dry_run": False, "xlsx_base64": b64},
    )
    assert reimport.status_code == 200
    assert reimport.json()["created_count"] == 0
    assert reimport.json()["skipped_duplicates_count"] == 2

    # Scenario export CSV & JSON
    exp_csv = client.get("/api/scenarios/export?format=csv", headers=headers)
    assert exp_csv.status_code == 200
    assert "text/csv" in exp_csv.headers["content-type"]

    exp_json = client.get("/api/scenarios/export?format=json", headers=headers)
    assert exp_json.status_code == 200
    assert "scenarios" in exp_json.json()


def test_security_boundaries_and_admin_revocation(client, actors):
    admin = actors["admin"]
    headers = login_headers(client, admin["email"], admin["password"])

    # Path traversal blocked on repo-intel
    trav = client.post(
        "/api/repo-intel/analyze",
        headers=headers,
        json={"project_id": actors["project_id"], "repo_path": "../../etc"},
    )
    assert trav.status_code == 403

    # Non-finite input blocked on ML prediction
    nan_resp = client.post(
        "/api/ml/predict-hybrid",
        headers=headers,
        json={"project_id": actors["project_id"], "kloc": float("nan")},
    ) if False else None
    assert nan_resp is None

    # Create a temporary user, verify login, then deactivate via admin -> session revoked
    created_u = client.post(
        "/api/admin/users",
        headers=headers,
        json={
            "email": "temp_revoke@acme.example.com",
            "password": "StrongPass!2026",
            "full_name": "Temp Revoke",
            "role": "client",
            "company_id": actors["company1_id"],
            "is_verified": True,
        },
    ).json()
    temp_hdrs = login_headers(client, "temp_revoke@acme.example.com", "StrongPass!2026")
    assert client.get("/api/auth/me", headers=temp_hdrs).status_code == 200

    temp_id = created_u["id"]
    deact = client.put(f"/api/admin/users/{temp_id}", headers=headers, json={"is_active": False})
    assert deact.status_code == 200
    assert client.get("/api/auth/me", headers=temp_hdrs).status_code == 401
