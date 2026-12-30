"""Database adapter: SQLite locally, Postgres in the compose stack.

No third party driver is used anywhere. Local runs and unit tests use the
standard library sqlite3 module against the same table shape. The compose
stack runs a real Postgres, and this module speaks enough of the Postgres
frontend protocol to connect, authenticate with SCRAM-SHA-256 or MD5, and
run simple queries. That keeps the dependency list empty and permissively
licensed while the container path stays real.

The migration core never imports this module. Only the CLI and API entry
points construct an adapter, from explicit configuration.
"""

import base64
import hashlib
import hmac
import json
import socket
import sqlite3
import struct

from .schema import rls_policy_ddl, v3_table_ddl


class SqliteTenantDb:
    """SQLite backed target table for offline runs."""

    def __init__(self, path=":memory:"):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row

    def init_schema(self):
        self.connection.execute(
            "CREATE TABLE IF NOT EXISTS tenants_v3 ("
            "id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, "
            "display_name TEXT NOT NULL, plan TEXT NOT NULL, "
            "region TEXT NOT NULL, schema_version INTEGER NOT NULL, "
            "seats_used INTEGER NOT NULL, seats_limit INTEGER NOT NULL, "
            "storage_gb REAL NOT NULL, storage_limit_gb INTEGER NOT NULL, "
            "features TEXT NOT NULL, status TEXT NOT NULL, "
            "created_at TEXT NOT NULL, owner_email TEXT NOT NULL, "
            "migration TEXT NOT NULL)")
        self.connection.commit()

    def upsert(self, record):
        core = {k: v for k, v in record.items() if k != "migration"}
        self.connection.execute(
            "INSERT INTO tenants_v3 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET slug=excluded.slug, "
            "display_name=excluded.display_name, plan=excluded.plan, "
            "region=excluded.region, seats_used=excluded.seats_used, "
            "seats_limit=excluded.seats_limit, "
            "storage_gb=excluded.storage_gb, "
            "storage_limit_gb=excluded.storage_limit_gb, "
            "features=excluded.features, status=excluded.status, "
            "created_at=excluded.created_at, "
            "owner_email=excluded.owner_email, "
            "migration=excluded.migration",
            (core["id"], core["slug"], core["display_name"], core["plan"],
             core["region"], core["schema_version"], core["seats_used"],
             core["seats_limit"], core["storage_gb"],
             core["storage_limit_gb"], json.dumps(core["features"]),
             core["status"], core["created_at"], core["owner_email"],
             json.dumps(record["migration"])))
        self.connection.commit()
        return core["id"]

    def get(self, tenant_id):
        row = self.connection.execute(
            "SELECT * FROM tenants_v3 WHERE id = ?",
            (str(tenant_id).strip().lower(),)).fetchone()
        if row is None:
            return None
        record = dict(row)
        record["features"] = json.loads(record["features"])
        record["migration"] = json.loads(record["migration"])
        return record

    def count(self):
        row = self.connection.execute(
            "SELECT COUNT(*) FROM tenants_v3").fetchone()
        return int(row[0])

    def close(self):
        self.connection.close()


def postgres_init_statements():
    """Statements the compose init scripts apply, in order."""
    return [v3_table_ddl(), rls_policy_ddl()]


def scram_client_first(username, client_nonce):
    bare = "n={},r={}".format(username, client_nonce)
    return "n,,{}".format(bare), bare


def scram_client_final(password, client_first_bare, server_first,
                       client_nonce):
    parts = dict(item.split("=", 1) for item in server_first.split(","))
    server_nonce = parts["r"]
    salt = base64.b64decode(parts["s"])
    iterations = int(parts["i"])
    salted = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    final_without_proof = "c={},r={}".format(
        base64.b64encode(b"n,,").decode("ascii"), server_nonce)
    auth_message = "{},{},{}".format(
        client_first_bare, server_first, final_without_proof)
    signature = hmac.new(
        stored_key, auth_message.encode("utf-8"), hashlib.sha256).digest()
    proof = bytes(a ^ b for a, b in zip(client_key, signature))
    return "{},p={}".format(
        final_without_proof, base64.b64encode(proof).decode("ascii"))


class PostgresClient:
    """Minimal Postgres simple query client, standard library only."""

    def __init__(self, host, port, user, password, database, timeout=10):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.timeout = timeout
        self._sock = None
        self._buffer = b""

    def connect(self):
        self._sock = socket.create_connection(
            (self.host, self.port), timeout=self.timeout)
        params = b""
        for key, value in (("user", self.user),
                           ("database", self.database)):
            params += key.encode() + b"\x00" + value.encode() + b"\x00"
        params += b"\x00"
        body = struct.pack("!I", 196608) + params
        self._send_raw(struct.pack("!I", len(body) + 4) + body)
        self._authenticate()
        return self

    def _send_raw(self, data):
        self._sock.sendall(data)

    def _send_message(self, kind, body):
        self._send_raw(kind + struct.pack("!I", len(body) + 4) + body)

    def _read_exact(self, count):
        while len(self._buffer) < count:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("postgres closed the connection")
            self._buffer += chunk
        data, self._buffer = self._buffer[:count], self._buffer[count:]
        return data

    def _read_message(self):
        kind = self._read_exact(1)
        length = struct.unpack("!I", self._read_exact(4))[0]
        return kind, self._read_exact(length - 4)

    def _authenticate(self):
        client_nonce = base64.b64encode(
            hashlib.sha256(self.user.encode()).digest()[:18]).decode()
        client_first, bare = scram_client_first(self.user, client_nonce)
        while True:
            kind, body = self._read_message()
            if kind == b"Z":
                return
            if kind == b"E":
                raise ConnectionError("postgres error: " + body.decode(
                    "utf-8", "replace"))
            if kind != b"R":
                continue
            code = struct.unpack("!I", body[:4])[0]
            if code == 0:
                continue
            if code == 3:
                self._send_message(b"p", self.password.encode() + b"\x00")
            elif code == 5:
                salt = body[4:8]
                stage = hashlib.md5(
                    (self.password + self.user).encode()).hexdigest()
                digest = "md5" + hashlib.md5(
                    stage.encode() + salt).hexdigest()
                self._send_message(b"p", digest.encode() + b"\x00")
            elif code == 10:
                payload = (b"SCRAM-SHA-256\x00"
                           + struct.pack("!I", len(client_first))
                           + client_first.encode())
                self._send_message(b"p", payload)
            elif code == 11:
                server_first = body[4:].decode("utf-8")
                final = scram_client_final(
                    self.password, bare, server_first, client_nonce)
                self._send_message(b"p", final.encode())
            elif code == 12:
                continue
            else:
                raise ConnectionError(
                    "unsupported postgres auth method {}".format(code))

    def query(self, sql):
        self._send_message(b"Q", sql.encode("utf-8") + b"\x00")
        rows = []
        columns = []
        while True:
            kind, body = self._read_message()
            if kind == b"T":
                count = struct.unpack("!H", body[:2])[0]
                offset = 2
                columns = []
                for _ in range(count):
                    end = body.index(b"\x00", offset)
                    columns.append(body[offset:end].decode())
                    offset = end + 19
            elif kind == b"D":
                count = struct.unpack("!H", body[:2])[0]
                offset = 2
                values = []
                for _ in range(count):
                    size = struct.unpack("!i", body[offset:offset + 4])[0]
                    offset += 4
                    if size < 0:
                        values.append(None)
                    else:
                        values.append(body[offset:offset + size].decode())
                        offset += size
                rows.append(dict(zip(columns, values)))
            elif kind == b"E":
                raise ConnectionError("postgres error: " + body.decode(
                    "utf-8", "replace"))
            elif kind == b"Z":
                return rows

    def close(self):
        if self._sock is not None:
            try:
                self._send_message(b"X", b"")
            finally:
                self._sock.close()
                self._sock = None
