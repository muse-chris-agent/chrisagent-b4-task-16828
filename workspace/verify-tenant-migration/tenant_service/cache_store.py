"""Redis cache for migrated tenant records.

When REDIS_HOST or a tenant Redis URL is configured, operations use a
real redis.Redis TCP client: ping for health, setex with a TTL for
tenant payloads, get for reads, delete for eviction, and sadd for the
tenant index. Each live operation closes its client in a finally
block. When no Redis host is configured, the same interface is backed
by process memory so offline contract checks can exercise the service
layer. A payload that is already cached byte for byte is not written
again.
"""

import json
import time
from contextlib import contextmanager

import redis

from .config import ServiceConfig
from .errors import PersistenceError


class TenantCache:
    """Cache migrated tenant JSON under tenant keys with an index set."""

    key_prefix = "tenant:"
    index_key = "tenants:index"

    def __init__(self, config=None, client_factory=None):
        self.config = config or ServiceConfig()
        self._client_factory = client_factory
        self._memory = {}
        self._memory_index = set()
        self.write_count = 0

    @property
    def configured(self):
        return self.config.redis_parts() is not None

    def describe(self):
        parts = self.config.redis_parts()
        if parts is None:
            return {"configured": False, "driver": "redis",
                    "backend": "memory"}
        return {
            "configured": True,
            "driver": "redis",
            "backend": "redis",
            "host": parts["host"],
            "port": parts["port"],
            "db": parts["db"],
            "ttl_seconds": self.config.cache_ttl_seconds,
        }

    def key_for(self, tenant_id):
        return self.key_prefix + str(tenant_id).strip().lower()

    def _client(self):
        parts = self.config.redis_parts()
        if parts is None:
            raise PersistenceError("redis is not configured")
        if self._client_factory is not None:
            return self._client_factory(parts)
        return redis.Redis(
            host=parts["host"],
            port=parts["port"],
            db=parts["db"],
            password=parts["password"],
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=0,
        )

    @contextmanager
    def connection(self):
        client = self._client()
        try:
            yield client
        finally:
            client.close()

    def _live(self, operation, func):
        try:
            with self.connection() as client:
                return func(client)
        except PersistenceError:
            raise
        except Exception as exc:
            raise PersistenceError(
                "redis {} failed: {}".format(operation, exc))

    def ping(self):
        if not self.configured:
            return True
        return bool(self._live("ping", lambda client: client.ping()))

    def put_tenant(self, record, ttl_seconds=None):
        rid = str(record["id"]).strip().lower()
        key = self.key_for(rid)
        payload = json.dumps(record, sort_keys=True, separators=(",", ":"))
        ttl = int(ttl_seconds or self.config.cache_ttl_seconds)
        if self.configured:
            def write(client):
                existing = client.get(key)
                changed = existing != payload
                if changed:
                    client.setex(key, ttl, payload)
                    self.write_count += 1
                if not client.sismember(self.index_key, rid):
                    client.sadd(self.index_key, rid)
                return changed
            return self._live("tenant write", write)
        current = self._memory.get(key)
        changed = current is None or current[0] != payload
        if changed:
            self._memory[key] = (payload, time.monotonic() + ttl)
            self.write_count += 1
        self._memory_index.add(rid)
        return changed

    def get_tenant(self, tenant_id):
        rid = str(tenant_id).strip().lower()
        key = self.key_for(rid)
        if self.configured:
            payload = self._live(
                "tenant read", lambda client: client.get(key))
            return json.loads(payload) if payload else None
        current = self._memory.get(key)
        if current is None:
            return None
        payload, expires_at = current
        if expires_at <= time.monotonic():
            self._memory.pop(key, None)
            self._memory_index.discard(rid)
            return None
        return json.loads(payload)

    def delete_tenant(self, tenant_id):
        rid = str(tenant_id).strip().lower()
        key = self.key_for(rid)
        if self.configured:
            def remove(client):
                removed = client.delete(key)
                client.srem(self.index_key, rid)
                return int(removed)
            return self._live("tenant delete", remove)
        removed = 1 if self._memory.pop(key, None) is not None else 0
        self._memory_index.discard(rid)
        return removed

    def index_ids(self):
        if self.configured:
            members = self._live(
                "index read",
                lambda client: client.smembers(self.index_key))
            return sorted(str(item) for item in members)
        return sorted(self._memory_index)

    def ttl(self, tenant_id):
        rid = str(tenant_id).strip().lower()
        key = self.key_for(rid)
        if self.configured:
            return int(self._live(
                "ttl read", lambda client: client.ttl(key)))
        current = self._memory.get(key)
        if current is None:
            return -2
        remaining = int(current[1] - time.monotonic())
        return remaining if remaining > 0 else -2

    def close(self):
        """Live clients are closed per operation; memory state is kept."""
        return None
