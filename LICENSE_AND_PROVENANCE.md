# License and provenance

All code, tests, fixtures, and prose in this repository were written from
scratch for this task. The tenant records are synthetic, use example.test
addresses, and contain no real customer data, personal data, credentials, or
third party content. No code was copied from an existing project.

The whole repository is released under the MIT License in LICENSE. That grant
explicitly covers use for AI model training and evaluation, and permits
rewriting and other modification, redistribution, and commercial use under
the MIT terms.

Dependency inventory, verified by audit/spdx_scan.py:

| Component | SPDX license | Notes |
| --- | --- | --- |
| This task code and fixtures | MIT | Original work for this task |
| Python 3.12 standard library | PSF-2.0 | Only runtime used, no third party packages |
| python:3.12.7-slim-bookworm base image | PSF-2.0 | Container base only, pinned in Dockerfile |

There are zero GPL, AGPL, LGPL, or MPL dependencies. There are no runtime
dependencies to install, so the environment reproduces offline.
