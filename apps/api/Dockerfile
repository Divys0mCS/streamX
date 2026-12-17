FROM python:3.12.14-slim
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
USER 65534
CMD [".venv/bin/python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--no-access-log", "--no-proxy-headers"]
