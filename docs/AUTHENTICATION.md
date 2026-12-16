# P1.3 accounts and sessions

## Identity and persistence

Migration `0002_identity` adds roles, users and login_sessions after
`0001_catalogue`. It seeds role slugs user and admin, without accounts.

~~~mermaid
erDiagram
    roles ||--o{ users : grants
    users ||--o{ login_sessions : owns
    roles {
        string slug PK
    }
    users {
        uuid id PK
        string email UK
        string display_name
        string password_hash
        string role FK
        string status
        timestamptz last_login_at
        timestamptz created_at
        timestamptz updated_at
    }
    login_sessions {
        uuid id PK
        uuid user_id FK
        bytes token_digest UK
        timestamptz last_active_at
        timestamptz expires_at
        timestamptz revoked_at
        timestamptz created_at
        timestamptz updated_at
    }
~~~

The role FK restricts role deletion. Sessions cascade when a user is
deleted. The API currently provides no account deletion route.
Emails are syntax-validated through email-validator and canonicalized
to lowercase, including the local part, for product identity. A
database unique constraint handles concurrent registration. The API
does not assert control of an email account. Display names are trimmed
and limited to 80 characters. Passwords retain significant whitespace,
accept 12–256 characters at registration, and are never stored in
plaintext.

Argon2id uses 64 MiB of memory, three iterations and two lanes. The
library generates a random salt and encodes parameters with the hash.
A four-slot process semaphore bounds concurrent hashing. Unknown
accounts use a dummy verification. Incorrect, unknown and disabled
accounts return the same response. Duplicate and successful
registrations return the same 202 body. Timing and operator behavior
can still reveal differences. Email verification and account recovery
remain future milestones.

## Sessions and authorization

Successful login generates a new random 256-bit opaque credential.
PostgreSQL retains its SHA-256 digest. The browser holds only the
HttpOnly credential cookie. Absolute lifetime is seven days. A session
becomes idle after 24 hours, with activity writes at most once per
minute per session. Expiry is enforced on lookup. Login can clean up
to 100 expired or idle rows per transaction using SKIP LOCKED.
Revoked unexpired rows remain for subsequent expiry cleanup.
Login invalidates the presented prior credential for the same account.
Logout revokes the current credential, logout-all revokes the user's
credentials across devices, and account disablement blocks validation.
User-row locks serialize login, role changes and session mutations.
The existing SQLAlchemy engine and explicit transaction boundaries
are reused.

Registration always assigns user. Admin-only authorization checks the
server-side role. GET /api/v1/auth/admin-check demonstrates enforcement
without adding catalogue administration. A trusted local database
operator can promote an existing account:

~~~sh
uv run --locked python -m app.auth.admin viewer@example.com admin
~~~

Use user to revoke administrator privileges. Changes revoke all current
sessions. The user signs in again to receive a fresh credential.

## Browser boundary and CSRF

Next.js exposes a closed same-origin /account-api route map. It forwards
cookies, Origin, CSRF and content type to a fixed API origin and relays
Set-Cookie headers. The browser does not access FastAPI directly.
The browser credentials and CSRF values are held in cookies or transient
request state. Passwords are never written to local storage. Protected
data responses are no-store. FastAPI emits safe errors with request IDs.

Before login, GET /api/v1/auth/csrf issues a random ten-minute
HttpOnly pre-auth cookie and returns its matching CSRF token in JSON.
For authenticated sessions it returns an HMAC token derived from the
high-entropy session credential. Mutations require the corresponding
token in X-CSRF-Token and an exact configured Origin. Login and
registration validate pre-auth CSRF unless presented with an active
session, in which case they validate the session-bound token.
Login clears the pre-auth cookie. Logout clears both cookies.
A fresh token is fetched before each UI mutation.

Secure mode defaults to 1 and uses host-only __Host- cookies with
HttpOnly, Secure, SameSite=Lax and Path=/, required by the __Host-
prefix. Local loopback HTTP can explicitly opt into
STREAMX_COOKIE_SECURE=0. The application configuration accepts only
local development/test environments and loopback origins.
Production hosting and proxy TLS configuration require a separate review.

Process-local fixed windows limit requests by operation and observed peer
and additionally by canonical identity on login and registration.
The proxy peer can represent multiple browsers, so those browsers share
the peer allowance. Forwarded IP headers are not used by the limiter.
Counters are capped at 4096 entries and fail closed on saturation until
entries expire. Registration and login have eight requests per account
and 30 per observed peer per minute. Authenticated writes and CSRF
requests have a 30-per-minute peer limit by operation. The proxy and API
cap authentication bodies at 4096 bytes. Limits reset on process restart
and are not coordinated across instances.

Threat model covers ordinary browser cross-origin requests, guessed
credentials, expired or revoked sessions, secrets in response payloads
and privilege assignment from client input. Endpoint tests verify
rejection paths. A trusted local machine, running frontend and database
remain assumptions. HttpOnly limits credential reads by scripts but
scripts executing on the application origin can still issue requests.
Cookies on localhost do not isolate applications by port. Keep unrelated
local applications and untrusted code out of this development setup.

## Reproduction and testing

Start PostgreSQL and run Alembic from apps/api against the development
URL as described in [local development](LOCAL_DEVELOPMENT.md).
Use `uv run --locked alembic upgrade head`, then set
STREAMX_COOKIE_SECURE=0 and STREAMX_ORIGINS to your loopback web origin
for HTTP development. Start `uv run --locked python -m app`. Set
STREAMX_API_URL for the frontend if the API is not at port 8100.
Run `npm run dev` from apps/web. Browse /register, /login, then /profile.
Use a fictional account. PowerShell users can detect Python 3.12
through the launcher or python.exe using the documented fallback.

For automated API tests set STREAMX_TEST_DATABASE_URL to an empty
disposable PostgreSQL database ending in _test. Run `uv run --locked pytest -q`.
The fixture upgrades, downgrades and re-upgrades without using development
data. Auth tests exercise concurrent registration, Argon2id, cookies,
CSRF, rate limits, role changes, independent sessions and invalidation.
Run `apps/api/.venv/bin/python apps/web/tests/auth_browser.py` from
repository root with the API and frontend running. The Windows
interpreter path is `apps\api\.venv\Scripts\python.exe`.

### Checkpoint audit scope

The browser's current-user polling counts as session activity when the
page remains open. The seven-day absolute expiry still applies. Local
development validation covers Secure cookie attributes and HTTPS-style
test-client requests. Hosted TLS and multi-instance rate limiting
require a separate deployment review.

The checkpoint checked PyPI release advisories for all 42 locked registry
releases and ran the official npm audit against the frontend lockfile.
Both reported zero known advisories. This review excludes unpublished
issues, operating systems, container images and native code bundled in
binary wheels. Argon2's Python wrapper and bindings use MIT, and
email-validator 2.3.0 uses the Unlicense.
