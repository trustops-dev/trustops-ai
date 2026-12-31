# TrustOps AI FastAPI Modular Monolith & Migration Runner Image
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

RUN pip install --no-cache-dir "uv==0.13.0" \
    && useradd --create-home --uid 10001 trustops

WORKDIR /app

COPY pyproject.toml uv.lock .python-version ./
COPY packages ./packages
COPY apps/api ./apps/api
COPY apps/procurement-agent/pyproject.toml ./apps/procurement-agent/pyproject.toml
COPY apps/procurement-agent/src ./apps/procurement-agent/src
COPY apps/rag-assistant/pyproject.toml ./apps/rag-assistant/pyproject.toml
COPY apps/rag-assistant/src ./apps/rag-assistant/src
COPY migrations ./migrations
COPY scripts/apply_migrations.py ./scripts/apply_migrations.py

RUN uv sync --frozen --package trustops-api --no-dev --no-editable \
    && chown -R trustops:trustops /app

USER trustops

EXPOSE 8000

CMD ["uv", "run", "--no-sync", "uvicorn", "trustops_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
