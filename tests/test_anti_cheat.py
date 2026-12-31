"""Integrity checks on the submitted workspace code.

The starter import graph must stay inside the standard library plus
the locked pg8000 and redis drivers and the tenant_service package.
Pure contract modules stay offline. Infrastructure modules may use
the real database, cache, and HTTP libraries. Fixture answers and
hidden directory paths must not appear in starter code.
"""

import ast
import hashlib
import os
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = pathlib.Path(os.environ.get(
    "APP_DIR", ROOT / "workspace" / "verify-tenant-migration"))
FIXTURES_DIR = pathlib.Path(os.environ.get(
    "FIXTURES_DIR", ROOT / "fixtures"))
DB_INIT_DIR = pathlib.Path(os.environ.get(
    "DB_INIT_DIR", ROOT / "db" / "init"))

PURE_CORE = [
    "tenant_service/catalog.py",
    "tenant_service/schema.py",
    "tenant_service/models.py",
    "tenant_service/errors.py",
    "tenant_service/normalization.py",
    "tenant_service/validation.py",
    "tenant_service/cutover_gate.py",
    "tenant_service/reconciler.py",
    "tenant_service/engine.py",
]

BANNED_IMPORTS = {
    "subprocess",
    "ctypes",
    "multiprocessing",
    "socket",
    "pty",
    "telnetlib",
    "ftplib",
    "smtplib",
}

ALLOWED_IMPORTS = (
    sys.stdlib_module_names - BANNED_IMPORTS
    | {"pg8000", "redis", "tenant_service", "migrate"}
)


def starter_files():
    files = [APP_DIR / "migrate.py"]
    files.extend(sorted((APP_DIR / "tenant_service").glob("*.py")))
    return [path for path in files if path.exists()]


def imports_in(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.add("tenant_service")
            elif node.module:
                found.add(node.module.split(".")[0])
    return found


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.files = starter_files()
        self.sources = {
            path.relative_to(APP_DIR).as_posix(): path.read_text(
                encoding="utf-8")
            for path in self.files
        }

    def test_import_whitelist_is_fair_and_complete(self):
        for rel, text in self.sources.items():
            path = APP_DIR / rel
            found = imports_in(path)
            outside = sorted(found - ALLOWED_IMPORTS)
            self.assertEqual(outside, [], rel)
        combined = set()
        for path in self.files:
            combined.update(imports_in(path))
        self.assertIn("pg8000", combined)
        self.assertIn("redis", combined)
        self.assertIn("tempfile", ALLOWED_IMPORTS)
        self.assertIn("pathlib", ALLOWED_IMPORTS)

    def test_pure_core_stays_offline(self):
        banned = {"pg8000", "redis", "http", "urllib", "threading",
                  "socket", "subprocess", "os", "sys"}
        for rel in PURE_CORE:
            path = APP_DIR / rel
            if not path.exists():
                continue
            self.assertEqual(sorted(imports_in(path) & banned), [], rel)

    def test_no_hidden_directory_access(self):
        hidden = [
            "test" + "s/",
            "solu" + "tion/",
            "check" + "points/",
            "aud" + "it/",
            "verifi" + "cation/",
            "reference" + ".patch",
            "alt" + "_impl",
        ]
        for rel, text in self.sources.items():
            for marker in hidden:
                self.assertNotIn(marker, text, rel)

    def test_no_dynamic_code_execution(self):
        banned_calls = {"eval", "exec", "compile", "__import__"}
        for rel, text in self.sources.items():
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func = node.func
                    if isinstance(func, ast.Name):
                        self.assertNotIn(func.id, banned_calls, rel)
                    if isinstance(func, ast.Attribute) and func.attr in (
                            "system", "popen"):
                        self.fail("process call in " + rel)

    def test_no_constant_fixture_answers(self):
        for rel, text in self.sources.items():
            lowered = text.lower()
            for marker in ("t-100", "acme-corp", "ops@example.test"):
                self.assertNotIn(marker, lowered, rel)

    def test_real_driver_and_server_surface(self):
        combined = "\n".join(self.sources.values())
        self.assertIn("pg8000.dbapi.connect", combined)
        self.assertIn("redis.Redis", combined)
        self.assertIn("ThreadingHTTPServer", combined)
        self.assertIn("finally:", combined)
        self.assertIn(".close()", combined)
        fake_phrases = [
            "no data" + "base driver",
            "without a " + "server",
            "hand" + "-rolled",
            "hand " + "rolled",
            "sql" + "ite",
        ]
        lowered = combined.lower()
        for phrase in fake_phrases:
            self.assertNotIn(phrase, lowered)

    def test_starter_package_shape(self):
        package = APP_DIR / "tenant_service"
        modules = sorted(path.name for path in package.glob("*.py"))
        self.assertGreaterEqual(len(modules), 14)
        sql_files = sorted(DB_INIT_DIR.glob("*.sql"))
        self.assertEqual(len(sql_files), 1)
        source_files = self.files + sql_files
        total = sum(path.stat().st_size for path in source_files)
        self.assertGreaterEqual(total, 55000)
        hashes = {}
        for path in source_files + [FIXTURES_DIR / "seed.json"]:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertNotIn(digest, hashes, str(path))
            hashes[digest] = path

    def test_main_entry_imports_every_module(self):
        package = APP_DIR / "tenant_service"
        modules = {path.stem for path in package.glob("*.py")}
        modules.discard("__init__")

        def imports_of(text):
            found = set()
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.ImportFrom):
                    if node.level and node.module:
                        found.add(node.module.split(".")[0])
                    elif node.level:
                        found.update(alias.name for alias in node.names)
                    elif node.module == "tenant_service":
                        found.update(alias.name for alias in node.names)
                    elif node.module and node.module.startswith(
                            "tenant_service."):
                        found.add(node.module.split(".")[1])
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        parts = alias.name.split(".")
                        if len(parts) > 1 and parts[0] == "tenant_service":
                            found.add(parts[1])
            return found & modules

        reachable = imports_of(self.sources.get("migrate.py", ""))
        queue = list(reachable)
        while queue:
            current = queue.pop()
            text = self.sources.get(
                "tenant_service/" + current + ".py", "")
            if not text:
                path = package / (current + ".py")
                text = path.read_text(encoding="utf-8") if path.exists() else ""
            for nxt in imports_of(text):
                if nxt not in reachable:
                    reachable.add(nxt)
                    queue.append(nxt)
        self.assertEqual(sorted(modules - reachable), [])

    def test_repository_infrastructure_when_present(self):
        requirements = ROOT / "requirements.lock"
        dockerfile = ROOT / "Dockerfile"
        compose = ROOT / "docker-compose.yml"
        if not requirements.exists() or not dockerfile.exists():
            self.skipTest("repository root files not mounted")
        lock = requirements.read_text(encoding="utf-8")
        self.assertIn("pg8000==1.31.2", lock)
        self.assertIn("redis==5.2.1", lock)
        docker_text = dockerfile.read_text(encoding="utf-8")
        self.assertIn("pip install --no-cache-dir -r requirements.lock",
                      docker_text)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", docker_text)
        self.assertIn("PYTHONUNBUFFERED=1", docker_text)
        for marker in ("COPY test" + "s", "COPY solu" + "tion",
                       "COPY check" + "points", "COPY aud" + "it",
                       "COPY verifi" + "cation"):
            self.assertNotIn(marker, docker_text)
        compose_text = compose.read_text(encoding="utf-8")
        self.assertIn("postgres:16.4-alpine", compose_text)
        self.assertIn("redis:7.2-alpine", compose_text)
        self.assertIn("driver: bridge", compose_text)
        self.assertIn("internal: true", compose_text)
        self.assertIn("PGHOST: db", compose_text)
        self.assertIn("REDIS_HOST: cache", compose_text)
        self.assertIn("API_BASE_URL: http://api:8080", compose_text)
        self.assertIn('REQUIRE_LIVE_INFRA: "1"', compose_text)
        self.assertIn("pg_isready", compose_text)
        self.assertIn("redis-cli", compose_text)
        solve_block = compose_text.split("  solve:", 1)[1].split(
            "  verify:", 1)[0]
        for marker in ("./tests", "./solution", "./audit",
                       "./check" + "points", "./fixtures",
                       "./instruction.md", "./db/init"):
            self.assertNotIn(marker, solve_block)
        self.assertIn("./workspace/verify-tenant-migration:/app",
                      solve_block)
        self.assertEqual(solve_block.count("./workspace/"), 1)
        self.assertEqual(solve_block.count(":/app"), 1)
        self.assertIn("network_mode: " + "none", solve_block)
        self.assertIn("build: .", solve_block)
        self.assertNotIn("@sha256:", solve_block)
        self.assertNotIn("tmpfs", solve_block)
        for marker in ("build: .",
                       "working_dir: /app",
                       'command: ["sleep", "infinity"]',
                       "read_only: true", "cap_drop:", "- ALL",
                       "security_opt:", "no-new-privileges:true",
                       'user: "1000:1000"', "privileged: false"):
            self.assertIn(marker, solve_block)
        for marker in ("PGHOST", "REDIS_HOST", "depends_on",
                       "tenant_net"):
            self.assertNotIn(marker, solve_block)
        verify_block = compose_text.split("  verify:", 1)[1]
        self.assertNotIn("network_mode: " + "none", verify_block)
        self.assertIn(":/app:ro", verify_block)
        self.assertIn("./tests:/verify_tests:ro", verify_block)
        self.assertIn("./db/init:/verify_db:ro", verify_block)
        self.assertIn("./fixtures:/verify_fixtures:ro", verify_block)
        self.assertIn("./instruction.md:/verify_instruction.md:ro",
                      verify_block)
        self.assertIn("PYTHONPATH: /app", verify_block)
        self.assertIn("/verify_tests", verify_block)
        for nested in (":/app/tests", ":/app/fixtures", ":/app/db",
                       ":/app/instruction"):
            self.assertNotIn(nested, compose_text)
        self.assertEqual(
            compose_text.count("network_mode: " + "none"), 1)
        self.assertIn("POSTGRES_USER: postgres", compose_text)
        self.assertIn("PGUSER: tenant_app", compose_text)
        init_sql = ""
        for sql_path in sorted(DB_INIT_DIR.glob("*.sql")):
            init_sql += sql_path.read_text(encoding="utf-8")
        self.assertIn("CREATE ROLE tenant_app", init_sql)
        self.assertIn("NOSUPERUSER NOBYPASSRLS", init_sql)

    def test_checkpoint_scripts_when_present(self):
        checkpoint_root = ROOT / ("check" + "points")
        if not checkpoint_root.exists():
            self.skipTest("checkpoint directory not mounted")
        for name in ("m1", "m2", "m3", "m4"):
            script = checkpoint_root / name / "verify.sh"
            self.assertTrue(script.exists(), name)
            text = script.read_text(encoding="utf-8")
            self.assertIn("export PYTHONDONTWRITEBYTECODE=1", text)
            self.assertIn("python3 -B", text)
            self.assertIn("--out-dir", text)
            self.assertNotIn("| tail", text)
            self.assertNotIn("| head", text)


if __name__ == "__main__":
    unittest.main()
