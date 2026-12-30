"""Runtime configuration for the tenant service.

Configuration comes from an explicit mapping so tests and the offline
verifier never depend on process state. ``from_environ`` is the one place
that reads the process environment, and only the CLI and API entry points
call it. The migration core receives plain values such as ``now``.
"""

import os
from dataclasses import dataclass


@dataclass
class ServiceConfig:
    database_url: str = "sqlite:///:memory:"
    redis_url: str = ""
    default_region: str = "eu-west"
    batch_size: int = 250
    dual_write_enabled: bool = True
    cutover_open: bool = False

    @classmethod
    def from_environ(cls, environ=None):
        env = os.environ if environ is None else environ
        return cls(
            database_url=env.get("TENANT_DATABASE_URL", cls.database_url),
            redis_url=env.get("TENANT_REDIS_URL", ""),
            default_region=env.get("TENANT_DEFAULT_REGION", cls.default_region),
            batch_size=int(env.get("TENANT_BATCH_SIZE", "250")),
            dual_write_enabled=env.get("TENANT_DUAL_WRITE", "1") == "1",
            cutover_open=env.get("TENANT_CUTOVER_OPEN", "0") == "1",
        )

    def postgres_parts(self):
        """Split a postgres URL into connection parts without a driver."""
        url = self.database_url
        if not url.startswith(("postgres://", "postgresql://")):
            return None
        rest = url.split("://", 1)[1]
        credentials, _, hostpart = rest.rpartition("@")
        user, _, password = credentials.partition(":")
        hostport, _, database = hostpart.partition("/")
        host, _, port = hostport.partition(":")
        return {
            "host": host or "localhost",
            "port": int(port) if port else 5432,
            "user": user or "tenant_app",
            "password": password,
            "database": database or "tenants",
        }

    def sqlite_path(self):
        url = self.database_url
        if url.startswith("sqlite:///"):
            return url[len("sqlite:///"):] or ":memory:"
        if url == "sqlite:///:memory:":
            return ":memory:"
        return None

    def describe(self):
        parts = self.postgres_parts()
        backend = "postgres" if parts else "sqlite"
        return {
            "backend": backend,
            "default_region": self.default_region,
            "batch_size": self.batch_size,
            "dual_write_enabled": self.dual_write_enabled,
            "cutover_open": self.cutover_open,
            "cache_configured": bool(self.redis_url),
        }
