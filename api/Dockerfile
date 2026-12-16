# One image serves both the API and the outbox worker; compose picks which by
# the command it gives. Build context is the repository root, because the worker
# package lives outside api/.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential curl \
 && rm -rf /var/lib/apt/lists/*

COPY api/pyproject.toml ./
COPY api/src ./src
COPY api/alembic ./alembic
COPY api/alembic.ini ./
RUN pip install --no-cache-dir -e .

COPY worker/pyproject.toml /worker/
COPY worker/src /worker/src
RUN pip install --no-cache-dir -e /worker

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "zds.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--loop", "uvloop", "--http", "httptools"]
