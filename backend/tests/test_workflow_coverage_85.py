"""Targeted workflow, security, and calculation coverage tests to push backend >= 85%."""

import asyncio
import hashlib
import hmac
import json
import os
import time
from unittest.mock import AsyncMock, patch

from app.currency import convert, format_currency, get_rate, refresh_rates_in_db
from app.database import SessionLocal
from tests.conftest import login_headers


def test_change_request_reject_and_admin_overrule(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    admin_h = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])

    # Create & analyze a change request via /api/analyze
    analyze_resp = client.post(
        "/api/analyze",
        headers=pm1_h,
        json={
            "project_id": actors["project_id"],
            "requirement_id": actors["req1_id"],
            "change_type": "addition",
            "change_priority": "high",
            "affected_modules": ["auth", "session"],
            "change_description": "Add OAuth2 PKCE flow to authentication service",
        },
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    cr_id = analyze_resp.json()["change_request_id"]

    # Non-admin cannot overrule
    forbid_resp = client.post(
        f"/api/change-requests/{cr_id}/overrule",
        headers=pm1_h,
        json={"comment": "approve override"},
    )
    assert forbid_resp.status_code == 403

    # PM rejects
    rej_resp = client.post(
        f"/api/change-requests/{cr_id}/reject",
        headers=pm1_h,
        json={"comment": "Defer until Q3"},
    )
    assert rej_resp.status_code == 200, rej_resp.text

    # Re-rejecting an already rejected CR fails
    bad_rej = client.post(
        f"/api/change-requests/{cr_id}/reject",
        headers=pm1_h,
        json={"comment": "Again"},
    )
    assert bad_rej.status_code == 400

    # Admin overrules to approved
    overrule_app = client.post(
        f"/api/change-requests/{cr_id}/overrule",
        headers=admin_h,
        json={"comment": "Approve for security compliance"},
    )
    assert overrule_app.status_code == 200
    assert overrule_app.json()["baseline_applied"] is True

    # Admin overrules back to rejected (reverts baseline)
    overrule_rej = client.post(
        f"/api/change-requests/{cr_id}/overrule",
        headers=admin_h,
        json={"comment": "Reject after executive review"},
    )
    assert overrule_rej.status_code == 200
    assert overrule_rej.json()["baseline_applied"] is False


def test_comments_crud_and_reactions(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    client_h = login_headers(client, actors["client_a"]["email"], actors["client_a"]["password"])

    create_resp = client.post(
        "/api/comments",
        headers=pm1_h,
        json={
            "entity_type": "project",
            "entity_id": actors["project_id"],
            "content": "Reviewing baseline with @Acme",
        },
    )
    assert create_resp.status_code in (200, 201), create_resp.text
    cid = create_resp.json()["id"]

    # Client cannot edit PM's comment
    forbid_edit = client.put(
        f"/api/comments/{cid}",
        headers=client_h,
        json={"content": "Unauthorized edit"},
    )
    assert forbid_edit.status_code == 403

    # PM edits comment
    edit_resp = client.put(
        f"/api/comments/{cid}",
        headers=pm1_h,
        json={"content": "Updated baseline review"},
    )
    assert edit_resp.status_code == 200

    # Client adds then removes reaction
    react_add = client.post(
        f"/api/comments/{cid}/react",
        headers=client_h,
        json={"reaction_type": "thumbs_up"},
    )
    assert react_add.status_code == 200
    assert react_add.json()["message"] == "Reaction added"

    react_rm = client.post(
        f"/api/comments/{cid}/react",
        headers=client_h,
        json={"reaction_type": "thumbs_up"},
    )
    assert react_rm.status_code == 200
    assert react_rm.json()["message"] == "Reaction removed"

    # PM deletes comment
    del_resp = client.delete(f"/api/comments/{cid}", headers=pm1_h)
    assert del_resp.status_code == 200


def test_requirement_dependencies_lifecycle(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    req1_id = actors["req1_id"]
    req2_id = actors["req2_id"]

    # Self dependency rejected
    self_dep = client.post(
        f"/api/requirements/{req1_id}/dependencies",
        headers=pm1_h,
        json={"depends_on_id": req1_id, "dependency_type": "blocks"},
    )
    assert self_dep.status_code == 400

    # Add dependency
    add_dep = client.post(
        f"/api/requirements/{req1_id}/dependencies",
        headers=pm1_h,
        json={
            "depends_on_id": req2_id,
            "dependency_type": "depends_on",
            "weight": 0.8,
            "confidence": 0.9,
            "source": "manual",
            "evidence": {"note": "Auth needs billing role"},
        },
    )
    assert add_dep.status_code == 200, add_dep.text
    dep_id = add_dep.json()["id"]

    # Update same dependency
    upd_dep = client.post(
        f"/api/requirements/{req1_id}/dependencies",
        headers=pm1_h,
        json={
            "depends_on_id": req2_id,
            "dependency_type": "blocks",
            "weight": 0.95,
            "confidence": 0.95,
            "source": "manual",
        },
    )
    assert upd_dep.status_code == 200
    assert upd_dep.json()["message"] == "Dependency updated"

    # Remove dependency
    del_dep = client.delete(f"/api/requirements/{req1_id}/dependencies/{dep_id}", headers=pm1_h)
    assert del_dep.status_code == 200


def test_sla_config_and_status_and_assistant(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    # Invalid SLA risk level
    bad_sla = client.post(
        "/api/sla/config",
        headers=pm1_h,
        json={"risk_level": "unknown", "max_approval_hours": 10},
    )
    assert bad_sla.status_code == 400

    # Create and update SLA config
    ok_sla = client.post(
        "/api/sla/config",
        headers=pm1_h,
        json={"risk_level": "high", "max_approval_hours": 24, "escalation_role": "admin"},
    )
    assert ok_sla.status_code == 200
    ok_sla2 = client.post(
        "/api/sla/config",
        headers=pm1_h,
        json={"risk_level": "high", "max_approval_hours": 12, "escalation_role": "admin"},
    )
    assert ok_sla2.status_code == 200

    list_sla = client.get("/api/sla/config", headers=pm1_h)
    assert list_sla.status_code == 200
    assert any(item["risk_level"] == "high" and item["max_approval_hours"] == 12 for item in list_sla.json())

    status_sla = client.get("/api/sla/dashboard", headers=pm1_h)
    assert status_sla.status_code == 200
    assert "compliance_rate" in status_sla.json()

    # Evidence assistant cost & fallback queries
    q_cost = client.post(
        "/api/assistant/query",
        headers=pm1_h,
        json={"project_id": actors["project_id"], "question": "Why did the cost and schedule estimate increase?"},
    )
    assert q_cost.status_code == 200, q_cost.text
    assert q_cost.json()["read_only"] is True

    q_fallback = client.post(
        "/api/assistant/query",
        headers=pm1_h,
        json={"project_id": actors["project_id"], "question": "Summarize project overview"},
    )
    assert q_fallback.status_code == 200
    assert q_fallback.json()["answer"]


def test_scenarios_crud_compare_pareto_and_multi(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    # Create two CRs + analyses via /api/analyze
    cr_ids = []
    analysis_ids = []
    for idx, mods in enumerate((["auth", "billing"], ["auth", "billing"])):
        an_r = client.post(
            "/api/analyze",
            headers=pm1_h,
            json={
                "project_id": actors["project_id"],
                "requirement_id": actors["req1_id"] if idx == 0 else actors["req2_id"],
                "change_type": "modification",
                "change_priority": "medium" if idx == 0 else "high",
                "affected_modules": mods,
                "change_description": f"Scenario CR {idx}",
            },
        )
        assert an_r.status_code == 200, an_r.text
        cr_ids.append(an_r.json()["change_request_id"])
        analysis_ids.append(an_r.json()["id"])

    # Create two scenarios
    s1 = client.post(
        "/api/scenarios",
        headers=pm1_h,
        json={"name": "Low Risk Path", "analysis_id": analysis_ids[0], "tags": ["baseline"]},
    )
    s2 = client.post(
        "/api/scenarios",
        headers=pm1_h,
        json={"name": "Aggressive Path", "analysis_id": analysis_ids[1], "tags": ["fast"]},
    )
    assert s1.status_code in (200, 201) and s2.status_code in (200, 201)
    s1_id, s2_id = s1.json()["id"], s2.json()["id"]

    # Update scenario
    upd = client.put(
        f"/api/scenarios/{s1_id}",
        headers=pm1_h,
        json={"name": "Low Risk Path v2", "tags": ["baseline", "verified"]},
    )
    assert upd.status_code == 200

    # Compare & Pareto
    cmp_r = client.post("/api/scenarios/compare", headers=pm1_h, json={"scenario_ids": [s1_id, s2_id]})
    assert cmp_r.status_code == 200
    assert len(cmp_r.json()) == 2

    pareto_r = client.post("/api/scenarios/pareto", headers=pm1_h, json={"scenario_ids": [s1_id, s2_id]})
    assert pareto_r.status_code == 200
    assert pareto_r.json()["pareto_optimal_count"] >= 1

    # Simulate single with project_id & scenario_id
    sim_r = client.post(
        "/api/scenarios/simulate",
        headers=pm1_h,
        json={"project_id": actors["project_id"], "scenario_id": s1_id, "n_iterations": 200, "seed": 42},
    )
    assert sim_r.status_code == 200

    # Multi-CR simulation
    multi_r = client.post(
        "/api/scenarios/simulate-multi",
        headers=pm1_h,
        json={"project_id": actors["project_id"], "change_request_ids": cr_ids},
    )
    assert multi_r.status_code == 200, multi_r.text
    mdata = multi_r.json()
    assert "billing" in mdata["deduplicated_shared_modules"]
    assert mdata["deduplicated_combined"]["shared_testing_setup_savings_hours"] > 0
    assert mdata["deduplicated_combined"]["independent_implementation_hours"] > 0

    # Delete scenarios
    assert client.delete(f"/api/scenarios/{s1_id}", headers=pm1_h).status_code == 200
    assert client.delete(f"/api/scenarios/{s2_id}", headers=pm1_h).status_code == 200


def test_webhook_signatures_and_currency_helpers(client):
    jira_secret = "test-jira-secret-123"
    slack_secret = "test-slack-secret-123"
    gh_secret = "test-gh-secret-123"

    payload_bytes = json.dumps({"webhookEvent": "jira:issue_updated", "issue": {"key": "IG-42"}}).encode("utf-8")
    valid_sig = "sha256=" + hmac.new(jira_secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()

    with patch.dict(
        os.environ,
        {
            "JIRA_WEBHOOK_SECRET": jira_secret,
            "SLACK_SIGNING_SECRET": slack_secret,
            "GITHUB_WEBHOOK_SECRET": gh_secret,
        },
    ):
        # Invalid Jira signature -> 401
        bad_jira = client.post(
            "/api/integrations/jira/webhook",
            content=payload_bytes,
            headers={"X-Hub-Signature-256": "sha256=deadbeef"},
        )
        assert bad_jira.status_code == 401

        # Valid Jira signature -> 200
        ok_jira = client.post(
            "/api/integrations/jira/webhook",
            content=payload_bytes,
            headers={"X-Hub-Signature-256": valid_sig},
        )
        assert ok_jira.status_code == 200
        assert ok_jira.json()["event"] == "jira:issue_updated"

        # Slack expired timestamp -> 401
        old_ts = str(int(time.time()) - 600)
        slack_body = json.dumps({"challenge": "verify-me"}).encode("utf-8")
        expired_slack = client.post(
            "/api/integrations/slack/webhook",
            content=slack_body,
            headers={"X-Slack-Signature": "v0=abc", "X-Slack-Request-Timestamp": old_ts},
        )
        assert expired_slack.status_code == 401

        # Valid Slack challenge -> 200
        now_ts = str(int(time.time()))
        basestring = f"v0:{now_ts}:".encode("utf-8") + slack_body
        slack_sig = "v0=" + hmac.new(slack_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
        ok_slack = client.post(
            "/api/integrations/slack/webhook",
            content=slack_body,
            headers={"X-Slack-Signature": slack_sig, "X-Slack-Request-Timestamp": now_ts},
        )
        assert ok_slack.status_code == 200
        assert ok_slack.json()["challenge"] == "verify-me"

        # Valid GitHub webhook -> 200
        gh_body = json.dumps({"action": "opened", "pull_request": {"title": "Fix auth"}}).encode("utf-8")
        gh_sig = "sha256=" + hmac.new(gh_secret.encode("utf-8"), gh_body, hashlib.sha256).hexdigest()
        ok_gh = client.post(
            "/api/integrations/github/webhook",
            content=gh_body,
            headers={"X-Hub-Signature-256": gh_sig},
        )
        assert ok_gh.status_code == 200

    # Currency helpers & DB rate refresh
    db = SessionLocal()
    try:
        with patch("app.currency.fetch_live_rates", new=AsyncMock(return_value={"USD": 1.0, "INR": 84.0, "EUR": 0.92})):
            ok = asyncio.run(refresh_rates_in_db(db))
            assert ok is True
        assert get_rate(db, "USD", "INR") == 84.0
        assert get_rate(db, "USD", "USD") == 1.0
        assert convert(100.0, "USD", "INR", db) == 8400.0
        assert get_rate(db, "INR", "USD") > 0
        assert "8.4K" in format_currency(8400.0, "INR")
    finally:
        db.close()


def test_project_update_members_and_outcomes(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    # Update project budget & timeline
    upd = client.put(
        f"/api/projects/{pid}",
        headers=pm1_h,
        json={"total_budget": 650000, "timeline_days": 50},
    )
    assert upd.status_code == 200

    # List members
    members = client.get(f"/api/projects/{pid}/members", headers=pm1_h)
    assert members.status_code == 200
    assert len(members.json()) >= 1

    # Create an analyzed CR, record outcome, verify it, and list outcomes
    an_r = client.post(
        "/api/analyze",
        headers=pm1_h,
        json={
            "project_id": pid,
            "requirement_id": actors["req1_id"],
            "change_type": "modification",
            "change_priority": "medium",
            "affected_modules": ["auth"],
            "change_description": "Outcome tracking calibration CR",
        },
    )
    assert an_r.status_code == 200
    cr_id = an_r.json()["change_request_id"]

    rec = client.post(
        "/api/outcomes",
        headers=pm1_h,
        json={
            "change_request_id": cr_id,
            "actual_effort_hours": 28.0,
            "actual_duration_days": 4,
            "actual_cost": 45000.0,
            "currency": "INR",
            "rework_hours": 2.0,
            "defects_count": 1,
            "delay_days": 1,
            "deviation_reason": "Extra regression tests",
        },
    )
    assert rec.status_code == 200, rec.text
    oid = rec.json()["id"]

    ver = client.post(f"/api/outcomes/{oid}/verify", headers=pm1_h)
    assert ver.status_code == 200

    lst = client.get("/api/outcomes", headers=pm1_h)
    assert lst.status_code == 200
    assert len(lst.json()["outcomes"]) >= 1


def test_outbound_webhook_crud_and_ssrf_block(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    # SSRF block on loopback IP
    ssrf = client.post(
        "/api/integrations/webhooks",
        headers=pm1_h,
        json={"name": "Bad Hook", "type": "generic", "url": "http://127.0.0.1:8080/hook"},
    )
    assert ssrf.status_code in (400, 422)

    # Create valid outbound webhook
    create_wh = client.post(
        "/api/integrations/webhooks",
        headers=pm1_h,
        json={
            "name": "CI Hook",
            "type": "generic",
            "url": "https://example.com/impact-grid-hook",
            "secret": "whsec_test_12345",
            "events": ["cr.approved"],
        },
    )
    assert create_wh.status_code in (200, 201), create_wh.text
    wh_id = create_wh.json()["id"]

    lst = client.get("/api/integrations/webhooks", headers=pm1_h)
    assert lst.status_code == 200
    assert any(w["id"] == wh_id and w["has_secret"] is True for w in lst.json())

    del_wh = client.delete(f"/api/integrations/webhooks/{wh_id}", headers=pm1_h)
    assert del_wh.status_code == 200


def test_tfa_full_lifecycle_and_reports(client, actors):
    import pyotp

    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    cb_h = login_headers(client, actors["client_b"]["email"], actors["client_b"]["password"])

    # Status initially disabled
    st0 = client.get("/api/auth/2fa/status", headers=cb_h)
    assert st0.status_code == 200
    assert st0.json()["enabled"] is False

    # Setup 2FA + fetch QR PNG
    setup_r = client.post("/api/auth/2fa/setup", headers=cb_h)
    assert setup_r.status_code == 200, setup_r.text
    secret = setup_r.json()["secret"]
    qr_r = client.get("/api/auth/2fa/qr", headers=cb_h)
    assert qr_r.status_code == 200
    assert qr_r.headers["content-type"].startswith("image/png")

    # Verify with valid TOTP code
    code = pyotp.TOTP(secret).now()
    ver_r = client.post("/api/auth/2fa/verify", headers=cb_h, json={"code": code})
    assert ver_r.status_code == 200, ver_r.text
    new_h = {"Authorization": f"Bearer {ver_r.json()['access_token']}"}
    assert len(ver_r.json()["backup_codes"]) > 0

    # Status now enabled + regenerate backup codes
    st1 = client.get("/api/auth/2fa/status", headers=new_h)
    assert st1.status_code == 200 and st1.json()["enabled"] is True
    regen = client.get("/api/auth/2fa/backup-codes", headers=new_h)
    assert regen.status_code == 200 and len(regen.json()["backup_codes"]) > 0

    # Disable 2FA using backup code
    dis = client.post("/api/auth/2fa/disable", headers=new_h, json={"code": regen.json()["backup_codes"][0]})
    assert dis.status_code == 200

    # Team report & analysis report
    team_r = client.get("/api/reports/team", headers=pm1_h)
    assert team_r.status_code == 200 and team_r.json()["total_projects"] >= 1
    an_r = client.post(
        "/api/analyze",
        headers=pm1_h,
        json={
            "project_id": actors["project_id"],
            "requirement_id": actors["req1_id"],
            "change_type": "modification",
            "change_priority": "low",
            "affected_modules": ["auth"],
            "change_description": "Report breakdown check",
        },
    )
    assert an_r.status_code == 200
    rep_r = client.get(f"/api/reports/analysis/{an_r.json()['id']}", headers=pm1_h)
    assert rep_r.status_code == 200 and "cost_breakdown" in rep_r.json()


def test_project_client_linking_report_exports_and_admin_settings(client, actors):
    from app.models import SystemSetting

    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    admin_h = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])
    pid = actors["project_id"]

    # Link a brand-new client to the project
    c_resp = client.post(
        f"/api/projects/{pid}/clients",
        headers=pm1_h,
        json={"email": "new.client.cov@acme.example.com", "full_name": "New Cov Client"},
    )
    assert c_resp.status_code == 200, c_resp.text

    # Re-link existing client
    c_resp2 = client.post(
        f"/api/projects/{pid}/clients",
        headers=pm1_h,
        json={"email": "new.client.cov@acme.example.com", "full_name": "New Cov Client"},
    )
    assert c_resp2.status_code == 200

    # Export analysis report as csv, xlsx, pdf
    an_r = client.post(
        "/api/analyze",
        headers=pm1_h,
        json={
            "project_id": pid,
            "requirement_id": actors["req1_id"],
            "change_type": "modification",
            "change_priority": "medium",
            "affected_modules": ["auth"],
            "change_description": "Export formats check",
        },
    )
    assert an_r.status_code == 200
    aid = an_r.json()["id"]
    for fmt in ("csv", "xlsx", "pdf"):
        exp = client.get(f"/api/reports/analysis/{aid}/export?format={fmt}", headers=pm1_h)
        assert exp.status_code == 200, f"{fmt} export failed: {exp.text}"
        assert len(exp.content) > 20

    # Seed a SystemSetting & update it as admin
    db = SessionLocal()
    try:
        if not db.query(SystemSetting).filter(SystemSetting.key == "currency.default").first():
            db.add(SystemSetting(key="currency.default", value="INR", category="currency"))
            db.commit()
    finally:
        db.close()

    upd_s = client.put(
        "/api/admin/settings/currency.default",
        headers=admin_h,
        json={"value": "USD"},
    )
    assert upd_s.status_code == 200
    # Restore INR
    client.put("/api/admin/settings/currency.default", headers=admin_h, json={"value": "INR"})


def test_digital_twin_quality_audit_and_csv_import(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    # Quality audit for project requirements
    audit_r = client.get(f"/api/twin/projects/{pid}/requirements/quality-audit", headers=pm1_h)
    assert audit_r.status_code == 200, audit_r.text
    assert "average_quality_score" in audit_r.json()

    # CSV import dry run + commit
    csv_payload = "title,description,complexity,priority\nAudit Export Endpoint,Export audit logs with checksum,medium,high\n"
    dry_r = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=pm1_h,
        json={"format": "csv", "csv_text": csv_payload, "dry_run": True},
    )
    assert dry_r.status_code == 200, dry_r.text
    commit_r = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=pm1_h,
        json={"format": "csv", "csv_text": csv_payload, "dry_run": False},
    )
    assert commit_r.status_code == 200, commit_r.text


def test_digital_twin_xlsx_import(client, actors):
    import base64
    import io

    from openpyxl import Workbook

    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    wb = Workbook()
    ws = wb.active
    ws.append(["title", "description", "complexity", "priority"])
    ws.append(["XLSX Imported Security Audit", "Verify RBAC across endpoints", "high", "high"])
    buf = io.BytesIO()
    wb.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    resp = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        headers=pm1_h,
        json={"format": "xlsx", "xlsx_base64": b64, "dry_run": False},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["created_count"] >= 1

    # Also test coordination lease acquisition & release
    from app.services.coordination import release_job_lock, try_acquire_job_lock

    db = SessionLocal()
    try:
        assert try_acquire_job_lock(db, "test_job_cov", lease_seconds=60, min_interval_seconds=0) is True
        assert try_acquire_job_lock(db, "test_job_cov", lease_seconds=60, min_interval_seconds=0) is False
        release_job_lock(db, "test_job_cov", status="ok")
        # min_interval_seconds=60 blocks immediate re-run after status='ok'
        assert try_acquire_job_lock(db, "test_job_cov", lease_seconds=60, min_interval_seconds=60) is False
        # min_interval_seconds=0 allows immediate re-run
        assert try_acquire_job_lock(db, "test_job_cov", lease_seconds=60, min_interval_seconds=0) is True
        release_job_lock(db, "test_job_cov", status="ok")
    finally:
        db.close()


def test_health_ready_public_settings_and_root(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200
    pub = client.get("/api/settings/public")
    assert pub.status_code == 200
    assert "app.name" in pub.json()


def test_cpm_schedule_conflicts_and_ranked_tests():
    from pathlib import Path

    from app.engines.repo_intel import RepositoryIntelligenceEngine
    from app.engines.simulator import ScenarioSimulator

    # 1. CPM schedule: A(4h) -> B(6h) -> D(2h), A(4h) -> C(3h) -> D(2h)
    # Critical path is A -> B -> D (12h); C has 3h slack
    cpm = ScenarioSimulator.compute_cpm_schedule([
        {"id": "A", "duration_hours": 4, "depends_on": []},
        {"id": "B", "duration_hours": 6, "depends_on": ["A"]},
        {"id": "C", "duration_hours": 3, "depends_on": ["A"]},
        {"id": "D", "duration_hours": 2, "depends_on": ["B", "C"]},
    ])
    assert cpm["project_duration_hours"] == 12.0
    assert cpm["has_cycle"] is False
    assert cpm["critical_path"] == ["A", "B", "D"]
    by_id = {t["id"]: t for t in cpm["tasks"]}
    assert by_id["C"]["slack_hours"] == 3.0
    assert by_id["C"]["is_critical"] is False

    # 2. Change conflicts detection
    conflicts = ScenarioSimulator.detect_change_conflicts([
        {"change_type": "modification", "affected_modules": ["auth", "billing"]},
        {"change_type": "removal", "affected_modules": ["billing"]},
    ])
    assert len(conflicts) == 1
    assert conflicts[0]["shared_modules"] == ["billing"]
    assert conflicts[0]["severity"] == "high"

    # 3. Ranked tests on workspace backend
    repo_root = Path(__file__).resolve().parents[2]
    res = RepositoryIntelligenceEngine.analyze_local_repository(
        str(repo_root),
        affected_modules=["simulator"],
        change_keywords=["simulator", "calculator"],
        max_files=120,
    )
    assert "ranked_tests" in res
    assert len(res["ranked_tests"]) >= 1
    assert res["ranked_tests"][0]["evidence_type"] in ("statically_linked", "keyword_matched", "suite_fallback")


def test_cpm_schedule_api_valid_and_cycle_rejection(client, actors):
    pm1_h = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]

    ok_r = client.post(
        "/api/scenarios/cpm-schedule",
        headers=pm1_h,
        json={
            "project_id": pid,
            "tasks": [
                {"id": "T1", "duration_hours": 8, "depends_on": []},
                {"id": "T2", "duration_hours": 12, "depends_on": ["T1"]},
                {"id": "T3", "duration_hours": 4, "depends_on": ["T1"]},
                {"id": "T4", "duration_hours": 6, "depends_on": ["T2", "T3"]},
            ],
        },
    )
    assert ok_r.status_code == 200, ok_r.text
    body = ok_r.json()
    assert body["project_duration_hours"] == 26.0
    assert body["critical_path"] == ["T1", "T2", "T4"]

    cyc_r = client.post(
        "/api/scenarios/cpm-schedule",
        headers=pm1_h,
        json={
            "project_id": pid,
            "tasks": [
                {"id": "T1", "duration_hours": 8, "depends_on": ["T2"]},
                {"id": "T2", "duration_hours": 8, "depends_on": ["T1"]},
            ],
        },
    )
    assert cyc_r.status_code == 400
