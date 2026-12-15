FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=0
RUN --mount=type=cache,id=uv-cache,target=/root/.cache/uv \
    --mount=type=bind,source=requirements.txt,target=requirements.txt \
    uv venv /app/.venv && \
    uv pip install --python /app/.venv -r requirements.txt

FROM python:3.13-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PORT=8080
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# SQLite lives on Zeabur's mounted /data volume.  Create it before switching
# to the unprivileged runtime user so Alembic and the app can write stock.db.
RUN addgroup --system app && adduser --system --ingroup app app && \
    mkdir -p /data && chown app:app /data
USER app
EXPOSE 8080
# Apply pending DB migrations before starting the app, so schema stays in sync
# with the models on every deploy. Uses DATABASE_URL from the environment.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
