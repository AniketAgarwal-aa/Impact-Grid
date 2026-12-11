"""
Impact Grid - Database Configuration & Safe Schema Initialization
Supports SQLite (dev/test) and PostgreSQL (production).
"""

import json
import os
from datetime import datetime

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import declarative_base, sessionmaker

from .core.config import get_settings

_settings = get_settings()
_raw = (os.getenv("DATABASE_URL") or _settings.DATABASE_URL).strip().strip('"')

# Render/Heroku often provide postgres:// ; SQLAlchemy 2 expects postgresql://
if _raw.startswith("postgres://"):
    _raw = _raw.replace("postgres://", "postgresql://", 1)

DATABASE_URL = _raw

connect_args: dict = {}
if DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}
elif DATABASE_URL.startswith("postgresql"):
    if "localhost" not in DATABASE_URL and "127.0.0.1" not in DATABASE_URL:
        connect_args = {"sslmode": "require"}

try:
    engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
    with engine.connect():
        pass
except Exception as exc:
    if _settings.is_production:
        raise RuntimeError(f"Production database connection failed: {exc}") from exc
    print(f"[WARN] Database connection failed ({exc}); falling back to local SQLite.")
    DATABASE_URL = f"sqlite:///{(_settings.DATABASE_URL if _settings.DATABASE_URL.startswith('sqlite') else './impact_sensei.db')}"
    if DATABASE_URL.startswith("sqlite:///sqlite:///"):
        DATABASE_URL = DATABASE_URL.replace("sqlite:///sqlite:///", "sqlite:///", 1)
    connect_args = {"check_same_thread": False}
    engine = create_engine(DATABASE_URL, connect_args=connect_args)

if DATABASE_URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DEFAULT_SETTINGS = [
    ("app.name", "Impact Grid", "string", "Application name", "general"),
    ("app.version", "6.0.0", "string", "Application version", "general"),
    ("app.tagline", "Quantify Change Before You Commit", "string", "Application tagline", "general"),
    ("auth.session_timeout_minutes", "1440", "number", "Session timeout in minutes", "auth"),
    ("auth.max_login_attempts", "5", "number", "Max failed login attempts", "auth"),
    ("auth.require_email_verification", "true", "boolean", "Require email verification on signup", "auth"),
    ("currency.default", "INR", "string", "Default display currency", "currency"),
    ("currency.exchange_rate_usd_to_inr", "83.5", "number", "USD to INR exchange rate", "currency"),
    ("exchange_rate_api_url", "https://api.exchangerate-api.com/v4/latest/USD", "string", "Live exchange rate API URL", "currency"),
    ("smtp_host", "", "string", "SMTP server hostname", "email"),
    ("smtp_port", "587", "number", "SMTP port", "email"),
    ("smtp_user", "", "string", "SMTP username", "email"),
    ("smtp_password", "", "string", "SMTP password (encrypted)", "email"),
    ("from_email", "onboarding@resend.dev", "string", "Sender email address", "email"),
]


def ensure_additive_schema(bind_engine=None) -> None:
    """Safely add missing v6 columns on legacy pre-Alembic databases without dropping data."""
    target = bind_engine or engine
    insp = inspect(target)
    existing_tables = set(insp.get_table_names())

    additive_columns = {
        "users": [("client_id", "VARCHAR(20)"), ("original_email", "VARCHAR(255)")],
        "requirement_dependencies": [
            ("weight", "NUMERIC(6, 4) DEFAULT 1.0"),
            ("confidence", "NUMERIC(5, 4) DEFAULT 1.0"),
            ("source", "VARCHAR(50) DEFAULT 'manual'"),
            ("evidence", "TEXT"),
        ],
        "change_requests": [
            ("baseline_applied", "BOOLEAN DEFAULT 0"),
            ("baseline_applied_at", "DATETIME"),
        ],
        "impact_analyses": [
            ("effort_unit", "VARCHAR(32) DEFAULT 'person_days'"),
            ("is_legacy_estimate", "BOOLEAN DEFAULT 0"),
            ("engine_metadata", "TEXT"),
        ],
        "scenarios": [
            ("simulation_params", "TEXT"),
            ("simulation_result", "TEXT"),
        ],
        "webhook_configs": [("created_by", "INTEGER")],
    }

    def _apply(conn: Connection) -> None:
        if DATABASE_URL.startswith("postgresql") and "user_sessions" in existing_tables:
            try:
                conn.execute(text("ALTER TABLE user_sessions ALTER COLUMN token TYPE TEXT"))
            except Exception:
                pass
        for table_name, cols in additive_columns.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in insp.get_columns(table_name)}
            for col_name, col_def in cols:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}"))

    if isinstance(target, Connection):
        _apply(target)
    else:
        with target.begin() as conn:
            _apply(conn)


def init_db(seed_demo: bool | None = None) -> None:
    """Initialize database schema, essential defaults, and optional isolated demo seed."""
    from . import models  # noqa: F401
    from .models import ExchangeRate, SystemSetting, Template

    Base.metadata.create_all(bind=engine)
    ensure_additive_schema(engine)

    settings = get_settings()
    should_seed = settings.demo_seed_enabled if seed_demo is None else seed_demo

    db = SessionLocal()
    try:
        for key, value, type_, desc, cat in DEFAULT_SETTINGS:
            existing = db.query(SystemSetting).filter(SystemSetting.key == key).first()
            if not existing:
                db.add(
                    SystemSetting(
                        key=key, value=value, type=type_, description=desc, category=cat
                    )
                )
            elif key == "app.version" and existing.value != "6.0.0":
                existing.value = "6.0.0"
                existing.updated_at = datetime.utcnow()
            elif key == "app.name" and existing.value == "ImpactSensei":
                existing.value = "Impact Grid"
                existing.updated_at = datetime.utcnow()
            elif key == "auth.require_email_verification" and existing.value != "true":
                existing.value = "true"
                existing.updated_at = datetime.utcnow()

        fallback_rates = [
            ("USD", "INR", 83.5),
            ("USD", "EUR", 0.92),
            ("USD", "GBP", 0.79),
            ("USD", "CAD", 1.35),
            ("USD", "AUD", 1.52),
            ("USD", "SGD", 1.34),
            ("USD", "JPY", 150.2),
            ("USD", "USD", 1.0),
        ]
        for fc, tc, rate in fallback_rates:
            existing = (
                db.query(ExchangeRate)
                .filter(ExchangeRate.from_currency == fc, ExchangeRate.to_currency == tc)
                .first()
            )
            if not existing:
                db.add(ExchangeRate(from_currency=fc, to_currency=tc, rate=rate))

        prebuilt_templates = [
            {
                "name": "Standard Software Requirement",
                "description": "Standard template for new requirements",
                "category": "requirement",
                "content": {
                    "title": "New Requirement",
                    "description": "A detailed description of the requirement.",
                    "priority": "medium",
                    "effort_hours": 16,
                },
                "variables": ["title", "description", "effort_hours"],
                "is_public": True,
            },
            {
                "name": "API Route Change Request",
                "description": "Template for submitting changes to an existing API route",
                "category": "change_request",
                "content": {
                    "title": "Change API endpoint {endpoint_name}",
                    "reason": "Optimize database queries and response payload",
                    "impact": "Requires frontend updates and database migrations",
                    "risk_level": "medium",
                },
                "variables": ["endpoint_name"],
                "is_public": True,
            },
            {
                "name": "Standard Web Project",
                "description": "Standard starting template for new projects",
                "category": "project",
                "content": {
                    "name": "Web Project",
                    "description": "A standard web application project setup.",
                    "status": "planning",
                    "budget": 50000,
                },
                "variables": ["name", "description", "budget"],
                "is_public": True,
            },
        ]
        for pt in prebuilt_templates:
            if not db.query(Template).filter(Template.name == pt["name"]).first():
                db.add(
                    Template(
                        name=pt["name"],
                        description=pt["description"],
                        category=pt["category"],
                        content=json.dumps(pt["content"]),
                        variables=json.dumps(pt["variables"]),
                        is_public=pt["is_public"],
                    )
                )

        db.commit()

        if should_seed:
            seed_demo_data(db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def seed_demo_data(db) -> None:
    """Idempotent demo dataset for development and isolated demo environments ONLY."""
    from .auth import hash_password
    from .models import (
        ChangeRequest,
        Company,
        Project,
        ProjectAssignment,
        ProjectClient,
        Requirement,
        RequirementDependency,
        User,
    )

    demo_company = db.query(Company).filter(Company.slug == "impact-demo").first()
    if not demo_company:
        demo_company = Company(
            name="Impact Grid Demo Corp",
            slug="impact-demo",
            subscription_tier="enterprise",
            max_projects=50,
            max_users=200,
            is_active=True,
        )
        db.add(demo_company)
        db.commit()
        db.refresh(demo_company)

    def ensure_user(email: str, full_name: str, role: str, password: str, company_id: int | None = None, client_id: str | None = None):
        u = db.query(User).filter(User.email == email).first()
        if not u:
            u = User(
                email=email,
                original_email=email,
                password_hash=hash_password(password),
                full_name=full_name,
                role=role,
                company_id=company_id,
                client_id=client_id,
                is_active=True,
                is_verified=True,
            )
            db.add(u)
            db.commit()
            db.refresh(u)
        return u

    ensure_user("admin1@impactstudio.com", "Admin One", "admin", "password", None)
    pm_user = ensure_user("pm@impactgrid.com", "Sarah Johnson", "project_manager", "password123", demo_company.id)
    client_user = ensure_user("client@impactgrid.com", "Michael Chen", "client", "password123", demo_company.id, "CLT-1001")
    indian_pm = ensure_user("rahul@impactgrid.com", "Rahul Sharma", "project_manager", "password123", demo_company.id)
    indian_client = ensure_user("priya@impactgrid.com", "Priya Patel", "client", "password123", demo_company.id, "CLT-1002")

    def ensure_assignment(project_id: int, user_id: int, role: str):
        exists = db.query(ProjectAssignment).filter(
            ProjectAssignment.project_id == project_id, ProjectAssignment.user_id == user_id
        ).first()
        if not exists:
            db.add(ProjectAssignment(project_id=project_id, user_id=user_id, role=role))
            db.commit()

    p1 = db.query(Project).filter(Project.name == "E-Commerce Platform Redesign").first()
    if not p1:
        p1 = Project(
            name="E-Commerce Platform Redesign",
            description="Complete redesign of the e-commerce platform with modern UI/UX",
            budget=250000.00,
            cost_per_day=round(250000.00 / 90, 2),
            initial_duration=90,
            team_size=6,
            stage="mid",
            currency="USD",
            owner_id=pm_user.id,
            company_id=demo_company.id,
        )
        db.add(p1)
        db.commit()
        db.refresh(p1)

    ensure_assignment(p1.id, pm_user.id, "lead")
    ensure_assignment(p1.id, client_user.id, "client")

    req_auth = db.query(Requirement).filter(Requirement.project_id == p1.id, Requirement.title == "Authentication System").first()
    if not req_auth:
        req_auth = Requirement(
            project_id=p1.id,
            title="Authentication System",
            description="Core authentication and session management",
            complexity="high",
            priority="high",
            category="security",
            estimated_hours=120,
            created_by=pm_user.id,
        )
        db.add(req_auth)
        db.commit()
        db.refresh(req_auth)

    req_checkout = db.query(Requirement).filter(Requirement.project_id == p1.id, Requirement.title == "Checkout & Payments").first()
    if not req_checkout:
        req_checkout = Requirement(
            project_id=p1.id,
            title="Checkout & Payments",
            description="Order checkout flow and payment gateway integration",
            complexity="high",
            priority="critical",
            category="payment",
            estimated_hours=160,
            created_by=pm_user.id,
        )
        db.add(req_checkout)
        db.commit()
        db.refresh(req_checkout)

    if not db.query(RequirementDependency).filter(
        RequirementDependency.requirement_id == req_checkout.id,
        RequirementDependency.depends_on_id == req_auth.id,
    ).first():
        db.add(
            RequirementDependency(
                requirement_id=req_checkout.id,
                depends_on_id=req_auth.id,
                dependency_type="requires",
                weight=0.85,
                confidence=0.95,
                source="manual",
                evidence=json.dumps({"note": "Authenticated session required before payment capture"}),
            )
        )
        db.commit()

    cr1_desc = "Implement MFA using TOTP for enhanced security"
    if not db.query(ChangeRequest).filter(ChangeRequest.description == cr1_desc).first():
        db.add(
            ChangeRequest(
                requirement_id=req_auth.id,
                change_type="addition",
                priority="high",
                complexity="medium",
                affected_modules=json.dumps(["authentication", "security", "api"]),
                description=cr1_desc,
                status="submitted",
                submitted_by=client_user.id,
                submitted_at=datetime.utcnow(),
            )
        )
        db.commit()

    p2 = db.query(Project).filter(Project.name == "UPI Gateway Integration").first()
    if not p2:
        p2 = Project(
            name="UPI Gateway Integration",
            description="Integrating UPI gateway for real-time payments",
            budget=850000.00,
            cost_per_day=round(850000.00 / 120, 2),
            initial_duration=120,
            team_size=8,
            stage="early",
            currency="INR",
            owner_id=indian_pm.id,
            company_id=demo_company.id,
        )
        db.add(p2)
        db.commit()
        db.refresh(p2)

    ensure_assignment(p2.id, indian_pm.id, "lead")
    ensure_assignment(p2.id, indian_client.id, "client")
    if not db.query(ProjectClient).filter(ProjectClient.project_id == p2.id, ProjectClient.client_id == indian_client.id).first():
        db.add(ProjectClient(project_id=p2.id, client_id=indian_client.id, linked_by=indian_pm.id))
        db.commit()

    upi_reqs = [
        ("Payment Processor Module", "Core payment processing logic for UPI", "payment", [
            ("Add support for multiple UPI apps (GPay, PhonePe, Paytm)", "addition", "high", "high", "submitted", ["payment", "api"]),
        ]),
        ("Fraud Detection System", "Real-time fraud detection for UPI transactions", "analytics", [
            ("Integrate ML-based fraud detection model for anomaly scoring", "addition", "critical", "very_high", "submitted", ["analytics", "payment", "backend"]),
            ("Add rule-based velocity checks (10 transactions/hour limit)", "modification", "high", "medium", "approved", ["backend", "database"]),
        ]),
        ("Multi-Bank Connectivity", "Connect with Indian banks via NPCI APIs", "integration", [
            ("Add SBI, HDFC, ICICI bank API connectors via NPCI", "addition", "high", "high", "submitted", ["integration", "api", "security"]),
        ]),
    ]
    for title, desc, cat, crs in upi_reqs:
        req = db.query(Requirement).filter(Requirement.project_id == p2.id, Requirement.title == title).first()
        if not req:
            req = Requirement(
                project_id=p2.id,
                title=title,
                description=desc,
                complexity="high",
                priority="high",
                category=cat,
                estimated_hours=140,
                created_by=indian_pm.id,
            )
            db.add(req)
            db.commit()
            db.refresh(req)
        for cr_desc, ct, prio, comp, st, mods in crs:
            if not db.query(ChangeRequest).filter(ChangeRequest.description == cr_desc).first():
                db.add(
                    ChangeRequest(
                        requirement_id=req.id,
                        change_type=ct,
                        priority=prio,
                        complexity=comp,
                        affected_modules=json.dumps(mods),
                        description=cr_desc,
                        status=st,
                        submitted_by=indian_client.id,
                        submitted_at=datetime.utcnow(),
                    )
                )
        db.commit()
