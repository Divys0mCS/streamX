FROM python:3.12.14-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=build_ca_bundle \
    if [ -s /run/secrets/build_ca_bundle ]; then \
      export SSL_CERT_FILE=/run/secrets/build_ca_bundle; \
    fi; \
    uv sync --locked --no-dev --system-certs
COPY app ./app
COPY alembic.ini ./alembic.ini
COPY migrations ./migrations
RUN chmod 0644 pyproject.toml uv.lock alembic.ini && chmod -R a+rX app migrations
FROM runtime AS worker
RUN --mount=type=secret,id=build_ca_bundle,mode=0444 \
    set -eu; \
    find /etc/apt -type f \( -name '*.list' -o -name '*.sources' \) \
      -exec sed -i 's|http://deb.debian.org|https://deb.debian.org|g' {} +; \
    set --; \
    if [ -s /run/secrets/build_ca_bundle ]; then \
      set -- -o Acquire::https::CAInfo=/run/secrets/build_ca_bundle; \
    fi; \
    apt-get "$@" update; \
    apt-get "$@" install -y --no-install-recommends ffmpeg; \
    rm -rf /var/lib/apt/lists/*
USER 65534
CMD [".venv/bin/python", "-m", "app.jobs.worker"]

FROM worker AS live
USER root
RUN --mount=type=secret,id=build_ca_bundle,mode=0444 \
    set -eu; \
    set --; \
    if [ -s /run/secrets/build_ca_bundle ]; then \
      set -- -o Acquire::https::CAInfo=/run/secrets/build_ca_bundle; \
    fi; \
    apt-get "$@" update; \
    apt-get "$@" install -y --no-install-recommends nginx libnginx-mod-rtmp; \
    rm -rf /var/lib/apt/lists/*
USER 65534
CMD [".venv/bin/python", "-m", "app.live.worker"]

FROM runtime AS api
USER 65534
CMD [".venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log", "--no-proxy-headers", "--ws-max-size", "4096", "--ws-max-queue", "4"]
