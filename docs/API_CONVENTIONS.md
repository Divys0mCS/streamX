# API conventions

P1.1 implements GET /health, /api/v1/health and /api/v1/metadata. Use
/docs and /openapi.json for the FastAPI contract. Health checks service
availability. PostgreSQL readiness will accompany a database dependency.

Responses use JSON. Errors include error.code, error.message and
error.request_id. The service assigns a fresh X-Request-ID and logs method,
status and identifier. Browser origins must be explicit loopback origins.
The diagnostics page calls FastAPI from the Next.js server with a
three-second deadline, validates the reply and displays the request ID.
Configuration stays server-side. Avoid exposing credentials or raw
exception details. See API_SPECIFICATION.md for planned resource contracts.
