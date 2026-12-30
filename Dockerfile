FROM python:3.12.7-slim-bookworm
WORKDIR /app
COPY workspace/verify-tenant-migration/ /app/
COPY instruction.md /app/instruction.md
RUN useradd --create-home solver && chown -R solver /app
USER solver
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python3", "-c", "import migrate; print('migrate module ready')"]
