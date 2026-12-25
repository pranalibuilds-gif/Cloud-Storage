# Cloud Drive MVP

Cloud Drive is a self-hosted file storage application with cookie-based
authentication, file and folder management, sharing, public links, search,
version history, tags, quotas, and activity history.

The backend is an async FastAPI service using PostgreSQL, SQLAlchemy, and Alembic;
file content is stored through an S3-compatible adapter (MinIO locally, or a
service such as Cloudflare R2). The React, TypeScript, and Vite frontend talks to
the API through a same-origin development proxy. The API lifespan also runs
periodic cleanup for expired uploads, old activities, and expired Trash.

## Local setup

1. Copy `.env.example` to `.env` and replace both JWT secret values with independent
   random values of at least 32 characters.
2. Start the local dependencies with `docker compose up -d`.
3. Install backend dependencies and create the virtual environment:

   ```powershell
   uv sync --project backend
   ```

4. Enter the backend directory, apply the schema, and start the API:

   ```powershell
   Set-Location backend
   uv run alembic upgrade head
   uv run uvicorn app.main:app --reload --no-proxy-headers
   ```

5. Check `http://localhost:8000/api/v1/health`. MinIO's API and console are
   available at ports 9000 and 9001; the private development bucket is
   `cloud-drive-dev`.

## Authentication

The auth API is mounted at `/api/v1/auth`. Obtain a CSRF token from
`GET /api/v1/auth/csrf` before sending unsafe requests, then send the readable
`csrf_token` cookie in the `X-CSRF-Token` header with an allowed `Origin`.
Successful registration, login, refresh, and Google sign-in rotate the CSRF cookie;
clients should read its updated value before the next unsafe request.
Configure Google OAuth's client ID, secret, and callback URL in `.env` to enable
`GET /api/v1/auth/google/login` and its callback.

The database URL in `.env` is for running the API on the host. Containers use
their Compose service names for internal connectivity. The local MinIO credentials
are development-only and must not be used in a deployed environment.

## Production deployment

The backend image uses Python 3.12 slim, installs the locked production
dependencies with `uv`, runs as the non-root `appuser`, applies Alembic
migrations at startup, and exposes a database-backed health check at
`/api/v1/health`.

Build and run it with:

```powershell
docker build -t cloud-drive-backend ./backend
docker run --env-file .env -p 8000:8000 cloud-drive-backend
```

Before deploying, configure an environment-specific `.env` (do not commit it)
and ensure the database, object store, and rate-limit store are reachable from
the container. Set `ENVIRONMENT=production`, independent JWT secrets of at least
32 characters, `COOKIE_SECURE=true`, and the appropriate `COOKIE_DOMAIN` and
`CORS_ORIGINS`.

For Cloudflare R2, set:

| Variable | Production value |
| --- | --- |
| `S3_ENDPOINT_URL` | `https://<account-id>.r2.cloudflarestorage.com` |
| `S3_REGION` | `auto` |
| `S3_BUCKET_NAME` | Your R2 bucket name |
| `S3_ACCESS_KEY_ID` | R2 access key ID |
| `S3_SECRET_ACCESS_KEY` | R2 secret access key |
| `COOKIE_DOMAIN` | Shared frontend/API parent domain, e.g. `.example.com` |
| `COOKIE_SECURE` | `true` |
| `CORS_ORIGINS` | JSON array of exact trusted frontend origins |
| `GOOGLE_REDIRECT_URI` | Registered backend callback URL, ending in `/api/v1/auth/google/callback` |

Authentication registration, login, refresh, and public-link password
verification are rate limited. `RATE_LIMIT_*` variables configure the enable
flag and per-endpoint thresholds. The default `memory://` store is suitable for
local development and a single process only; configure `RATE_LIMIT_STORAGE_URI`
with a reachable Redis URL for shared limits across workers or replicas.
`RATE_LIMIT_TRUSTED_PROXIES` accepts a JSON array of trusted proxy IPs/CIDRs.
Forwarded client IPs are considered only when the immediate peer is in this
allowlist; do not trust arbitrary `X-Forwarded-For` values. The provided
Uvicorn commands disable Uvicorn's separate proxy-header rewriting so the
application can apply this allowlist consistently.

All API responses include `X-Content-Type-Options`, `X-Frame-Options`,
`Referrer-Policy`, and `Permissions-Policy`. Authentication responses also use
`Cache-Control: no-store`; unexpected failures return a generic 500 response
while the exception is logged server-side.

## File storage

The file API is mounted at `/api/v1/files`. `POST /init-upload` creates a pending
quota reservation and returns a short-lived presigned PUT URL; upload the exact
declared MIME type and size, then call `POST /{file_id}/complete-upload` to verify
the stored object and activate it. Pending reservations expire after 15 minutes.
`GET /{file_id}/preview` only permits inline previews for PNG, JPEG, WebP, GIF, and
PDF; other types are returned as attachments. `GET /{file_id}/download` always
returns an attachment URL.

For Cloudflare R2, set `S3_ENDPOINT_URL` to the account's R2 S3 endpoint,
`S3_REGION=auto`, and provide the R2 access key, secret, and bucket name. The
development Compose setup uses the same adapter against MinIO.

## Folders, Sharing, and Trash

`GET /api/v1/folders` lists the root; `GET /api/v1/folders/{id}` lists a folder
with root-to-leaf breadcrumbs. Both accept `sort_by=name|created_at|updated_at`
and `sort_order=asc|desc`. Folder and file metadata can be renamed, starred, or
moved with `PATCH`; setting `parent_id` or `folder_id` to `null` moves an item to
the root. Moving a folder into itself or a descendant is rejected.

`DELETE /api/v1/files/{id}` and `DELETE /api/v1/folders/{id}` move active items
to Trash. Folder deletion cascades only to active descendants; restoration
reverses that cascade without restoring descendants that were already trashed.
Restoring an item whose parent is still trashed places it at the root.
`GET /api/v1/trash` lists explicit Trash entries. Delete Forever and Empty Trash
remove stored objects before deleting metadata and associated shares/links; a
storage failure leaves the database rows available for retry. The Phase 4
permission hook now resolves additive Owner/Editor/Viewer roles from direct
shares and inherited folder shares. Editors can modify shared content; Viewers
are read-only. Only owners can manage shares, restore items, or permanently
delete them. Uploads into a shared folder use the folder owner's quota.

Direct shares are managed under `/api/v1/shares`: create or update a share with
`POST`, list a resource's direct shares with `GET ?resource_type=...&resource_id=...`,
revoke with `DELETE /{share_id}`, and list direct shares addressed to the current
user with `GET /shared-with-me`.

Public links are managed under `/api/v1/public-links`. Create a read-only link
for an owned active file or folder, optionally setting a password and expiry;
list and revoke links by resource. The create response includes the public URL
once. Only a token hash is stored, so copy the URL when it is returned; a lost
URL must be replaced with a new link. Visitors can browse a linked folder's
active subtree and download or preview contained files. Password verification
sets a short-lived HttpOnly cookie scoped to that link's public route. Public
folder breadcrumbs are clamped to the shared folder root.

`GET /api/v1/search` searches active files and folders owned by or shared with
the current user. It accepts `q`, `category=image|pdf|video|audio|document|other`,
`starred`, `sort_by=name|updated_at|size_bytes`, `sort_order=asc|desc`, `limit`,
and `offset`. Search wildcard characters are treated literally.

Permanent deletion waits for any pending presigned upload URL to expire; those
deletes return `409` so a still-valid PUT URL cannot create an orphaned object
after its database row has been removed.

## v2 API and client

The v2 backend adds multipart uploads for files above 100 MB, five-version file
history, workspace tags, owner-scoped quota controls, privacy-safe activity logs,
and bounded activity/Trash retention. The React client exposes version history,
tag attachment/filtering, quota and activity views, and multipart upload progress.

The multipart flow is:

`POST /api/v1/files/multipart/init` → presigned
`POST /api/v1/files/multipart/{upload_id}/part-url` → credential-free S3 PUT parts
→ `POST /api/v1/files/multipart/{upload_id}/complete` or `/abort`.

Browser uploads do not send application cookies or CSRF headers to presigned
object-storage URLs. Version, tag, quota, and activity operations continue to use
the existing Axios cookie/CSRF client.

Live object-storage verification remains environment-dependent. MinIO must be
reachable at `127.0.0.1:9000` for local dual-backend checks, while Cloudflare R2
requires `S3_ENDPOINT_URL`, `S3_REGION=auto`, `S3_BUCKET_NAME`,
`S3_ACCESS_KEY_ID`, and `S3_SECRET_ACCESS_KEY`. If these endpoints or credentials
are unavailable, network checks should be reported as skipped rather than as
passing live verification.

## Frontend

The React + TypeScript + Vite client lives in `frontend/`. Start the API using
the backend instructions above, then install and run the client in another
PowerShell terminal:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open `http://localhost:5173`. Vite proxies `/api` requests to
`http://127.0.0.1:8000`, keeping the development UI and cookie-based API
session same-origin in the browser. The backend's default `CORS_ORIGINS` and
`FRONTEND_URL` already use `http://localhost:5173`; use the exact frontend
origin in those settings if you change the development host or port.

The client handles CSRF cookie initialization, refresh-token retries, direct
presigned uploads, Drive navigation, sharing, Trash, and public-link visits.
Check the client and produce the static build with:

```powershell
npm.cmd run typecheck
npm.cmd run build
```

## Validation

Backend checks (from the repository root):

```powershell
Set-Location backend
uv sync
uv run pytest
uv run ruff check app tests alembic
uv run ruff format --check app tests alembic
uv run alembic upgrade head
```

`alembic upgrade head` applies migrations to the configured PostgreSQL database.
To validate migration ordering and generate SQL without connecting to a database,
run `uv run alembic upgrade head --sql` from `backend/`.

Frontend checks (from the repository root):

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run lint
npm.cmd run typecheck
npm.cmd run build
```

The backend tests and live migration command require a reachable PostgreSQL
instance with the credentials in `.env`. Local end-to-end storage checks also
require MinIO; these external services are not exercised by the frontend build.
