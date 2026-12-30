"""Runtime configuration for the tenant service.

Configuration comes from an explicit mapping so tests and the offline
verifier never depend on process state. ``from_environ`` is the one
place that reads the process environment, and only the CLI and API
entry points call it. The migration core receives plain values such as
``now`` and never reads configuration directly.
"""

import os
from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse


def _int_value(env, name, default):
    raw = env.get(name, "")
    if raw == "":
        return default
    return int(raw)


def _bool_value(env, name, default):
    raw = env.get(name, "")
    if raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class ServiceConfig:
    database_url: str = field(default="", repr=False)
    redis_url: str = field(default="", repr=False)
    pg_host: str = ""
    pg_port: int = 5432
    pg_database: str = "tenants"
    pg_user: str = "tenant_app"
    pg_password: str = field(default="", repr=False)
    redis_host: str = ""
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str = field(default="", repr=False)
    api_host: str = "0.0.0.0"
    api_port: int = 8080
    default_region: str = "eu-west"
    batch_size: int = 250
    dual_write_enabled: bool = True
    cutover_open: bool = False
    cache_ttl_seconds: int = 3600
    require_live_infra: bool = False

    def __post_init__(self):
        if self.batch_size <= 0:
            raise ValueError("batch_size must be positive")
        if not 1 <= int(self.pg_port) <= 65535:
            raise ValueError("pg_port out of range")
        if not 1 <= int(self.redis_port) <= 65535:
            raise ValueError("redis_port out of range")
        if not 0 <= int(self.api_port) <= 65535:
            raise ValueError("api_port out of range")
        if self.cache_ttl_seconds <= 0:
            raise ValueError("cache_ttl_seconds must be positive")
        self.pg_port = int(self.pg_port)
        self.redis_port = int(self.redis_port)
        self.redis_db = int(self.redis_db)
        self.api_port = int(self.api_port)
        self.batch_size = int(self.batch_size)
        self.cache_ttl_seconds = int(self.cache_ttl_seconds)

    @classmethod
    def from_environ(cls, environ=None):
        env = os.environ if environ is None else environ
        return cls(
            database_url=env.get("TENANT_DATABASE_URL", ""),
            redis_url=env.get("TENANT_REDIS_URL", ""),
            pg_host=env.get("PGHOST", ""),
            pg_port=_int_value(env, "PGPORT", cls.pg_port),
            pg_database=env.get("PGDATABASE", cls.pg_database),
            pg_user=env.get("PGUSER", cls.pg_user),
            pg_password=env.get("PGPASSWORD", ""),
            redis_host=env.get("REDIS_HOST", ""),
            redis_port=_int_value(env, "REDIS_PORT", cls.redis_port),
            redis_db=_int_value(env, "REDIS_DB", cls.redis_db),
            redis_password=env.get("REDIS_PASSWORD", ""),
            api_host=env.get("API_HOST", cls.api_host),
            api_port=_int_value(env, "API_PORT", cls.api_port),
            default_region=env.get("TENANT_DEFAULT_REGION",
                                   cls.default_region),
            batch_size=_int_value(env, "TENANT_BATCH_SIZE", cls.batch_size),
            dual_write_enabled=_bool_value(env, "TENANT_DUAL_WRITE", True),
            cutover_open=_bool_value(env, "TENANT_CUTOVER_OPEN", False),
            cache_ttl_seconds=_int_value(env, "CACHE_TTL_SECONDS",
                                         cls.cache_ttl_seconds),
            require_live_infra=_bool_value(env, "REQUIRE_LIVE_INFRA", False),
        )

    def postgres_parts(self):
        """Return pg8000 connection parts, or None when not configured."""
        if self.pg_host:
            return {
                "host": self.pg_host,
                "port": self.pg_port,
                "user": self.pg_user,
                "password": self.pg_password,
                "database": self.pg_database,
            }
        url = self.database_url
        if not url.startswith(("postgres://", "postgresql://")):
            return None
        parsed = urlparse(url)
        return {
            "host": parsed.hostname or "localhost",
            "port": parsed.port or 5432,
            "user": unquote(parsed.username or "tenant_app"),
            "password": unquote(parsed.password or ""),
            "database": (parsed.path or "/tenants").lstrip("/") or "tenants",
        }

    def redis_parts(self):
        """Return redis-py connection parts, or None when not configured."""
        if self.redis_host:
            return {
                "host": self.redis_host,
                "port": self.redis_port,
                "db": self.redis_db,
                "password": self.redis_password or None,
            }
        url = self.redis_url
        if not url.startswith(("redis://", "rediss://")):
            return None
        parsed = urlparse(url)
        db_text = (parsed.path or "/0").lstrip("/")
        return {
            "host": parsed.hostname or "localhost",
            "port": parsed.port or 6379,
            "db": int(db_text) if db_text else 0,
            "password": unquote(parsed.password) if parsed.password else None,
        }

    @property
    def database_configured(self):
        return self.postgres_parts() is not None

    @property
    def cache_configured(self):
        return self.redis_parts() is not None

    def describe(self):
        pg = self.postgres_parts()
        cache = self.redis_parts()
        return {
            "backend": "postgres" if pg else "memory",
            "database_configured": pg is not None,
            "database_host": pg["host"] if pg else None,
            "database_name": pg["database"] if pg else None,
            "cache_configured": cache is not None,
            "cache_host": cache["host"] if cache else None,
            "api_host": self.api_host,
            "api_port": self.api_port,
            "default_region": self.default_region,
            "batch_size": self.batch_size,
            "dual_write_enabled": self.dual_write_enabled,
            "cutover_open": self.cutover_open,
            "cache_ttl_seconds": self.cache_ttl_seconds,
            "require_live_infra": self.require_live_infra,
        }
