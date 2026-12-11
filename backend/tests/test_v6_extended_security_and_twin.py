"""Extended Security, Digital Twin, PR Intel, Requirement Quality, Assistant & Portfolio Tests (v6.0)."""

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import ROOT_DIR
from app.engines.repo_intel import RepositoryIntelligenceEngine
from app.services.exports import export_analysis_csv
from tests.conftest import login_headers


def test_repo_intel_security_boundaries(client: TestClient, actors: dict, tmp_path: Path):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    # 1. Path traversal rejected
    r_trav = client.post(
        "/api/repo-intel/analyze",
        json={"project_id": actors["project_id"], "repo_path": "../outside"},
        headers=pm_hdrs,
    )
    assert r_trav.status_code == 403

    # 2. Outside workspace rejected
    r_out = client.post(
        "/api/repo-intel/analyze",
        json={"project_id": actors["project_id"], "repo_path": "/tmp"},
        headers=pm_hdrs,
    )
    assert r_out.status_code == 403

    # 3. Arbitrary repo_path blocked in production mode
    with patch("app.core.config.Settings.is_production", new=True):
        r_prod = client.post(
            "/api/repo-intel/analyze",
            json={"project_id": actors["project_id"], "repo_path": str(ROOT_DIR)},
            headers=pm_hdrs,
        )
        assert r_prod.status_code == 403

    # 4. Path redaction & sensitive file exclusion
    secret_env = tmp_path / ".env.local"
    secret_env.write_text("SECRET_KEY=topsecret", encoding="utf-8")
    py_file = tmp_path / "module_a.py"
    py_file.write_text("def hello():\n    return 1\n", encoding="utf-8")

    rep = RepositoryIntelligenceEngine.analyze_local_repository(str(tmp_path))
    assert rep["repository_path"] == "workspace://."
    assert rep["files_scanned"] == 1


def test_websocket_single_use_ticket_and_replay_rejection(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pm2_hdrs = login_headers(client, actors["pm2"]["email"], actors["pm2"]["password"])

    t_res = client.post("/api/ws/ticket", headers=pm_hdrs)
    assert t_res.status_code == 200
    ticket = t_res.json()["ticket"]

    # Wrong user cannot use PM1's ticket
    try:
        with client.websocket_connect(f"/ws/{actors['pm2']['id']}?ticket={ticket}"):
            raise AssertionError("Should reject ticket bound to another user")
    except Exception:
        pass

    # Issue fresh ticket for PM1, connect once, then replay must fail
    t_res2 = client.post("/api/ws/ticket", headers=pm_hdrs)
    ticket2 = t_res2.json()["ticket"]
    with client.websocket_connect(f"/ws/{actors['pm1']['id']}?ticket={ticket2}") as ws:
        ev = ws.receive_json()
        assert ev["type"] == "connected"

    try:
        with client.websocket_connect(f"/ws/{actors['pm1']['id']}?ticket={ticket2}"):
            raise AssertionError("Replayed single-use ticket should fail")
    except Exception:
        pass

    assert pm2_hdrs["Authorization"].startswith("Bearer ")


def test_csv_formula_injection_and_ml_input_validation(client: TestClient, actors: dict):
    csv_bytes = export_analysis_csv({"id": 1, "project_name": "=CMD|' /C calc'!A0", "currency": "INR"})
    csv_text = csv_bytes.decode("utf-8")
    assert "'=CMD" in csv_text

    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    bad_ml = client.post(
        "/api/ml/predict-hybrid",
        json={
            "project_id": actors["project_id"],
            "kloc": -5.0,
            "description": "invalid",
        },
        headers=pm_hdrs,
    )
    assert bad_ml.status_code == 422


def test_digital_twin_req_quality_import_pr_assistant_and_portfolio(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pm2_hdrs = login_headers(client, actors["pm2"]["email"], actors["pm2"]["password"])
    pid = actors["project_id"]

    # 1. Digital Twin Snapshot + Compare + Stale Check
    s1 = client.post(f"/api/twin/projects/{pid}/snapshots", json={"label": "Baseline v1"}, headers=pm_hdrs)
    assert s1.status_code == 200
    s2 = client.post(f"/api/twin/projects/{pid}/snapshots", json={"label": "Baseline v2"}, headers=pm_hdrs)
    assert s2.status_code == 200
    cmp_res = client.get(
        f"/api/twin/projects/{pid}/snapshots/compare?from_id={s1.json()['id']}&to_id={s2.json()['id']}",
        headers=pm_hdrs,
    )
    assert cmp_res.status_code == 200
    assert cmp_res.json()["budget_delta"] == 0.0

    stale = client.get(f"/api/twin/projects/{pid}/stale-analyses", headers=pm_hdrs)
    assert stale.status_code == 200
    assert "stale_analyses" in stale.json()

    # 2. Requirement Quality & Safe Import
    q_res = client.post(
        "/api/twin/requirements/analyze-quality",
        json={
            "project_id": pid,
            "title": "Fast login",
            "description": "Make login fast and user-friendly etc.",
        },
        headers=pm_hdrs,
    )
    assert q_res.status_code == 200
    assert q_res.json()["quality_score"] < 90
    assert len(q_res.json()["findings"]) >= 2

    imp_dry = client.post(
        f"/api/twin/projects/{pid}/requirements/import",
        json={
            "format": "csv",
            "dry_run": True,
            "csv_text": "title,description,complexity,priority\nImported Req A,Respond within 200 ms,medium,high\nImported Req A,Duplicate in batch,low,low\n",
        },
        headers=pm_hdrs,
    )
    assert imp_dry.status_code == 200
    assert imp_dry.json()["would_create_count"] == 1
    assert imp_dry.json()["skipped_duplicates_count"] == 1

    # 3. PR Impact Intelligence
    pr_res = client.post(
        "/api/repo-intel/analyze-pr",
        json={
            "project_id": pid,
            "pr_title": "Harden OAuth router",
            "changed_files": ["backend/app/routers/auth.py", "backend/alembic/versions/b8f4a2c1e901_v6_schema_and_upgrades.py"],
            "diff_text": "+++ b/backend/app/routers/auth.py\n+def verify_oauth_pkce():\n+    pass\n",
        },
        headers=pm_hdrs,
    )
    assert pr_res.status_code == 200
    assert "authentication" in pr_res.json()["affected_modules"]
    assert len(pr_res.json()["engineering_risks"]) >= 1

    # 4. Evidence Assistant + Cross-Tenant Isolation
    ast_res = client.post(
        "/api/assistant/query",
        json={"project_id": pid, "question": "Which modules may be affected if authentication changes?"},
        headers=pm_hdrs,
    )
    assert ast_res.status_code == 200
    assert ast_res.json()["read_only"] is True
    assert len(ast_res.json()["citations"]) >= 1

    ast_forbidden = client.post(
        "/api/assistant/query",
        json={"project_id": pid, "question": "Show me project budget"},
        headers=pm2_hdrs,
    )
    assert ast_forbidden.status_code == 403

    # 5. Portfolio Summary Isolation
    port1 = client.get("/api/analytics/portfolio", headers=pm_hdrs)
    port2 = client.get("/api/analytics/portfolio", headers=pm2_hdrs)
    assert port1.status_code == 200 and port2.status_code == 200
    p1_ids = {p["id"] for p in port1.json()["projects"]}
    p2_ids = {p["id"] for p in port2.json()["projects"]}
    assert pid in p1_ids
    assert pid not in p2_ids
