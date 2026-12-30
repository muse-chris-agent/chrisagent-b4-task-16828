FROM python:3.12.7-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY workspace/verify-tenant-migration/ ./
COPY db/init/ ./db/init/
COPY fixtures/ ./fixtures/
COPY instruction.md ./instruction.md
RUN useradd --create-home solver && chown -R solver /app
USER solver
CMD ["python3", "-B", "migrate.py", "stack-check"]
