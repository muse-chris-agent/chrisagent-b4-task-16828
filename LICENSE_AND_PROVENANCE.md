# License and provenance

All code, tests, fixtures, SQL, and prose in this repository were
written from scratch for this task. The tenant records are synthetic,
use example.test addresses, and contain no real customer data, personal
data, credentials, or third party content. No code was copied from an
existing project. The SCRAM client in the database adapter is checked
against the published RFC 7677 test vector in the service tests.

The whole repository is released under the MIT License in LICENSE. That
grant explicitly covers use for AI model training and evaluation, and
permits rewriting and other modification, redistribution, and commercial
use under the MIT terms.

Dependency inventory, verified by audit/spdx_scan.py:

| Component | SPDX license | Notes |
| --- | --- | --- |
| This task code and fixtures | MIT | Original work for this task |
| Python 3.12 standard library | PSF-2.0 | Only runtime used, no third party packages |
| python:3.12.7-slim-bookworm base image | PSF-2.0 | Container base only, pinned in Dockerfile |
| postgres:16-alpine compose database | PostgreSQL | Permissive PostgreSQL license |
| redis:7.2-alpine compose cache | BSD-3-Clause | Pinned to the BSD licensed 7.2 line |
| SQLite through the sqlite3 module | blessing | Public domain dedication |

There are zero GPL, AGPL, LGPL, SSPL, or MPL dependencies. The Postgres
client is a standard library implementation of the wire protocol with
SCRAM-SHA-256 and MD5 authentication, so no database driver package is
needed. There are no runtime dependencies to install, and the
environment reproduces offline.
