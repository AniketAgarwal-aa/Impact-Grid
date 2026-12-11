"""Pytest fixtures with isolated temporary SQLite DB and explicit multi-tenant actors."""

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_TEST_DB_FILE = tempfile.NamedTemporaryFile(prefix="impact_grid_pytest_", suffix=".db", delete=False)
_TEST_DB_PATH = _TEST_DB_FILE.name
_TEST_DB_FILE.close()

os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH}"
os.environ["ENABLE_DEMO_SEED"] = "false"
os.environ["SKIP_STARTUP_NETWORK"] = "true"
os.environ["SECRET_KEY"] = "pytest-deterministic-secret-key-at-least-32-chars"
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

from app.auth import hash_password  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Company, Project, ProjectAssignment, Requirement, User  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _setup_test_db():
    init_db()
    yield
    Path(_TEST_DB_PATH).unlink(missing_ok=True)


@pytest.fixture(scope="session")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def actors():
    db = SessionLocal()
    try:
        c1 = Company(name="Acme Corp", slug="acme-corp", is_active=True)
        c2 = Company(name="Globex Inc", slug="globex-inc", is_active=True)
        db.add_all([c1, c2])
        db.flush()

        pw = hash_password("StrongPass!2026")
        admin = User(
            email="admin@acme.example.com",
            password_hash=pw,
            full_name="Test Admin",
            role="admin",
            company_id=c1.id,
            is_active=True,
            is_verified=True,
        )
        pm1 = User(
            email="pm1@acme.example.com",
            password_hash=pw,
            full_name="Acme PM",
            role="project_manager",
            company_id=c1.id,
            is_active=True,
            is_verified=True,
        )
        pm2 = User(
            email="pm2@globex.example.com",
            password_hash=pw,
            full_name="Globex PM",
            role="project_manager",
            company_id=c2.id,
            is_active=True,
            is_verified=True,
        )
        client_assigned = User(
            email="client_a@acme.example.com",
            password_hash=pw,
            full_name="Assigned Client",
            role="client",
            company_id=c1.id,
            is_active=True,
            is_verified=True,
        )
        client_unassigned = User(
            email="client_b@globex.example.com",
            password_hash=pw,
            full_name="Other Client",
            role="client",
            company_id=c2.id,
            is_active=True,
            is_verified=True,
        )
        db.add_all([admin, pm1, pm2, client_assigned, client_unassigned])
        db.flush()

        project = Project(
            name="Acme Core Platform",
            description="Core billing and auth platform",
            company_id=c1.id,
            owner_id=pm1.id,
            team_size=6,
            budget=600000,
            initial_duration=45,
            stage="mid",
            currency="INR",
            status="active",
        )
        db.add(project)
        db.flush()

        db.add(
            ProjectAssignment(
                project_id=project.id,
                user_id=client_assigned.id,
                role="contributor",
            )
        )
        req1 = Requirement(
            project_id=project.id,
            title="Authentication Service",
            description="JWT + TOTP auth",
            complexity="high",
            priority="high",
        )
        req2 = Requirement(
            project_id=project.id,
            title="Billing Ledger",
            description="Invoice and tax engine",
            complexity="medium",
            priority="medium",
        )
        db.add_all([req1, req2])
        db.commit()

        return {
            "company1_id": c1.id,
            "company2_id": c2.id,
            "admin": {"id": admin.id, "email": admin.email, "password": "StrongPass!2026"},
            "pm1": {"id": pm1.id, "email": pm1.email, "password": "StrongPass!2026"},
            "pm2": {"id": pm2.id, "email": pm2.email, "password": "StrongPass!2026"},
            "client_a": {"id": client_assigned.id, "email": client_assigned.email, "password": "StrongPass!2026"},
            "client_b": {"id": client_unassigned.id, "email": client_unassigned.email, "password": "StrongPass!2026"},
            "project_id": project.id,
            "req1_id": req1.id,
            "req2_id": req2.id,
        }
    finally:
        db.close()


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}
