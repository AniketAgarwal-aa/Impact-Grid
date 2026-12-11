"""End-to-End Backend Workflow, Export, ML Registry & Alembic Migration Tests."""

import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import BACKEND_DIR, ROOT_DIR
from tests.conftest import login_headers


def test_cr_approval_idempotency_rejection_outcomes_and_exports(client: TestClient, actors: dict):
    client_hdrs = login_headers(client, actors["client_a"]["email"], actors["client_a"]["password"])
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])
    pid = actors["project_id"]
    req_id = actors["req1_id"]

    # Check initial project baseline
    proj_before = client.get(f"/api/projects/{pid}", headers=pm_hdrs).json()
    budget_before = float(proj_before["total_budget"])
    days_before = int(proj_before["timeline_days"])

    # Client runs v6 analysis -> creates CR + ImpactAnalysis in 'analyzed' state
    analyze_resp = client.post(
        "/api/analyze?engine_version=6.0",
        json={
            "project_id": pid,
            "project_name": proj_before["name"],
            "team_size": proj_before["team_size"],
            "total_budget": budget_before,
            "timeline_days": days_before,
            "stage": proj_before["stage"],
            "currency": "INR",
            "requirement_id": req_id,
            "change_type": "addition",
            "change_priority": "high",
            "affected_modules": ["authentication", "api_gateway"],
            "change_description": "Add OAuth2 device authorization flow",
            "justification": "Enterprise SSO requirement",
        },
        headers=client_hdrs,
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    a1 = analyze_resp.json()
    analysis_id = a1["id"]
    cr_id = a1["change_request_id"]
    assert a1["calculation_version"] == "6.0"

    # Client submits & PM approves CR -> baseline increases once
    assert client.post(f"/api/change-requests/{cr_id}/submit", headers=client_hdrs).status_code == 200
    app1 = client.post(f"/api/change-requests/{cr_id}/approve", json={"comment": "Approved"}, headers=pm_hdrs)
    assert app1.status_code == 200

    proj_after_one = client.get(f"/api/projects/{pid}", headers=pm_hdrs).json()
    assert float(proj_after_one["total_budget"]) > budget_before

    # Re-approving same CR is idempotent and MUST NOT double-apply baseline
    app2 = client.post(f"/api/change-requests/{cr_id}/approve", json={"comment": "Double"}, headers=pm_hdrs)
    assert app2.status_code == 200
    assert app2.json().get("baseline_applied") is True
    proj_after_two = client.get(f"/api/projects/{pid}", headers=pm_hdrs).json()
    assert float(proj_after_two["total_budget"]) == float(proj_after_one["total_budget"])

    # Create a second CR and reject it -> baseline MUST NOT change
    a2_resp = client.post(
        "/api/analyze?engine_version=6.0",
        json={
            "project_id": pid,
            "project_name": proj_before["name"],
            "team_size": proj_before["team_size"],
            "total_budget": float(proj_after_one["total_budget"]),
            "timeline_days": int(proj_after_one["timeline_days"]),
            "stage": proj_before["stage"],
            "currency": "INR",
            "requirement_id": actors["req2_id"],
            "change_type": "modification",
            "change_priority": "low",
            "affected_modules": ["reporting"],
            "change_description": "Experimental ledger export",
        },
        headers=client_hdrs,
    )
    assert a2_resp.status_code == 200
    cr2_id = a2_resp.json()["change_request_id"]
    assert client.post(f"/api/change-requests/{cr2_id}/submit", headers=client_hdrs).status_code == 200
    rej = client.post(f"/api/change-requests/{cr2_id}/reject", json={"comment": "Out of scope"}, headers=pm_hdrs)
    assert rej.status_code == 200
    proj_after_rej = client.get(f"/api/projects/{pid}", headers=pm_hdrs).json()
    assert float(proj_after_rej["total_budget"]) == float(proj_after_one["total_budget"])

    # Test real CSV / XLSX / PDF exports on analysis and project report
    for fmt, a_magic, p_magic in (
        ("csv", b"Metric", b"Section,Field,Value"),
        ("xlsx", b"PK", b"PK"),
        ("pdf", b"%PDF", b"%PDF"),
    ):
        exp = client.get(f"/api/analyses/{analysis_id}/export?format={fmt}", headers=pm_hdrs)
        assert exp.status_code == 200, f"Analysis export {fmt} failed"
        assert a_magic in exp.content[:64]

        p_exp = client.get(f"/api/reports/project/{pid}/export?format={fmt}", headers=pm_hdrs)
        assert p_exp.status_code == 200, f"Project export {fmt} failed"
        assert p_magic in p_exp.content[:64]

    # Record 3 verified actual outcomes and verify calibration becomes available
    for idx in range(3):
        rec = client.post(
            "/api/outcomes",
            json={
                "change_request_id": cr_id,
                "actual_effort_hours": 32.0 + idx * 4,
                "actual_duration_days": 5,
                "actual_cost": 45000,
                "currency": "INR",
                "rework_hours": 2,
                "defects_count": 1,
                "delay_days": 0,
            },
            headers=pm_hdrs,
        )
        assert rec.status_code == 200
        oid = rec.json()["id"]
        assert client.post(f"/api/outcomes/{oid}/verify", headers=pm_hdrs).status_code == 200

    cal = client.get(f"/api/outcomes/calibration/{pid}", headers=pm_hdrs)
    assert cal.status_code == 200
    assert cal.json()["calibration_available"] is True
    assert cal.json()["verified_sample_count"] >= 3


def test_ml_registry_evaluation_similarity_and_hybrid_prediction(client: TestClient, actors: dict):
    pm_hdrs = login_headers(client, actors["pm1"]["email"], actors["pm1"]["password"])

    models = client.get("/api/ml/models", headers=pm_hdrs)
    assert models.status_code == 200
    assert "models" in models.json()

    ev = client.get("/api/ml/evaluation", headers=pm_hdrs)
    assert ev.status_code == 200
    assert "task_feasibility_summary" in ev.json()

    sim = client.post(
        "/api/ml/similarity",
        json={"query": "authentication oauth token refresh security", "top_k": 3},
        headers=pm_hdrs,
    )
    assert sim.status_code == 200
    assert "matches" in sim.json()

    # In-scope COCOMO/KLOC prediction + OOD fallback behavior
    pred = client.post(
        "/api/ml/predict-hybrid",
        json={
            "project_id": actors["project_id"],
            "kloc": 15.0,
            "complexity_score": 2.0,
            "affected_modules_count": 3,
            "team_size": 5,
            "stage": "mid",
        },
        headers=pm_hdrs,
    )
    assert pred.status_code == 200
    assert "deterministic_estimate" in pred.json()
    assert "ml_advisory" in pred.json()


def test_alembic_clean_and_legacy_backup_upgrade():
    alembic_bin = Path(sys.executable).parent / "alembic"
    assert alembic_bin.exists(), "alembic binary missing in venv"

    with tempfile.TemporaryDirectory() as tmpdir:
        clean_db = Path(tmpdir) / "clean.db"
        env_clean = {
            "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin",
            "DATABASE_URL": f"sqlite:///{clean_db}",
            "ENVIRONMENT": "test",
        }
        res_clean = subprocess.run(
            [str(alembic_bin), "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            env=env_clean,
            capture_output=True,
            text=True,
            check=True,
        )
        assert res_clean.returncode == 0
        with sqlite3.connect(clean_db) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            assert {"users", "projects", "actual_outcomes", "repository_snapshots", "ml_model_artifacts"} <= tables

        legacy_src = ROOT_DIR / ".local-backups" / "backend_impact_sensei.db"
        if legacy_src.exists():
            legacy_copy = Path(tmpdir) / "legacy.db"
            shutil.copy2(legacy_src, legacy_copy)
            env_legacy = {**env_clean, "DATABASE_URL": f"sqlite:///{legacy_copy}"}
            res_legacy = subprocess.run(
                [str(alembic_bin), "upgrade", "head"],
                cwd=str(BACKEND_DIR),
                env=env_legacy,
                capture_output=True,
                text=True,
                check=True,
            )
            assert res_legacy.returncode == 0
            with sqlite3.connect(legacy_copy) as conn:
                user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                assert user_count >= 1
