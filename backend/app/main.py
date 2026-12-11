"""
Impact Grid - FastAPI Application (v6.0.0)
Three-tier: Admin | Project Manager | Client
"""

import asyncio
import ipaddress
import logging
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from .core.config import get_settings
from .database import SessionLocal, init_db
from .dependencies import require_pm_or_admin
from .models import AuditLog, ExchangeRate, IpWhitelist, SystemSetting, User
from .real_ip import get_client_ip
from .routers import (
    admin,
    analysis,
    analytics,
    assistant,
    auth,
    change_requests,
    comments,
    companies,
    digital_twin,
    ml,
    notifications,
    outcomes,
    project_management,
    projects,
    repo_intel,
    reports,
    requirements,
    scenarios,
    scheduled_reports,
    sprints,
    templates,
    tfa,
    webhooks,
    websocket,
)

logger = logging.getLogger(__name__)


async def _background_currency_refresh() -> None:
    db = SessionLocal()
    try:
        from .currency import refresh_rates_in_db
        from .services.coordination import release_job_lock, try_acquire_job_lock

        if not try_acquire_job_lock(db, "currency_refresh", lease_seconds=120, min_interval_seconds=300):
            return
        try:
            await refresh_rates_in_db(db)
            release_job_lock(db, "currency_refresh", status="ok")
        except Exception as exc:
            release_job_lock(db, "currency_refresh", status="error", error=str(exc))
            raise
    except Exception as exc:
        logger.warning("Background currency refresh skipped: %s", exc)
    finally:
        db.close()


def _cleanup_audit_logs() -> None:
    db = SessionLocal()
    try:
        from .services.coordination import release_job_lock, try_acquire_job_lock

        if not try_acquire_job_lock(db, "cleanup_audit_logs", lease_seconds=300, min_interval_seconds=3600):
            return
        try:
            cutoff = datetime.utcnow() - timedelta(days=90)
            db.query(AuditLog).filter(AuditLog.created_at < cutoff).delete()
            db.commit()
            release_job_lock(db, "cleanup_audit_logs", status="ok")
        except Exception as exc:
            db.rollback()
            release_job_lock(db, "cleanup_audit_logs", status="error", error=str(exc))
            raise
    except Exception as exc:
        logger.warning("Audit log cleanup error: %s", exc)
        db.rollback()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.validate_production_security()
    init_db()

    scheduler = None
    currency_task = None
    if not settings.is_test:
        if not settings.SKIP_STARTUP_NETWORK:
            currency_task = asyncio.create_task(_background_currency_refresh())
        scheduler = AsyncIOScheduler()
        scheduler.add_job(_cleanup_audit_logs, "cron", hour=2, minute=0)
        scheduler.start()

    try:
        yield
    finally:
        if currency_task and not currency_task.done():
            currency_task.cancel()
        if scheduler:
            scheduler.shutdown(wait=False)


settings = get_settings()
app = FastAPI(
    title="Impact Grid API",
    description="Enterprise Software Change Impact, Graph Propagation & ML Estimation Platform — v6.0.0",
    version="6.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
    expose_headers=["Content-Disposition"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    if get_settings().is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    if isinstance(exc, StarletteHTTPException):
        return await http_exception_handler(request, exc)
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})


@app.middleware("http")
async def ip_whitelisting_middleware(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)

    client_ip = get_client_ip(request)
    if client_ip in ("127.0.0.1", "::1", "localhost", "testclient"):
        return await call_next(request)

    db = SessionLocal()
    try:
        whitelists = db.query(IpWhitelist).all()
        if not whitelists:
            return await call_next(request)
        try:
            client_ip_obj = ipaddress.ip_address(client_ip)
        except ValueError:
            return JSONResponse(status_code=403, content={"detail": "IP address not allowed."})

        for w in whitelists:
            try:
                if client_ip_obj in ipaddress.ip_network(w.ip_range, strict=False):
                    return await call_next(request)
            except ValueError:
                continue
        return JSONResponse(status_code=403, content={"detail": "IP address not allowed."})
    finally:
        db.close()


rate_limits: dict[str, list[float]] = defaultdict(list)


@app.middleware("http")
async def rate_limiting_middleware(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    cfg = get_settings()
    if cfg.is_test:
        return await call_next(request)

    client_ip = get_client_ip(request)
    now = time.time()
    recent = [ts for ts in rate_limits[client_ip] if now - ts < 60]
    if len(recent) >= cfg.RATE_LIMIT_PER_MINUTE:
        rate_limits[client_ip] = recent
        return JSONResponse(status_code=429, content={"detail": "Too Many Requests"})
    recent.append(now)
    rate_limits[client_ip] = recent
    if len(rate_limits) > 5000:
        stale_keys = [k for k, v in rate_limits.items() if not v or (now - v[-1]) > 120][:1000]
        for k in stale_keys:
            rate_limits.pop(k, None)
    return await call_next(request)


# Routers
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(companies.router)
app.include_router(projects.router)
app.include_router(requirements.router)
app.include_router(change_requests.router)
app.include_router(analysis.router)
app.include_router(scenarios.router)
app.include_router(comments.router)
app.include_router(reports.router)
app.include_router(notifications.router)
app.include_router(templates.router)
app.include_router(tfa.router)
app.include_router(analytics.router)
app.include_router(webhooks.router)
app.include_router(websocket.router)
app.include_router(project_management.router)
app.include_router(scheduled_reports.router)
app.include_router(sprints.router)
app.include_router(outcomes.router)
app.include_router(repo_intel.router)
app.include_router(ml.router)
app.include_router(digital_twin.router)
app.include_router(assistant.router)


@app.get("/")
async def root():
    return {
        "app": "Impact Grid",
        "version": "6.0.0",
        "status": "running",
        "roles": ["admin", "project_manager", "client"],
    }


@app.get("/api/health")
@app.get("/health")
async def health_check():
    return {"status": "healthy", "app": "Impact Grid", "version": "6.0.0"}


@app.get("/api/ready")
async def readiness_check():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected", "version": "6.0.0"}
    except Exception as exc:
        return JSONResponse(status_code=503, content={"status": "not_ready", "error": str(exc)})
    finally:
        db.close()


@app.get("/api/settings/public")
async def public_settings():
    db = SessionLocal()
    try:
        defaults = {
            "app.name": "Impact Grid",
            "app.version": "6.0.0",
            "app.tagline": "Quantify Change Before You Commit",
            "currency.default": "INR",
            "currency.exchange_rate_usd_to_inr": "83.5",
        }
        keys = list(defaults.keys())
        rows = db.query(SystemSetting).filter(SystemSetting.key.in_(keys)).all()
        result = {**defaults, **{s.key: s.value for s in rows if s.value is not None}}
        rates = db.query(ExchangeRate).filter(ExchangeRate.from_currency == "USD").all()
        result["exchange_rates"] = {r.to_currency: float(r.rate) for r in rates}
        return result
    finally:
        db.close()


@app.post("/api/currency/refresh")
async def refresh_currency(current_user: User = Depends(require_pm_or_admin)):
    from .currency import refresh_rates_in_db

    db = SessionLocal()
    try:
        success = await refresh_rates_in_db(db)
        return {
            "success": success,
            "message": "Rates refreshed" if success else "Using fallback rates",
        }
    finally:
        db.close()
