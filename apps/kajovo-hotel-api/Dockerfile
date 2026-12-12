FROM python:3.11.11-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install --yes --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    mcp==1.30.0 \
    sse-starlette==2.3.6 \
    starlette==0.46.2 \
    httpx==0.28.1 \
    cryptography==43.0.3 \
    fastapi==0.115.14 \
    "uvicorn[standard]==0.34.3" \
    sqlalchemy==2.0.44 \
    alembic==1.17.1 \
    pydantic-settings==2.11.0 \
    python-multipart==0.0.20 \
    "psycopg[binary]==3.2.13" \
    pypdf==5.9.0 \
    reportlab==4.5.1 \
    pycountry==24.6.1 \
    pywebpush==2.3.0 \
    firebase-admin==7.7.0 \
    pillow==11.3.0


COPY apps/kajovo-hotel-api/app /app/app
COPY apps/kajovo-hotel-api/alembic /app/alembic
COPY apps/kajovo-hotel-api/alembic.ini /app/alembic.ini
COPY android/release /app/android/release

RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app

USER appuser

COPY kajovo-governance.json /kajovo-governance.json

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["sh", "-c", "if [ \"${KAJOVO_API_SKIP_MIGRATIONS:-0}\" != \"1\" ]; then alembic upgrade head; fi; uvicorn app.main:app --no-access-log --host 0.0.0.0 --port 8000"]
