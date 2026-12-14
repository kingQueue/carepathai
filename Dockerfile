# syntax=docker/dockerfile:1

# Match the runtime's Python/ABI exactly. Build tools and pip never reach the
# final image. Chainguard's development variant supplies pip and a shell only
# for this stage.
FROM cgr.dev/chainguard/python:latest-dev@sha256:770967807b8a7425e6e5eddd9ba71209adb4daa43ce42cdc3da798c5fe38e220 AS builder

USER root

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt ./
# sqlite-vec does not publish a musllinux wheel, while the SqliteSaver used by
# this application does not import that optional extension. Install the saver
# without that unused transitive binary dependency.
RUN grep -v '^langgraph-checkpoint-sqlite' requirements.txt > requirements-container.txt \
    && python -m pip install --no-cache-dir --target=/opt/python -r requirements-container.txt \
    && python -m pip install --no-cache-dir --target=/opt/python aiosqlite \
    && python -m pip install --no-cache-dir --target=/opt/checkpoint-sqlite --no-deps 'langgraph-checkpoint-sqlite>=3,<4' \
    && PYTHONPATH=/opt/checkpoint-sqlite:/opt/python python -c 'from langgraph.checkpoint.sqlite import SqliteSaver; assert SqliteSaver'
COPY . .
RUN PYTHONPATH=/opt/python python manage.py collectstatic --noinput

# Minimal Wolfi runtime: non-root by default, with no shell or package manager.
FROM cgr.dev/chainguard/python:latest@sha256:e2b394f10b8db6a3c7952c75d9aea097e8137db4c3fe21441e5c51ac015db02c AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/checkpoint-sqlite:/opt/python \
    CAREPATH_RUNTIME_DIR=/tmp \
    PORT=8080 \
    DJANGO_DEBUG=false

WORKDIR /app
COPY --from=builder --chown=65532:65532 /opt/python /opt/python
COPY --from=builder --chown=65532:65532 /opt/checkpoint-sqlite /opt/checkpoint-sqlite
COPY --from=builder --chown=65532:65532 /app /app

USER 65532
EXPOSE 8080

# This module runs migrations and replaces itself with Gunicorn without a shell.
CMD ["-m", "carepath.container_entrypoint"]
