"""Integration tests covering projects, scenarios, sprints, PM tools, analytics, admin, templates & comments."""

from fastapi.testclient import TestClient

from tests.conftest import login_headers


def test_projects_requirements_dependencies_and_repo_intel(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    # List and update project
    assert client.get("/api/projects", headers=pm_hdrs).status_code == 200
    upd = client.put(f"/api/projects/{pid}", json={"priority": "high"}, headers=pm_hdrs)
    assert upd.status_code == 200

    # Requirement dependency CRUD
    r1 = actors["req1_id"]
    r2 = actors["req2_id"]
    dep = client.post(
        f"/api/requirements/{r1}/dependencies",
        json={"depends_on_id": r2, "dependency_type": "depends_on"},
        headers=pm_hdrs,
    )
    assert dep.status_code in (200, 201)
    deps = client.get(f"/api/requirements/{r1}/dependencies", headers=pm_hdrs)
    assert deps.status_code == 200
    assert len(deps.json()) >= 1

    # Project dependency graph endpoint
    graph = client.get(f"/api/graph/project/{pid}?modules=authentication,database", headers=pm_hdrs)
    assert graph.status_code == 200
    assert "nodes" in graph.json() and "edges" in graph.json()

    # Repository intelligence scan + snapshot retrieval
    repo_scan = client.post(
        "/api/repo-intel/analyze",
        json={"project_id": pid, "affected_modules": ["authentication"]},
        headers=pm_hdrs,
    )
    assert repo_scan.status_code == 200
    assert repo_scan.json()["files_scanned"] >= 10
    snap = client.get(f"/api/repo-intel/project/{pid}", headers=pm_hdrs)
    assert snap.status_code == 200
    assert snap.json()["snapshot"] is not None

    # Project analytics
    assert client.get(f"/api/projects/{pid}/analytics", headers=pm_hdrs).status_code == 200


def test_scenarios_simulation_pareto_and_compare(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    # Create two analyses and save as scenarios
    a1 = client.post(
        "/api/analyze?engine_version=6.0",
        json={
            "project_id": pid,
            "project_name": "Acme Core Platform",
            "team_size": 6,
            "total_budget": 600000,
            "timeline_days": 45,
            "stage": "mid",
            "currency": "INR",
            "requirement_id": actors["req1_id"],
            "change_type": "modification",
            "change_priority": "medium",
            "affected_modules": ["api_gateway"],
            "change_description": "Rate limit middleware update",
        },
        headers=pm_hdrs,
    ).json()

    a2 = client.post(
        "/api/analyze?engine_version=6.0",
        json={
            "project_id": pid,
            "project_name": "Acme Core Platform",
            "team_size": 6,
            "total_budget": 600000,
            "timeline_days": 45,
            "stage": "mid",
            "currency": "INR",
            "requirement_id": actors["req2_id"],
            "change_type": "addition",
            "change_priority": "critical",
            "affected_modules": ["authentication", "database", "payment", "reporting"],
            "change_description": "Multi-currency ledger settlement",
        },
        headers=pm_hdrs,
    ).json()

    s1 = client.post("/api/scenarios", json={"name": "Low Scope", "analysis_id": a1["id"]}, headers=pm_hdrs)
    s2 = client.post("/api/scenarios", json={"name": "Full Scope", "analysis_id": a2["id"]}, headers=pm_hdrs)
    assert s1.status_code == 200 and s2.status_code == 200
    sid1, sid2 = s1.json()["id"], s2.json()["id"]

    assert client.get("/api/scenarios", headers=pm_hdrs).status_code == 200
    assert client.post("/api/scenarios/compare", json={"scenario_ids": [sid1, sid2]}, headers=pm_hdrs).status_code == 200
    assert client.post("/api/scenarios/pareto", json={"scenario_ids": [sid1, sid2]}, headers=pm_hdrs).status_code == 200

    sim = client.post(
        "/api/scenarios/simulate",
        json={"analysis_id": a1["id"], "n_iterations": 200, "seed": 42},
        headers=pm_hdrs,
    )
    assert sim.status_code == 200
    assert sim.json()["is_assumption_based_simulation"] is True


def test_sprints_gantt_roadmap_sla_analytics_comments_and_templates(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]
    cid = actors["company1_id"]

    # Sprints & tasks & burndown
    sp = client.post(
        "/api/sprints",
        json={
            "project_id": pid,
            "name": "Sprint 1",
            "goal": "Auth hardening",
            "start_date": "2026-01-01",
            "end_date": "2026-01-14",
        },
        headers=pm_hdrs,
    )
    assert sp.status_code == 200
    sprint_id = sp.json()["id"]
    assert client.get(f"/api/sprints/{pid}", headers=pm_hdrs).status_code == 200

    task = client.post(
        f"/api/sprints/{sprint_id}/tasks",
        json={"title": "Add replay test", "estimated_hours": 8, "story_points": 3},
        headers=pm_hdrs,
    )
    assert task.status_code == 200
    task_id = task.json()["id"]
    assert client.get(f"/api/sprints/{sprint_id}/tasks", headers=pm_hdrs).status_code == 200
    assert client.put(f"/api/sprints/{sprint_id}/tasks/{task_id}", json={"status": "done"}, headers=pm_hdrs).status_code == 200
    assert client.get(f"/api/burndown/{sprint_id}", headers=pm_hdrs).status_code == 200

    # Gantt, Roadmap, SLA, Satisfaction
    assert client.get(f"/api/gantt/{pid}", headers=pm_hdrs).status_code == 200
    assert client.get(f"/api/roadmap/{cid}", headers=pm_hdrs).status_code == 200
    assert client.get("/api/sla/dashboard", headers=pm_hdrs).status_code == 200
    assert client.get("/api/sla/config", headers=pm_hdrs).status_code == 200
    assert client.post(f"/api/satisfaction/{pid}", json={"rating": 5, "feedback": "Smooth"}, headers=pm_hdrs).status_code == 200
    assert client.get(f"/api/satisfaction/{pid}", headers=pm_hdrs).status_code == 200

    # Analytics & sentiment
    assert client.get("/api/analytics/predictions?weeks=4", headers=pm_hdrs).status_code == 200
    assert client.get("/api/analytics/anomalies", headers=pm_hdrs).status_code == 200
    assert client.get("/api/analytics/usage", headers=pm_hdrs).status_code == 200
    assert client.get("/api/analytics/forecast/sprints?sprints=3", headers=pm_hdrs).status_code == 200
    assert client.post("/api/analytics/sentiment", json={"text": "Great smooth deployment"}, headers=pm_hdrs).status_code == 200

    # Comments & Notifications
    cmt = client.post(
        "/api/comments",
        json={"entity_type": "project", "entity_id": pid, "content": "Checking @Acme PM"},
        headers=pm_hdrs,
    )
    assert cmt.status_code == 200
    assert client.get(f"/api/comments/project/{pid}", headers=pm_hdrs).status_code == 200
    assert client.get("/api/notifications", headers=pm_hdrs).status_code == 200
    assert client.put("/api/notifications/read-all", headers=pm_hdrs).status_code == 200

    # Templates & Scheduled reports
    tpl = client.post(
        "/api/templates",
        json={"name": "Security Audit CR", "category": "security", "description": "Standard audit", "default_modules": ["authentication"]},
        headers=pm_hdrs,
    )
    assert tpl.status_code == 200
    tid = tpl.json()["id"]
    assert client.get("/api/templates", headers=pm_hdrs).status_code == 200
    assert client.post(f"/api/templates/{tid}/apply", json={"variables": {}}, headers=pm_hdrs).status_code == 200

    sr = client.post(
        "/api/reports/scheduled",
        json={"name": "Weekly Digest", "report_type": "project", "frequency": "weekly", "project_id": pid, "recipients": ["pm1@acme.example.com"]},
        headers=pm_hdrs,
    )
    assert sr.status_code == 200
    srid = sr.json()["id"]
    assert client.get("/api/reports/scheduled", headers=pm_hdrs).status_code == 200
    assert client.post(f"/api/reports/scheduled/{srid}/run", headers=pm_hdrs).status_code == 200
    assert client.get("/api/reports/team", headers=pm_hdrs).status_code == 200


def test_admin_endpoints_companies_audit_ip_and_encryption(client: TestClient, actors: dict):
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])

    assert client.get("/api/admin/users", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/companies", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/analytics/overview", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/analytics/users", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/analytics/projects", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/audit-logs", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/settings", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/encryption/status", headers=admin_hdrs).status_code == 200

    ip_add = client.post(
        "/api/admin/ip-whitelist",
        json={"ip_range": "203.0.113.10", "description": "Office VPN"},
        headers=admin_hdrs,
    )
    assert ip_add.status_code == 200
    ip_id = ip_add.json()["id"]
    assert client.get("/api/admin/ip-whitelist", headers=admin_hdrs).status_code == 200
    assert client.delete(f"/api/admin/ip-whitelist/{ip_id}", headers=admin_hdrs).status_code == 200

    # Company & Admin User CRUD
    comp = client.post(
        "/api/admin/companies",
        json={"name": "Initech Labs", "slug": "initech-labs", "subscription_tier": "pro"},
        headers=admin_hdrs,
    )
    assert comp.status_code == 200
    comp_id = comp.json()["id"]
    assert client.get(f"/api/admin/companies/{comp_id}", headers=admin_hdrs).status_code == 200
    assert client.put(f"/api/admin/companies/{comp_id}", json={"name": "Initech Updated"}, headers=admin_hdrs).status_code == 200

    usr = client.post(
        "/api/admin/users",
        json={
            "email": "newdev@initech.example.com",
            "password": "DevPassword!2026",
            "full_name": "New Dev",
            "role": "client",
            "is_verified": True,
        },
        headers=admin_hdrs,
    )
    assert usr.status_code == 200
    uid = usr.json()["id"]
    assert client.put(f"/api/admin/users/{uid}/role", json={"role": "project_manager"}, headers=admin_hdrs).status_code == 200
    assert client.post(f"/api/admin/companies/{comp_id}/assign-pm?user_id={uid}", headers=admin_hdrs).status_code == 200
    assert client.delete(f"/api/admin/users/{uid}", headers=admin_hdrs).status_code == 200
    assert client.delete(f"/api/admin/companies/{comp_id}", headers=admin_hdrs).status_code == 200


def test_auth_registration_profile_and_project_members_lifecycle(client: TestClient, actors: dict):
    import re

    from app.utils.email import clear_local_dev_outbox, get_local_dev_outbox

    clear_local_dev_outbox()
    # Register a fresh user, verify via outbox code, update profile, change & reset password
    reg = client.post(
        "/api/auth/register",
        json={
            "email": "fresh.user@acme.example.com",
            "password": "FreshUser!2026",
            "full_name": "Fresh User",
        },
    )
    assert reg.status_code == 200
    outbox = get_local_dev_outbox()
    assert outbox
    m = re.search(r"\b(\d{6})\b", outbox[-1]["html"])
    assert m, f"No 6-digit verification code found in {outbox[-1]['html']}"
    assert client.post("/api/auth/verify-email", json={"token": m.group(1)}).status_code == 200
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])
    users_res = client.get("/api/admin/users?search=fresh.user@acme.example.com", headers=admin_hdrs).json()
    fresh_id = users_res["users"][0]["id"]
    assert client.patch(
        f"/api/admin/users/{fresh_id}/verify",
        json={"role": "client"},
        headers=admin_hdrs,
    ).status_code == 200

    hdrs = login_headers(client, "fresh.user@acme.example.com", "FreshUser!2026")
    assert client.put("/api/auth/me", json={"department": "Engineering"}, headers=hdrs).status_code == 200
    assert client.post(
        "/api/auth/change-password",
        json={"current_password": "FreshUser!2026", "new_password": "FreshUser!2027"},
        headers=hdrs,
    ).status_code == 200

    clear_local_dev_outbox()
    assert client.post("/api/auth/forgot-password", json={"email": "fresh.user@acme.example.com"}).status_code == 200
    rm = re.search(r"\b(\d{6})\b", get_local_dev_outbox()[-1]["html"])
    assert rm
    assert client.post(
        "/api/auth/reset-password",
        json={"token": rm.group(1), "new_password": "FreshUser!2028"},
    ).status_code == 200

    # Project create, member add/remove, requirement create/update/delete, project delete
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    p_resp = client.post(
        "/api/projects",
        json={
            "name": "Lifecycle Project",
            "description": "Disposable project",
            "team_size": 3,
            "total_budget": 120000,
            "timeline_days": 20,
            "stage": "early",
            "currency": "INR",
        },
        headers=pm_hdrs,
    )
    assert p_resp.status_code == 200
    pid = p_resp.json()["id"]
    assert client.post(
        f"/api/projects/{pid}/members",
        json={"user_id": actors["client_a"]["id"], "role": "viewer"},
        headers=pm_hdrs,
    ).status_code == 200
    assert client.get(f"/api/projects/{pid}/members", headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/projects/{pid}/members/{actors['client_a']['id']}", headers=pm_hdrs).status_code == 200

    req = client.post(
        "/api/requirements",
        json={"project_id": pid, "title": "Temp Req", "complexity": "low", "priority": "low"},
        headers=pm_hdrs,
    )
    assert req.status_code == 200
    rid = req.json()["id"]
    assert client.put(f"/api/requirements/{rid}", json={"complexity": "medium"}, headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/requirements/{rid}", headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/projects/{pid}", headers=admin_hdrs).status_code == 200

    # Outcomes list, comments edit/delete, templates edit/delete, notifications read/unread
    assert client.get(f"/api/outcomes?project_id={actors['project_id']}", headers=pm_hdrs).status_code == 200
    c_resp = client.post(
        "/api/comments",
        json={"entity_type": "project", "entity_id": actors["project_id"], "content": "Initial note"},
        headers=pm_hdrs,
    )
    cid_cmt = c_resp.json()["id"]
    assert client.put(f"/api/comments/{cid_cmt}", json={"content": "Updated note"}, headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/comments/{cid_cmt}", headers=pm_hdrs).status_code == 200

    t_resp = client.post(
        "/api/templates",
        json={"name": "Temp Tpl", "category": "general", "description": "Desc"},
        headers=pm_hdrs,
    )
    tid = t_resp.json()["id"]
    assert client.put(f"/api/templates/{tid}", json={"name": "Temp Tpl Updated"}, headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/templates/{tid}", headers=pm_hdrs).status_code == 200

    notifs = client.get("/api/notifications", headers=pm_hdrs).json()
    if notifs:
        nid = notifs[0]["id"]
        assert client.put(f"/api/notifications/{nid}/read", headers=pm_hdrs).status_code == 200
        assert client.put(f"/api/notifications/{nid}/unread", headers=pm_hdrs).status_code == 200
        assert client.delete(f"/api/notifications/{nid}", headers=pm_hdrs).status_code == 200


def test_webhooks_change_requests_real_ip_and_scheduled_reports_cleanup(client: TestClient, actors: dict):
    import hashlib
    import hmac
    import json as _json

    from starlette.requests import Request

    from app.real_ip import get_client_ip

    # Real IP helper respects direct peer vs trusted proxy
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(b"x-forwarded-for", b"198.51.100.5, 10.0.0.1")],
        "client": ("192.0.2.10", 12345),
    }
    assert get_client_ip(Request(scope)) == "192.0.2.10"

    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    # Change requests list & detail
    crs = client.get(f"/api/change-requests?project_id={actors['project_id']}", headers=pm_hdrs)
    assert crs.status_code == 200
    if crs.json():
        cr_id = crs.json()[0]["id"]
        assert client.get(f"/api/change-requests/{cr_id}", headers=pm_hdrs).status_code == 200

    # Scheduled reports update & delete
    srs = client.get("/api/reports/scheduled", headers=pm_hdrs).json()
    if srs:
        srid = srs[0]["id"]
        assert client.put(f"/api/reports/scheduled/{srid}", json={"frequency": "monthly"}, headers=pm_hdrs).status_code == 200
        assert client.delete(f"/api/reports/scheduled/{srid}", headers=pm_hdrs).status_code == 200

    # Inbound webhook HMAC signature check + webhook delete
    hooks = client.get("/api/integrations/webhooks", headers=admin_hdrs).json()
    if hooks:
        hid = hooks[0]["id"]
        assert client.delete(f"/api/integrations/webhooks/{hid}", headers=admin_hdrs).status_code == 200

    body = _json.dumps({"event": "ping"}).encode()
    sig = "sha256=" + hmac.new(b"test-inbound-secret", body, hashlib.sha256).hexdigest()
    assert client.post(
        "/api/integrations/inbound/github",
        content=body,
        headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
    ).status_code in (200, 400, 401, 404)


def test_real_ip_notifications_webhooks_and_analytics_full_paths(client: TestClient, actors: dict, monkeypatch):
    from starlette.requests import Request

    from app.core.config import get_settings
    from app.database import SessionLocal
    from app.models import Notification
    from app.real_ip import _ip_in_trusted_proxies, get_client_ip

    # 1. Real IP trusted proxy CIDR & exact IP validation
    assert _ip_in_trusted_proxies("10.0.0.5", ["10.0.0.0/24"]) is True
    assert _ip_in_trusted_proxies("192.0.2.1", ["192.0.2.1"]) is True
    assert _ip_in_trusted_proxies("not-an-ip", ["10.0.0.0/24"]) is False
    assert _ip_in_trusted_proxies("10.0.0.5", ["bad-cidr", "10.0.0.5"]) is True

    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8")
    get_settings.cache_clear()
    try:
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")],
            "client": ("10.0.0.2", 12345),
        }
        assert get_client_ip(Request(scope)) == "203.0.113.9"
        bad_fwd = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"x-forwarded-for", b"invalid-ip")],
            "client": ("10.0.0.2", 12345),
        }
        assert get_client_ip(Request(bad_fwd)) == "10.0.0.2"
    finally:
        monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
        get_settings.cache_clear()

    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])

    # 2. Notifications lifecycle (create in DB -> list -> read -> unread -> read-all -> delete -> 404)
    with SessionLocal() as db:
        notif = Notification(
            user_id=actors["pm1"]["id"],
            type="info",
            title="Test Alert",
            message="Test notification body",
            is_read=False,
        )
        db.add(notif)
        db.commit()
        db.refresh(notif)
        nid = notif.id

    listed = client.get("/api/notifications", headers=pm_hdrs)
    assert listed.status_code == 200 and any(n["id"] == nid for n in listed.json())
    assert client.put(f"/api/notifications/{nid}/read", headers=pm_hdrs).status_code == 200
    assert client.put(f"/api/notifications/{nid}/unread", headers=pm_hdrs).status_code == 200
    assert client.put("/api/notifications/read-all", headers=pm_hdrs).status_code == 200
    assert client.delete(f"/api/notifications/{nid}", headers=pm_hdrs).status_code == 200
    assert client.put("/api/notifications/999999/read", headers=pm_hdrs).status_code == 404
    assert client.put("/api/notifications/999999/unread", headers=pm_hdrs).status_code == 404
    assert client.delete("/api/notifications/999999", headers=pm_hdrs).status_code == 404

    # 3. Webhooks CRUD, deliveries, trigger, and inbound Jira/Slack/GitHub webhooks
    wh_create = client.post(
        "/api/integrations/webhooks",
        json={
            "name": "External Release Hook",
            "type": "generic",
            "url": "https://example.com/hook",
            "events": ["change_request.approved"],
            "secret": "whsec_test_secret_123456",
        },
        headers=admin_hdrs,
    )
    assert wh_create.status_code == 200
    wh_id = wh_create.json()["id"]
    assert client.get(f"/api/integrations/webhooks/{wh_id}/deliveries", headers=admin_hdrs).status_code == 200
    assert client.post(f"/api/integrations/webhooks/{wh_id}/test", headers=admin_hdrs).status_code in (200, 400, 502)
    assert client.post(
        "/api/integrations/trigger/change_request.approved",
        json={"event": "change_request.approved", "payload": {"id": 1}},
        headers=admin_hdrs,
    ).status_code == 200
    assert client.delete(f"/api/integrations/webhooks/{wh_id}", headers=admin_hdrs).status_code == 200
    assert client.delete("/api/integrations/webhooks/999999", headers=admin_hdrs).status_code == 404

    assert client.post("/api/integrations/jira/webhook", json={"issue": {"key": "IG-1"}}).status_code in (200, 400, 401)
    assert client.post("/api/integrations/slack/webhook", json={"challenge": "ok"}).status_code in (200, 400, 401)
    assert client.post("/api/integrations/github/webhook", json={"action": "opened"}).status_code in (200, 400, 401)

    # 4. Analytics anomaly detection & thread sentiment with real project comments
    pid = actors["project_id"]
    for i in range(3):
        c_res = client.post(
            "/api/comments",
            json={
                "entity_type": "project",
                "entity_id": pid,
                "content": f"Sprint update {i}: great progress and solid stability!" if i != 1 else "Blocked on flaky test.",
            },
            headers=pm_hdrs,
        )
        assert c_res.status_code == 200

    ts_res = client.get(f"/api/analytics/sentiment/thread/project/{pid}", headers=pm_hdrs)
    assert ts_res.status_code == 200
    assert ts_res.json()["overall"] in ("positive", "neutral", "negative")
    assert client.get("/api/analytics/sentiment/thread/unknown/1", headers=pm_hdrs).status_code == 400

    anom_res = client.get(f"/api/analytics/anomalies?project_id={pid}&threshold=0.5", headers=pm_hdrs)
    assert anom_res.status_code == 200
    assert client.get("/api/analytics/usage?period=week", headers=pm_hdrs).status_code == 200
    assert client.get("/api/analytics/usage?period=quarter", headers=admin_hdrs).status_code == 200
