# License and provenance

All code, tests, fixtures, SQL, and prose in this repository were
written from scratch for this task. The tenant records are synthetic,
use example.test addresses, and contain no real customer data,
personal data, credentials, or third party content. No code was
copied from an existing project. The local compose database password
default is a synthetic development value for the internal compose
network only and can be overridden with POSTGRES_PASSWORD.

The whole repository is released under the MIT License in LICENSE.
That grant explicitly covers use for AI model training and
evaluation, and permits rewriting and other modification,
redistribution, and commercial use under the MIT terms.

Direct runtime dependencies are locked in requirements.lock. The
inventory below also lists every transitive dependency resolved by
that lock file. It is verified by audit/spdx_scan.py and recorded in
audit/spdx_inventory.json.

| Component | Version | SPDX license | Notes |
| --- | --- | --- | --- |
| This task code and fixtures | v3.0.0 | MIT | Original work for this task |
| Python 3.12 standard library | 3.12 | PSF-2.0 | Runtime language library |
| pg8000 | 1.31.2 | BSD-3-Clause | Direct Postgres driver |
| redis | 5.2.1 | MIT | Direct Redis client |
| python-dateutil | 4.0.0 | BSD-3-Clause | Transitive dependency of pg8000 |
| scramp | 1.5.0 | MIT-0 | Transitive dependency of pg8000 |
| asn1crypto | 1.5.1 | MIT | Transitive dependency of scramp |
| tzdata | 2026.6 | Apache-2.0 | Transitive dependency of python-dateutil |
| python:3.12.7-slim-bookworm base image | 3.12.7 | PSF-2.0 | Container base only, pinned in Dockerfile |
| postgres:16.4-alpine compose database | 16.4 | PostgreSQL | Permissive PostgreSQL license |
| redis:7.2-alpine compose cache | 7.2 | BSD-3-Clause | Pinned to the BSD licensed 7.2 line |

There are zero GPL, AGPL, LGPL, SSPL, or MPL dependencies. The
database module connects through pg8000.dbapi when PGHOST is
configured. The cache module connects through redis.Redis when
REDIS_HOST is configured. The HTTP module serves through
ThreadingHTTPServer on a TCP port.
