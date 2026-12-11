"""Centralized, validated application configuration for Impact Grid."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


def _find_env_file() -> str | None:
    for candidate in (BACKEND_DIR / ".env", ROOT_DIR / ".env"):
        if candidate.exists():
            return str(candidate)
    return None


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Impact Grid"
    APP_VERSION: str = "6.0.0"
    ENVIRONMENT: str = Field(default="development")

    # Database
    DATABASE_URL: str = Field(default=f"sqlite:///{(BACKEND_DIR / 'impact_sensei.db').as_posix()}")

    # Auth & Encryption
    SECRET_KEY: str = Field(default="impact-grid-local-dev-secret-key-do-not-use-in-prod-64chars")
    ENCRYPTION_KEY: str = Field(default="")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    SESSION_TIMEOUT_MINUTES: int = 1440

    # CORS & Frontend
    FRONTEND_URL: str = "http://localhost:8080"
    APP_URL: str = "http://localhost:8080"
    CORS_ORIGINS: str = ""

    # Networking & Proxy Security
    TRUSTED_PROXIES: str = ""
    RATE_LIMIT_PER_MINUTE: int = 120
    OUTBOUND_WEBHOOK_ALLOW_HTTP: bool = False
    OUTBOUND_WEBHOOK_ALLOW_PRIVATE_IPS: bool = False
    SKIP_STARTUP_NETWORK: bool = False

    # Email / Resend
    RESEND_API_KEY: str = ""
    FROM_EMAIL: str = "onboarding@resend.dev"

    # Demo Seeding (never enabled silently in production)
    ENABLE_DEMO_SEED: bool | None = None

    # GitHub optional token for repo intelligence
    GITHUB_TOKEN: str = ""
    ENABLE_LOCAL_REPO_SCAN: bool = False

    @field_validator("ENVIRONMENT")
    @classmethod
    def normalize_env(cls, v: str) -> str:
        val = (v or "development").strip().lower()
        aliases = {"dev": "development", "prod": "production"}
        return aliases.get(val, val)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def is_test(self) -> bool:
        return self.ENVIRONMENT == "test"

    @property
    def demo_seed_enabled(self) -> bool:
        if self.ENABLE_DEMO_SEED is not None:
            return self.ENABLE_DEMO_SEED
        return self.ENVIRONMENT in ("development", "test")

    @property
    def cors_origins_list(self) -> List[str]:
        origins: list[str] = []
        if self.CORS_ORIGINS:
            origins.extend([o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()])
        if self.FRONTEND_URL:
            fe = self.FRONTEND_URL.strip().rstrip("/")
            if fe and fe not in origins:
                origins.append(fe)
        if not self.is_production:
            for dev_origin in (
                "http://localhost:8080",
                "http://127.0.0.1:8080",
                "http://localhost:5173",
                "http://127.0.0.1:5173",
            ):
                if dev_origin not in origins:
                    origins.append(dev_origin)
        return origins

    @property
    def trusted_proxies_list(self) -> List[str]:
        return [p.strip() for p in self.TRUSTED_PROXIES.split(",") if p.strip()]

    def validate_production_security(self) -> None:
        if not self.is_production:
            return
        insecure_keys = {
            "",
            "impactsensei-dev-secret-key-change-me",
            "impact-grid-local-dev-secret-key-do-not-use-in-prod-64chars",
            "changeme",
        }
        if self.SECRET_KEY in insecure_keys or len(self.SECRET_KEY) < 32:
            raise RuntimeError(
                "SECRET_KEY must be set to a strong >=32-char secret in production."
            )
        if not self.ENCRYPTION_KEY:
            raise RuntimeError("ENCRYPTION_KEY must be set in production.")
        if not self.cors_origins_list or "*" in self.cors_origins_list:
            raise RuntimeError("Explicit CORS_ORIGINS / FRONTEND_URL required in production.")


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reload_settings() -> Settings:
    get_settings.cache_clear()
    return get_settings()
