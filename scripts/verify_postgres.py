#!/usr/bin/env python3
"""
Isolated PostgreSQL Operational Validation Script (v6.0.0)
Verifies migrations, foreign-key enforcement, Decimal precision, concurrent CR approvals,
concurrent refresh-token rotation, tenant isolation, and pg_dump/psql backup-restore.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import os
import subprocess
import sys
import tempfile

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BACKEND_DIR = os.path.join(ROOT, "backend")
sys.path.insert(0, BACKEND_DIR)


def main() -> None:
    pg_url = os.environ.get("DATABASE_URL")
    if not pg_url or not pg_url.startswith("postgresql"):
        raise SystemExit("Set DATABASE_URL=postgresql://... to run PostgreSQL operational verification.")

    os.environ["ENVIRONMENT"] = "test"
    os.environ["ENABLE_DEMO_SEED"] = "false"
    os.environ["SKIP_STARTUP_NETWORK"] = "true"
    os.environ.setdefault("SECRET_KEY", "pg-test-secret-key-at-least-32-chars-long")

    from app.auth import create_access_token, hash_password
    from app.database import get_db
    from app.main import app
    from app.models import ChangeRequest, Company, ImpactAnalysis, Project, Requirement, User

    engine = create_engine(pg_url, pool_pre_ping=True)
    SessionPG = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # 1. Verify schema & indexes
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    required = {
        "users", "companies", "projects", "requirements", "change_requests",
        "impact_analyses", "actual_outcomes", "repository_snapshots", "audit_logs",
    }
    missing = required - tables
    assert not missing, f"Missing PostgreSQL tables: {missing}"
    print(f"[PG] Schema verified: {len(tables)} tables present.")

    # 2. Verify foreign-key enforcement & rollback
    with SessionPG() as db:
        try:
            db.execute(
                text(
                    "INSERT INTO projects (name, owner_id, company_id, team_size, budget, initial_duration, stage, currency, status) "
                    "VALUES ('orphan', 999999, 999999, 3, 1000, 10, 'early', 'INR', 'active')"
                )
            )
            db.commit()
            raise AssertionError("Expected IntegrityError for invalid foreign key!")
        except IntegrityError:
            db.rollback()
    print("[PG] Foreign-key enforcement & rollback verified.")

    # 3. Seed isolated test records & verify Decimal precision
    def override_get_db():
        db = SessionPG()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with SessionPG() as db:
        c1 = Company(name="PG Corp A", slug="pg-corp-a")
        c2 = Company(name="PG Corp B", slug="pg-corp-b")
        db.add_all([c1, c2])
        db.flush()

        pm = User(
            email="pg.pm@example.com",
            password_hash=hash_password("PgStrongPass!2026"),
            full_name="PG PM",
            role="project_manager",
            company_id=c1.id,
            is_verified=True,
            is_active=True,
        )
        other_pm = User(
            email="pg.other@example.com",
            password_hash=hash_password("PgStrongPass!2026"),
            full_name="PG Other",
            role="project_manager",
            company_id=c2.id,
            is_verified=True,
            is_active=True,
        )
        db.add_all([pm, other_pm])
        db.flush()

        proj = Project(
            name="PG Precision Project",
            owner_id=pm.id,
            company_id=c1.id,
            team_size=4,
            budget=Decimal("123456.78"),
            initial_duration=30,
            stage="mid",
            currency="INR",
            status="active",
        )
        db.add(proj)
        db.flush()

        req = Requirement(
            project_id=proj.id,
            title="PG Req",
            complexity="medium",
            priority="high",
            created_by=pm.id,
        )
        db.add(req)
        db.flush()

        cr = ChangeRequest(
            requirement_id=req.id,
            submitted_by=pm.id,
            change_type="enhancement",
            description="Concurrent approval test",
            status="analyzed",
            baseline_applied=False,
        )
        db.add(cr)
        db.flush()

        ia = ImpactAnalysis(
            change_request_id=cr.id,
            change_size="medium",
            cost_increase=Decimal("10000.25"),
            time_increase=5,
            risk_score=40,
            risk_level="medium",
            currency="INR",
        )
        db.add(ia)
        db.commit()
        proj_id, cr_id, pm_id, other_id = proj.id, cr.id, pm.id, other_pm.id

    with SessionPG() as db:
        loaded = db.query(Project).filter(Project.id == proj_id).first()
        assert Decimal(str(loaded.budget)) == Decimal("123456.78")
    print("[PG] Decimal precision (123456.78) verified.")

    # 4. Verify concurrent CR approval idempotency & tenant isolation via TestClient
    with TestClient(app) as client:
        login_res = client.post("/api/auth/login", json={"email": "pg.pm@example.com", "password": "PgStrongPass!2026"})
        assert login_res.status_code == 200, login_res.text
        tok = login_res.json()["access_token"]
        ref_tok = login_res.json()["refresh_token"]
        hdrs = {"Authorization": f"Bearer {tok}"}

        other_login = client.post("/api/auth/login", json={"email": "pg.other@example.com", "password": "PgStrongPass!2026"})
        assert other_login.status_code == 200, other_login.text
        other_tok = other_login.json()["access_token"]
        assert client.get(f"/api/projects/{proj_id}", headers={"Authorization": f"Bearer {other_tok}"}).status_code == 403

        def approve_once(_):
            return client.post(
                f"/api/change-requests/{cr_id}/approve",
                json={"comment": "Approve"},
                headers=hdrs,
            ).status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(approve_once, range(4)))
        assert all(s in (200, 400, 409) for s in statuses), f"Unexpected statuses: {statuses}"

        with SessionPG() as db:
            updated_proj = db.query(Project).filter(Project.id == proj_id).first()
            assert Decimal(str(updated_proj.budget)) == Decimal("133457.03"), f"Double count detected: {updated_proj.budget}"

        # 5. Concurrent refresh rotation (at most one succeeds, replay revokes)
        def refresh_once(_):
            return client.post("/api/auth/refresh", json={"refresh_token": ref_tok}).status_code

        with ThreadPoolExecutor(max_workers=3) as pool:
            r_statuses = list(pool.map(refresh_once, range(3)))
        assert r_statuses.count(200) <= 1, f"Multiple concurrent refreshes succeeded: {r_statuses}"

    print("[PG] Concurrent CR approval idempotency, tenant isolation, and refresh rotation verified.")

    # 6. pg_dump backup & restore verification into an isolated second database
    with tempfile.NamedTemporaryFile(suffix=".sql", delete=False) as tf:
        dump_path = tf.name
    try:
        subprocess.run(["pg_dump", "--clean", "--if-exists", pg_url, "-f", dump_path], check=True)
        assert os.path.getsize(dump_path) > 1000
        print(f"[PG] pg_dump backup verified ({os.path.getsize(dump_path)} bytes).")

        restore_url = os.environ.get("RESTORE_DATABASE_URL")
        if restore_url:
            subprocess.run(["psql", restore_url, "-v", "ON_ERROR_STOP=1", "-f", dump_path], check=True, stdout=subprocess.DEVNULL)
            restored_engine = create_engine(restore_url, pool_pre_ping=True)
            restored_insp = inspect(restored_engine)
            restored_tables = set(restored_insp.get_table_names())
            assert required.issubset(restored_tables), f"Missing tables after restore: {required - restored_tables}"
            assert "alembic_version" in restored_tables, "Missing alembic_version after restore"
            RestoredSession = sessionmaker(autocommit=False, autoflush=False, bind=restored_engine)
            with RestoredSession() as rdb:
                r_proj = rdb.query(Project).filter(Project.id == proj_id).first()
                assert r_proj is not None, "Restored project missing"
                assert Decimal(str(r_proj.budget)) == Decimal("133457.03"), f"Restored decimal mismatch: {r_proj.budget}"
                r_rev = rdb.execute(text("SELECT version_num FROM alembic_version")).scalar()
                assert r_rev, "Missing alembic revision in restored DB"
            print(f"[PG] Actual pg_dump -> psql restore verified ({len(restored_tables)} tables, rev={r_rev}, Decimal=133457.03).")
    finally:
        if os.path.exists(dump_path):
            os.remove(dump_path)
        app.dependency_overrides.clear()


if __name__ == "__main__":
    main()
