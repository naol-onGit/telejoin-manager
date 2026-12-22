# Backend Guide (Milestones 2–9)

**Status:** Milestone 9 complete
**Current scope:** Local FastAPI server, per-launch token authentication, configuration, logging, SQLite, Alembic migrations, pre-migration backups, encrypted Telethon personal-account authentication, Telegram link parsing, a persistent queue with lifecycle controls and history, a sequential Telethon joining engine with explicit start confirmation, membership verification, `FloodWait` scheduling, and crash/shutdown recovery, dashboard analytics, history search, validated app settings, confirmed CSV exports, and the PyInstaller one-directory backend bundle used by the Windows installer.

The backend joins public groups/channels and private invitation links through one in-process worker that uses the saved Telethon session. The queue never starts automatically on launch, and every start requires explicit confirmation. Theme and notification preferences are stored locally, and CSV exports are built only after explicit confirmation (queue export includes plaintext invitation links by design).

## 1. Module map

```text
backend/
├── run_backend.py                  Process entry point: handshake, Uvicorn, readiness, shutdown
├── alembic.ini                     Alembic settings for developer CLI use
├── requirements.txt                Pinned runtime dependencies
├── requirements-dev.txt            Pinned test dependencies
├── requirements-build.txt          Build-only dependencies (PyInstaller 6.22.3)
├── telejoin-backend.spec           PyInstaller one-directory bundle definition
├── pytest.ini                      Pytest and pytest-asyncio configuration
├── app/
│   ├── __init__.py                 Package version (__version__ = "0.1.0")
│   ├── config.py                   Settings loaded from TELEJOIN_* environment variables
│   ├── paths.py                    Locates resources in source and PyInstaller builds
│   ├── logging_config.py           Rotating JSON file logging + secret/invite redaction
│   ├── middleware.py               ASGI request-body size limit (1 MiB, declared and streamed)
│   ├── database.py                 Async SQLite engine, PRAGMAs, session factory
│   ├── main.py                     create_app() factory and lifespan
│   ├── api/
│   │   ├── deps.py                 require_local_token, get_db_session
│   │   ├── routes.py               /api/v1/health, /api/v1/system/shutdown; includes all feature routers
│   │   ├── telegram_routes.py      /api/v1/telegram/* endpoints
│   │   ├── queue_routes.py         /api/v1/queue/*, /history, and export endpoints
│   │   ├── dashboard_routes.py     GET /api/v1/dashboard analytics
│   │   └── settings_routes.py      GET/PUT /api/v1/settings preferences
│   ├── models/                     SQLAlchemy ORM models and enum values
│   ├── schemas/                    Pydantic request/response models (telegram.py, queue.py, dashboard.py, settings.py)
│   ├── services/
│   │   ├── security_service.py     Constant-time token comparison, token generation
│   │   ├── backup_service.py       SQLite online backup and rotation
│   │   ├── migration_service.py    Alembic upgrade runner with pre-migration backup
│   │   ├── session_crypto.py       DPAPI-wrapped key, AES-256-GCM sealed files and SecretCipher
│   │   ├── telegram_storage.py     Encrypted session and API-credential stores
│   │   ├── telegram_auth_service.py Telethon sign-in flow, error mapping, account persistence
│   │   ├── link_parser.py          Pure link normalization, validation, masking, batch splitting
│   │   ├── queue_service.py        Persistent queue lifecycle, worker claims/outcomes, fingerprints, history, analytics/exports
│   │   ├── csv_export.py           CSV builder with formula-injection guarding and filename timestamps
│   │   └── settings_service.py     Validated app preferences stored as JSON in app_settings
│   ├── telegram/
│   │   └── join_engine.py          Public/private join flows, membership verification, safe error mapping
│   └── workers/
│       └── queue_worker.py         Single in-process worker: Telethon client lifecycle, pause/stop/shutdown
├── migrations/
│   ├── env.py                      Alembic environment
│   ├── script.py.mako              Revision template
│   └── versions/
│       └── 0001_initial_schema.py  Initial schema (already contains queue and activity tables)
└── tests/                          Automated tests (211 tests)
```

## 2. Configuration

Settings are validated by Pydantic. Unknown environment variables are ignored, and no `.env` file is loaded automatically.

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `TELEJOIN_TOKEN` | Yes* | — | Per-launch API token, 32–512 characters, no whitespace |
| `TELEJOIN_DATA_DIR` | No | `%LOCALAPPDATA%\TeleJoinManager` | Root of runtime data |
| `TELEJOIN_LOG_LEVEL` | No | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, or `CRITICAL` |
| `TELEJOIN_BACKUP_KEEP` | No | `5` | Number of database backups retained (1–50) |

\* When Electron launches the backend, the token and data directory arrive through the stdin handshake instead of environment variables. `TELEJOIN_TOKEN` is only for manual development and testing.

The token is stored as a `SecretStr` so it is masked in `repr()`, logs, and tracebacks.

## 3. Startup handshake and readiness protocol

Electron main (Milestone 3) starts the backend with a private stdin pipe and writes exactly one JSON line:

```json
{"token": "<per-launch-token>", "data_dir": "C:\\Users\\<user>\\AppData\\Local\\TeleJoinManager"}
```

The backend then:

1. Validates the handshake (or reads `TELEJOIN_TOKEN` in manual development mode). Invalid handshakes exit with code `2` and a message on stderr.
2. Clears the token from its own environment.
3. Creates the data directories, configures logging, backs up the database if migrations are pending, and upgrades the database.
4. Binds an ephemeral TCP socket on `127.0.0.1` only.
5. Prints one JSON event line to stdout:

   ```json
   {"event":"ready","port":51234,"pid":1234,"version":"0.1.0"}
   ```

6. Electron performs an authenticated `GET /api/v1/health` request using the reported port.

stdout is reserved for JSON events. All logs go to stderr and `logs\backend.log`.

### Parent-pipe supervision

While Electron keeps the stdin pipe open, the backend polls the pipe handle (non-blocking `PeekNamedPipe` polling every 0.2 s on Windows). If Electron exits or crashes and the pipe closes, the backend sets its shutdown event and exits cleanly. This prevents orphaned backend processes. When the backend is stopped normally through the shutdown endpoint, the watcher thread is signalled to stop and joined before the process exits.

On startup failure after the handshake, the backend prints:

```json
{"event":"startup_failed","code":3}
```

and exits with a non-zero code. Details are in stderr and `logs\backend.log`.

## 4. Local API (Milestone 4)

Base URL: `http://127.0.0.1:<port>/api/v1`

Every request requires the header `X-TeleJoin-Token: <token>`. Missing or wrong tokens receive `401 {"detail":"Unauthorized"}`. The token is never accepted from the URL.

| Method | Path | Purpose | Success |
|---|---|---|---|
| `GET` | `/api/v1/health` | Readiness check used by Electron | `200` with status payload; `503` if the database check fails |
| `POST` | `/api/v1/system/shutdown` | Request graceful shutdown | `202 {"status":"shutting_down"}` |
| `GET` | `/api/v1/telegram/account` | Saved account state (no Telegram contact) | `200` `{connected, account, credentials_saved}` |
| `POST` | `/api/v1/telegram/account/verify` | Reconnect with stored session and confirm it works | `200` account status |
| `POST` | `/api/v1/telegram/auth/start` | Request a login code | `202` `{status:"code_sent", phone_masked, code_type, timeout_seconds, next_code_type}` |
| `POST` | `/api/v1/telegram/auth/verify-code` | Submit the login code | `200` `{status:"connected"|"password_required", account}` |
| `POST` | `/api/v1/telegram/auth/verify-password` | Submit the two-step verification password | `200` `{status:"connected", account}` |
| `POST` | `/api/v1/telegram/auth/cancel` | Discard the pending login and disconnect its client | `200` `{"status":"cancelled"}` |
| `POST` | `/api/v1/telegram/logout` | Revoke the Telegram session and clear local account state | `200` `{"status":"disconnected"}` |

Telegram errors use one structured shape for every endpoint:

```json
{
  "detail": {
    "code": "flood_wait",
    "message": "Telegram asked to wait 42 seconds before trying again.",
    "hint": "Wait for the requested time, then retry. TeleJoin never bypasses Telegram limits.",
    "retry_after": 42
  }
}
```

Stable error codes: `phone_invalid`, `credentials_missing`, `credentials_invalid`, `phone_banned`, `code_invalid`, `code_expired`, `code_empty`, `password_invalid`, `password_empty`, `password_not_required`, `no_pending_login`, `flood_wait` (HTTP 429), `session_revoked`, `session_conflict`, `account_unavailable`, `not_connected`, `telegram_error`, `network_error`, `storage_error`, `session_error`, `auth_failed`.

Example health response:

```json
{
  "status": "ok",
  "service": "telejoin-backend",
  "version": "0.1.0",
  "uptime_seconds": 12.345,
  "database": {
    "status": "ok",
    "schema_revision": "0001_initial"
  }
}
```

Hardening already in place:

- Binds `127.0.0.1` only, never `0.0.0.0`.
- Ephemeral port chosen by the operating system for every launch.
- Interactive docs disabled: `/docs`, `/redoc`, and `/openapi.json` return `404`.
- `TrustedHostMiddleware` allows only `127.0.0.1` and `localhost` (the test-only `testserver` host was removed; tests use `http://127.0.0.1`).
- Responses include `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Resource-Policy: same-origin`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, and a restrictive `Permissions-Policy`.
- No CORS middleware, so browser pages cannot read responses cross-origin.
- Request bodies are capped at 1 MiB by `RequestBodyLimitMiddleware` (both `Content-Length` and streamed bodies); oversized requests return `413 {"detail":"Request body is too large"}`.
- Request schemas use `extra="forbid"` and strict confirmations, so unexpected fields are rejected with `422`.
- Uvicorn `Server` header, date header, and proxy-header handling disabled at runtime (`proxy_headers=False`).
- Access logs contain only method, path, and status, never headers.

## 4b. Link parsing, queue, and history API (Milestone 5)

### Supported link forms

`link_parser.py` is pure (no database, network, or logging) and accepts:

- `t.me/<username>`, `t.me/<username>/<post_id>` (canonicalized to `https://t.me/<username>`)
- `t.me/+<invite-hash>` and `t.me/joinchat/<invite-hash>`
- `telegram.me/...` and `telegram.dog/...` (same paths)
- `tg://resolve?domain=<username>` and `tg://join?invite=<hash>`

Schemes `http`/`https` and an optional `www.` prefix are allowed; other schemes (including `javascript:` and `data:`) and non-Telegram hosts are rejected with `unsupported_link`. Usernames must start with a letter, contain 5–32 letters/digits/underscores, and not be a reserved `t.me` service path. Invite hashes are 8–64 characters of `[A-Za-z0-9_-]`.

Pasted batches are split on whitespace, commas, and semicolons; at most 50 entries are accepted per batch. Blank input returns `empty_input`; 51 or more entries returns `too_many_links`.

### Queue and history endpoints

| Method | Path | Purpose | Success |
|---|---|---|---|
| `GET` | `/api/v1/queue` | Current queue, ordered items, per-status counts, total | `200` `QueueState` |
| `POST` | `/api/v1/queue/links/preview` | Validate a batch and detect duplicates; writes nothing | `200` `{entries, summary}` |
| `POST` | `/api/v1/queue/links` | Add valid, non-duplicate links to the queue | `200` `{entries, summary, queue}` |
| `POST` | `/api/v1/queue/start` | Start the queue with `{"confirmed": true}` (requires a connected Telegram account and explicit confirmation) | `200` `QueueState`; `400 confirmation_required` without confirmation |
| `POST` | `/api/v1/queue/pause` | Pause a running queue; the active Telegram call finishes first | `200` `QueueState` |
| `POST` | `/api/v1/queue/resume` | Resume a paused queue (requires a connected Telegram account) | `200` `QueueState` |
| `POST` | `/api/v1/queue/stop` | Stop a running or paused queue; the active call finishes and pending links are kept | `200` `QueueState` |
| `POST` | `/api/v1/queue/items/{id}/retry` | Return a retryable item to `pending` | `200` `QueueState` |
| `DELETE` | `/api/v1/queue/items/{id}` | Remove an item that is not `processing` | `200` `QueueState` |
| `POST` | `/api/v1/queue/clear-completed` | Delete finished items from the queue | `200` `{removed, state}` |
| `GET` | `/api/v1/history?limit=50&offset=0&query=&event_type=` | Newest-first safe activity events (`limit` 1–200; optional search text up to 120 chars and event type up to 64 chars) | `200` `{events, total, limit, offset}` |

Request body for preview/add: `{"text": "<pasted links>"}` (1–120,000 characters, also enforced by Electron IPC; schema violations return FastAPI `422`). Request body for start: `{"confirmed": true}` (`StrictBool`, default `false`). Errors use the same structured `detail` shape as Telegram routes. Batch/link errors (all HTTP 400): `empty_input`, `too_many_links`, `invalid_link`, `unsupported_link`, `reserved_link`, `username_invalid`, `invite_invalid`, `too_long`. Queue/lifecycle errors: `confirmation_required` (HTTP 400), `invalid_transition`, `queue_empty`, `telegram_not_connected`, `item_processing`, `not_retryable` (HTTP 409), `item_not_found` (HTTP 404), plus `storage_error`, `internal_error` (HTTP 500) and `backend_unavailable` (HTTP 503). Every mutating queue route notifies the in-process worker after the service call succeeds.

### Review entries and duplicate detection

Each entry has `index`, `raw_display` (masked and truncated to 120 chars), `status` (`ready`, `added`, `duplicate_batch`, `duplicate_queue`, `invalid`), `kind` (`public_username`, `private_invite`, or `null`), `display`, `public_username`, `normalized_url` (public links only), `error_code`, and `error_message`. Invalid entries never echo the full raw input.

- **Fingerprints:** an HMAC-SHA256 hex digest over the normalized target using the DPAPI-protected key (domain `TeleJoinManager|v1|fingerprint|`). Public usernames are stored and displayed plainly; private invite URLs are encrypted with AES-256-GCM using purpose `queue-invite-url` and are never returned by the API or written to logs.
- **Private display:** `t.me/+••••<last4>` (generic `private invite` if the encrypted value cannot be decrypted for display).
- **Duplicates:** detected both within the submitted batch (`duplicate_batch`) and against existing queue items (`duplicate_queue`), including private invites with the same invite hash. Only `ready` entries become `added` when the batch is saved.
- **Missing key:** if queue items or encrypted secrets exist and `config\session.key` is missing or unreadable, fingerprinting and encryption raise `storage_error`; the backend never silently creates a replacement key over existing data.

### Queue lifecycle

- There is one local queue (created on first add, named `Join queue`). Items are processed in `position` order; every new item starts as `pending`.
- `start` requires explicit confirmation (`confirmed: true`), a connected Telegram account, and at least one `pending` or rate-limited item; it moves the queue to `running` and records `started_at`. Without confirmation it returns `400 confirmation_required` before checking Telegram or starting any worker. The worker contacts Telegram only after a confirmed start.
- `pause` moves `running` → `paused`; `resume` moves `paused` → `running`; `stop` moves `running`/`paused` → `stopped` (pending links are retained). Pause and Stop are cooperative: an in-flight Telegram call is allowed to finish and its outcome is saved before the worker stops before the next item.
- Removing the last item completes an empty queue: `running`/`paused`/`stopped` become `completed`, and `completed` becomes `idle`.
- `retry` is allowed for `failed`, `rate_limited`, `invalid`, and `expired` items and returns them to `pending` with `retry_at` cleared. `remove` is refused while an item is `processing`.
- On startup, `recover_interrupted()` returns `processing` items to `pending` and moves a `running` queue to `paused` so nothing auto-starts. On graceful shutdown, any running queue is paused.
- All mutations are guarded by an in-process lock, committed per operation, and recorded in `activity_logs` with safe messages that never include invite hashes or raw invite URLs.

### Joining engine and worker (Milestone 6)

- **Worker lifecycle:** `create_app()` creates one `QueueWorker` per backend process in the lifespan and starts its asyncio task. The worker asks `QueueService.worker_next()` for the next step; only a `running` queue yields work. On `start`, `resume`, `retry`, link changes, and item removal, routes call `worker.notify()` to wake the loop.
- **Single Telethon client:** The worker opens one Telethon client from the encrypted session and stored credentials (`TelegramAuthService.open_background_client()`, using the same fake-injectable client factory as sign-in) and reuses it for sequential items. It disconnects when the queue becomes idle, completes, pauses, stops, or the worker shuts down. No parallel joins are performed.
- **Sequential claims:** `worker_next()` selects the earliest item by `position, id` among `pending` and `rate_limited`. A rate-limited item holds later items until its `retry_at` is due; the worker waits (capped by the internal wait loop) and starts it before later items. Claiming increments `attempt_count`, sets `processing`, and clears previous errors/retry time. If shutdown arrives after a claim but before any Telegram call starts, `release_claim()` returns the item to `pending` and restores the attempt count without recording history.
- **Public links:** resolves the username with `get_entity`, rejects users and unresolvable names (`invalid`), checks current membership with `GetParticipantRequest` (channels) or `GetFullChatRequest` (basic chats) first, and reports `already_joined` without calling `JoinChannelRequest` when already a participant. Basic groups cannot be joined by public username and fail with `unsupported_chat`. A `ChatInviteJoinResultWebView` response becomes `approval_required` (`webview_required`). Membership is re-verified after the join request; `joined` is recorded only if verification succeeds, otherwise the item becomes `failed` with `membership_unconfirmed` so a retry checks membership first.
- **Private invites:** the invite URL is decrypted in memory only and never logged or returned. `CheckChatInviteRequest` returns `already_joined` for `ChatInviteAlready`, an error mapped to `invalid`/`expired` where appropriate, or `ChatInvite`/`ChatInvitePeek`. `ImportChatInviteRequest` is then sent: `InviteRequestSentError` or an invite marked `request_needed` (unless membership is verified) becomes `approval_required`; a WebView response becomes `approval_required` (`webview_required`); otherwise membership is verified before `joined`. If Telegram accepts the import but membership cannot yet be confirmed, the item fails with `membership_unconfirmed`, and a later retry first inspects the invite again so a successful join becomes `already_joined`.
- **Rate limits:** a Telethon `FloodWaitError` stores `status = rate_limited`, `error_code = flood_wait`, and `retry_at = now + seconds` (at least one second). It is returned to processing only when the queue is running and the retry time is due; attempts are counted each time an item is claimed.
- **Fatal auth failures:** session revoked/expired/invalid, missing auth key, session conflict, and unavailable account errors set the item to `failed` with a safe code (`session_revoked`, `session_conflict`, `account_unavailable`), pause the queue with a `queue_paused` event (`details.reason`), mark the Telegram account unauthorized, disconnect the client, and leave later items untouched. If the client cannot be opened because the session is rejected, the claimed item is recorded as failed and the queue is paused the same way. The user must reconnect the account and resume manually.
- **Connection failures opening the client:** a transport failure (`network_error`) records the claimed item failed and pauses the queue without marking the saved account unauthorized. Missing credentials/session or unreadable encrypted storage records a safe error and pauses; storage-related failures invalidate the account so the user signs in again.
- **Safe mapping:** Telegram `RPCError`/unknown exceptions become `failed`/`telegram_error` with generic messages; timeouts and socket errors become `network_error`; raw API text, invite hashes, and session material are never placed in item messages or history.
- **Shutdown order:** the lifespan calls `queue_worker.shutdown()` first (stop claiming, wait for the active Telegram call up to a bounded timeout, persist its outcome, disconnect the client), then `queue_service.shutdown()` (marks a running queue `paused` and records `queue_paused_on_shutdown`), then `TelegramAuthService.shutdown()`, then `PRAGMA wal_checkpoint(TRUNCATE)` and engine disposal. Each active call's outcome is committed before the client disconnects, so an active join is not lost; after restart the queue is paused and any recovered `processing` item is pending and re-checks membership before joining again.
- **Crash recovery:** `recover_interrupted()` (run before the worker starts) turns any `processing` item back into `pending` and moves a `running` queue to `paused`, recording `item_recovered` / `queue_recovered` events. No queue auto-starts on launch.

### History

History returns `activity_logs` rows newest-first with `id`, `event_type`, `queue_id`, `queue_item_id`, `message`, optional JSON `details`, and `created_at`. Recorded event types include `links_added`, `queue_started`, `queue_paused`, `queue_resumed`, `queue_stopped`, `item_retried`, `item_removed`, `completed_cleared`, `item_recovered`, `queue_recovered`, `queue_paused_on_shutdown`, `item_joined`, `item_already_joined`, `item_approval_required`, `item_invalid`, `item_expired`, `item_failed`, `item_rate_limited`, and `queue_completed`. Optional `query` text matches event messages, event types, and detail JSON case-insensitively (with `%` and `_` escaped as literals); `event_type` filters by exact event type. Both filters are also accepted by history export.

### Dashboard, settings, and export API (Milestone 7)

| Method | Path | Purpose | Success |
|---|---|---|---|
| `GET` | `/api/v1/dashboard` | Queue and activity analytics summary | `200` `DashboardResponse` |
| `GET` | `/api/v1/settings` | Read local preferences (defaults if missing or invalid) | `200` `AppSettingsPayload` |
| `PUT` | `/api/v1/settings` | Validate and persist complete preferences | `200` `AppSettingsPayload` |
| `POST` | `/api/v1/history/export` | Build filtered history CSV (`confirmed: true` required) | `200` `ExportFileResponse` |
| `POST` | `/api/v1/queue/export` | Build queue CSV with plaintext links (`confirmed: true` required) | `200` `ExportFileResponse` |

- **Dashboard analytics:** `queue` (nullable), `counts` (all nine item statuses), `total`, `finished` (terminal statuses), `successful` (`joined + already_joined`), `success_rate` (rounded percentage where the denominator is `successful + approval_required + invalid + expired + failed`; pending/processing/rate-limited are excluded; `null` when there are no outcomes), `needs_attention` (`failed + rate_limited + invalid + expired`), `pending`, `processed_last_7_days` and `joined_last_7_days` (items with `processed_at` in the last 7 days), `history_total`, `events_last_7_days`, `last_activity_at`, and `recent_events` (newest 5 safe history events). Responses use the same structured error shape; missing services return `503 backend_unavailable`.
- **Settings:** `AppSettingsPayload` forbids unknown fields and uses strict booleans: `theme` in `system`/`dark`/`light` (default `system`), `notifications_enabled`, `notify_on_complete`, and `notify_on_attention` (all default `true`). One JSON row is stored under key `app_preferences` in the existing `app_settings` table; missing, invalid, or legacy rows fall back to defaults. No schema migration is required.
- **CSV export responses:** `ExportFileResponse` has `filename`, `content`, `row_count`, `truncated`, and `includes_plaintext_invites`. Filenames use `telejoin-history-YYYYMMDD-HHMMSS.csv` or `telejoin-queue-YYYYMMDD-HHMMSS.csv` (UTC). Both exports are capped at 10,000 rows and set `truncated: true` when more rows exist. Cells starting with `=`, `+`, `-`, `@`, tab, or carriage return are prefixed with `'` to guard against spreadsheet formulas. `HistoryExportRequest` (`extra="forbid"`) accepts `confirmed` (strict boolean, default `false`), optional `query` (≤120 chars), and optional `event_type` (≤64 chars); `QueueExportRequest` accepts only `confirmed` (strict boolean, default `false`). Without `confirmed: true` both endpoints return `400 confirmation_required`.
- **History export:** columns `id, created_at, event_type, queue_id, queue_item_id, message, details`; newest first; applies the same search filters as history listing; never contains invite secrets.
- **Queue export:** columns `position, link_type, link, public_username, community_id, community_username, community_title, status, error_code, error_message, retry_at, attempt_count, created_at, updated_at, processed_at`; ordered by `position, id`. For public links `link` is the canonical URL; for private invites `link` is the decrypted invitation URL by design, so files must be handled as sensitive. `includes_plaintext_invites` is `true` when the queue contained at least one private invite (missing or undecryptable ciphertext returns `storage_error`). The backend returns content only; Electron main owns the save dialog and writes the file.

## 5. Database schema

SQLite file: `<data_dir>\database\telejoin.db`, accessed asynchronously through SQLAlchemy 2.1 + aiosqlite.

Connection PRAGMAs on every connection:

| PRAGMA | Value | Reason |
|---|---|---|
| `foreign_keys` | `ON` | Enforce referential integrity |
| `busy_timeout` | `5000` ms | Wait briefly instead of failing on locks |
| `journal_mode` | `WAL` | Better read/write concurrency for the single backend process |
| `synchronous` | `NORMAL` | Durable enough with WAL; faster commits |

### Tables (migration `0001_initial`)

| Table | Purpose | Key rules |
|---|---|---|
| `telegram_account` | Single local Telegram account | `CHECK (id = 1)`; unique `telegram_user_id`; stores only a session file reference, never session contents |
| `queues` | Join queue state | `status` in `idle`, `running`, `paused`, `stopped`, `completed` |
| `queue_items` | Links waiting to be processed or completed | `status` in nine values; `link_type` in `public_username`, `private_invite`; encrypted private invite payload; unique `(queue_id, fingerprint)`; foreign key to `queues` with `ON DELETE CASCADE` |
| `activity_logs` | Safe event history | Foreign keys to queue/item with `ON DELETE SET NULL`; must never contain secrets |
| `app_settings` | Key/value settings as JSON text | `key` primary key |
| `alembic_version` | Schema revision | Managed by Alembic |

Queue item statuses: `pending`, `processing`, `joined`, `already_joined`, `approval_required`, `invalid`, `expired`, `failed`, `rate_limited`.

Link storage rules enforced by CHECK constraints:

- `public_username` items must have `public_username` and must not have `invite_url_encrypted`.
- `private_invite` items must have `invite_url_encrypted` and must not have `public_username`.
- `fingerprint` is a 64-character keyed HMAC hex digest prepared by the queue service.

## 5b. Telegram authentication and encrypted storage (Milestone 4)

### Sign-in flow

1. `POST /auth/start` accepts `api_id`, `api_hash`, and `phone`. Both API fields may be omitted after a previous successful sign-in; the backend then uses the saved encrypted credentials. The API hash is a Pydantic `SecretStr`.
2. The backend creates a temporary Telethon `TelegramClient` with a `StringSession`, `flood_sleep_threshold=0`, `timeout=20`, and `request_retries=2` / `connection_retries=2`, then calls `send_code_request`.
3. The pending login (temporary client, phone, `phone_code_hash`, code type metadata) is held in memory only, guarded by an `asyncio.Lock`. Only one login can be pending.
4. `POST /auth/verify-code` calls `sign_in(phone=..., code=..., phone_code_hash=...)`. If Telegram answers `SessionPasswordNeededError`, the endpoint returns `{"status":"password_required"}` and keeps the pending client. A wrong code keeps the pending login so the user can try again; FloodWait and other errors are returned as structured errors.
5. `POST /auth/verify-password` calls `sign_in(password=...)` and, like a successful code verification, fetches the profile with `get_me()`, exports `client.session.save()`, encrypts the session and API credentials, updates `telegram_account`, and disconnects the temporary client.
6. `cancel`, `logout`, a new `start`, and backend shutdown all disconnect any pending temporary client. `logout` also calls `client.log_out()` best-effort (so Telegram revokes the session), deletes `sessions\telegram.session.enc`, and removes the `telegram_account` row. Saved API credentials are kept encrypted for the next sign-in.

Telethon's own logger is forced to `WARNING`. The backend never logs API hashes, login codes, passwords, session strings, or full phone numbers; logs include only a masked phone such as `+14***23` and the numeric Telegram user ID.

### Encryption at rest

- `config\session.key` holds a random 32-byte AES-256 key wrapped with Windows DPAPI (`CryptProtectData`, current-user scope). The raw key never touches disk. It is created on first successful sign-in when the first sealed file is written.
- A missing or unreadable key is never silently replaced: decryption fails with `storage_error` (for example after a restart with `session.key` deleted, or under a different Windows user), and no new key is generated over existing encrypted files.
- Sealed files use the format `b"TJENC1\x00"` + 12-byte random nonce + AES-256-GCM ciphertext/tag. The AAD is `b"TeleJoinManager|v1|"` + purpose, so a session file cannot be decrypted as a credentials file and vice versa.
- `sessions\telegram.session.enc` contains the Telethon `StringSession` (purpose `telegram-session`).
- `config\telegram_credentials.enc` contains the API ID and API hash as JSON (purpose `telegram-credentials`).
- Writes go to a temporary file in the same folder and are atomically moved into place with `os.replace`.
- Logout deletes the encrypted session file but keeps `session.key` and the encrypted API credentials for the next sign-in.

### Account state

`GET /account` never contacts Telegram. It reports `connected: true` only when the `telegram_account` row says `is_authorized` and the encrypted session file exists. If the session file disappeared, the row is marked unauthorized. `POST /account/verify` reconnects with the stored session, checks `is_user_authorized()`, refreshes the profile, and marks the account unauthorized on revoked/invalid sessions. `telegram_account` already had every required column, so the schema stays at revision `0001_initial` with no new migration.

## 6. Migrations and backups

- Alembic migrations live in `backend\migrations\versions\`.
- At startup, `run_migrations()` compares the database's `alembic_version` with the script head.
- If the database exists, contains data, and is not at head, a backup is written to `<data_dir>\backups\telejoin-YYYYMMDD-HHMMSS.db` using SQLite's online backup API before upgrading.
- Old backups are pruned to the newest `TELEJOIN_BACKUP_KEEP` files (default 5). Unrelated files in the backups folder are never deleted.
- Migration `0001_initial` supports `downgrade()` back to an empty schema.
- A fresh database needs no backup; migrations create it directly.

Developer CLI use (optional):

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project\backend"
$env:TELEJOIN_DATABASE_URL = "sqlite:///C:/Users/<you>/AppData/Local/TeleJoinManager/database/telejoin.db"
.\.venv\Scripts\alembic.exe -c alembic.ini current
.\.venv\Scripts\alembic.exe -c alembic.ini upgrade head
```

The application itself does not depend on `alembic.ini`; it builds the Alembic configuration in `migration_service.py`, which also works in a PyInstaller bundle.

## 7. Logging

Configured by `configure_logging()` during application startup:

- File: `<data_dir>\logs\backend.log`, JSON lines with UTC timestamp, level, logger, message, and optional exception/stack.
- Rotation: 1,000,000 bytes per file, 3 backup files.
- Console: human-readable lines on **stderr** (stdout stays clean for JSON events).
- Redaction: the current API token and any explicitly supplied secrets are replaced with `[REDACTED]` in messages, exceptions, and stack text. Private invitation patterns (`https://t.me/+...`, `joinchat/...`, `telegram.me`/`telegram.dog` forms, and `tg://join?invite=...`) are also redacted before writing.
- Third-party loggers (`aiosqlite`, `asyncio`, `h11`, `httpcore`, `httpx`, `sqlalchemy.engine`, `sqlalchemy.pool`, `telethon`) are held at `WARNING` so bound SQL parameters (usernames, fingerprints) never reach the log file even when `TELEJOIN_LOG_LEVEL=DEBUG`.
- Queue activity messages never include private invite hashes or raw invite URLs; public links are stored in SQLite but only masked review text is returned for private invites.
- `reset_logging()` removes and closes TeleJoin's handlers at shutdown, including when startup fails.

The JSON log records include:

```json
{"timestamp": "2026-12-20T14:07:33.999+00:00", "level": "INFO", "logger": "telejoin", "message": "Backend starting (version=0.1.0, data_dir=...)"}
```

## 8. Run and test

Create the environment once (already done on this machine):

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
py -3.14 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

Run the tests (211 tests, about two minutes because process tests start the real backend):

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Run only fast unit tests while developing (205 tests):

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -q --ignore=backend\tests\test_run_backend.py
```

### Manual development run (environment token mode)

Terminal 1:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project\backend"
$env:TELEJOIN_TOKEN = 'dev-only-token-0123456789abcdef0123456789abcdef'
$env:TELEJOIN_DATA_DIR = (Join-Path (Get-Location) '.devdata')
.\.venv\Scripts\python.exe run_backend.py
```

Wait for the ready line, for example:

```text
{"event":"ready","port":51234,"pid":1234,"version":"0.1.0"}
```

Terminal 2 (replace `<PORT>` with the reported port):

```powershell
$token = 'dev-only-token-0123456789abcdef0123456789abcdef'
$headers = @{ 'X-TeleJoin-Token' = $token }
$health = Invoke-RestMethod -Uri 'http://127.0.0.1:<PORT>/api/v1/health' -Headers $headers
$health | ConvertTo-Json -Depth 5

Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:<PORT>/api/v1/system/shutdown' -Headers $headers
```

Expected results:

- Health output shows `"status": "ok"` and `"schema_revision": "0001_initial"`.
- The shutdown call returns `status = shutting_down`.
- Terminal 1 logs "Backend stopped" and exits with code 0.
- `backend\.devdata\` contains `database\telejoin.db`, `logs\backend.log`, `sessions\`, `backups\`, and `config\`. This folder is ignored by Git.

Afterwards, remove the development variables from that PowerShell session:

```powershell
Remove-Item Env:TELEJOIN_TOKEN, Env:TELEJOIN_DATA_DIR -ErrorAction SilentlyContinue
```

You can also stop the dev backend with `Ctrl+C` in Terminal 1. The env-token mode does not watch stdin.

### Manual test of the Electron-style pipe handshake (optional)

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project\backend"
$data = Join-Path (Get-Location) '.devdata-pipe'
$token = 'dev-only-token-0123456789abcdef0123456789abcdef'
# Keep the pipe open while the backend runs; closing the pipe stops the backend.
$pipe = [System.Diagnostics.Process]::Start((New-Object System.Diagnostics.ProcessStartInfo -Property @{
    FileName = (Resolve-Path '.\.venv\Scripts\python.exe').Path
    Arguments = 'run_backend.py'
    WorkingDirectory = (Get-Location).Path
    UseShellExecute = $false
    RedirectStandardInput = $true
    RedirectStandardOutput = $true
    RedirectStandardError = $true
}))
$pipe.StandardInput.WriteLine((@{ token = $token; data_dir = $data } | ConvertTo-Json -Compress))
$pipe.StandardInput.Flush()
$readyLine = $pipe.StandardOutput.ReadLine()
$readyLine
# Press Enter after reading the ready event to close stdin and let it exit.
$pipe.StandardInput.Close()
$pipe.WaitForExit(15000)
$pipe.ExitCode
```

This mirrors what Electron main does in the desktop app.

## 9. Packaging the backend (Milestone 9)

The release backend is built with PyInstaller from `backend\telejoin-backend.spec` into a **one-directory** bundle:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt
npm run build:backend
```

Equivalent direct command:

```powershell
backend\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean backend\telejoin-backend.spec --distpath backend\build\dist --workpath backend\build\work
```

Output: `backend\build\dist\telejoin-backend\telejoin-backend.exe` plus its `_internal\` directory (ignored by Git). Packaging details:

- `console=True` is intentional: Electron communicates with the backend over stdin/stdout for the launch handshake and ready events, and keeps the process window hidden with `windowsHide: true`.
- `backend\migrations` is bundled as real data files at `migrations\`, and `app.paths.get_migrations_dir()` resolves them under `sys._MEIPASS` in a frozen build. `collect_data_files("certifi")` bundles the CA certificates used for TLS to Telegram.
- Hidden imports include `aiosqlite`, `sqlalchemy.dialects.sqlite.aiosqlite`, Uvicorn's auto-selected loop/protocol/lifespan modules, and `collect_submodules("app")`; `pytest` and `tkinter` are excluded. UPX is disabled.
- electron-builder copies the bundle to `resources\backend\` inside the installed app (`resources\backend\telejoin-backend.exe` and `resources\backend\_internal\`). The executable is unsigned and shares the application icon.
- `electron/backend/backend-locator.ts` resolves `process.resourcesPath\backend\telejoin-backend.exe` in packaged builds; `TELEJOIN_PYTHON`/venv resolution is used only in development.
- The packaged backend was verified directly with the stdin handshake: ready event, authenticated health (`status = ok`, schema `0001_initial`), `/docs` 404, queue API 200, graceful shutdown 202, exit code 0, database/log creation, bundled migrations present, and no token in logs. The automated `test_run_backend.py` suite continues to exercise the development `run_backend.py` entry point.

## 10. Test coverage in this milestone

| Test file | What it verifies |
|---|---|
| `test_config.py` | Environment loading, directory layout, token and backup bounds, secret masking |
| `test_logging.py` | JSON log format, rotation handler setup, redaction in messages, arguments and exceptions, invitation URL/hash redaction, third-party loggers quiet at DEBUG (no SQL parameter leaks) |
| `test_database.py` | PRAGMAs, defaults, cascade delete, CHECK constraints, unique fingerprint, single account row, graceful-shutdown WAL checkpoint |
| `test_backup_service.py` | Online backup contents, timestamp naming, collisions, rotation, unrelated files |
| `test_migrations.py` | Fresh migration, idempotent rerun, backup before migrating an existing database, downgrade/re-upgrade, backup retention |
| `test_security.py` | Token generation and constant-time matching |
| `test_api.py` | 401 handling, health payload, strengthened security headers, disabled docs, trusted host (including rejection of `testserver`), 1 MiB body limit for declared and streamed bodies, unknown-field rejection, shutdown endpoint, startup failure logging, data persistence across restart |
| `test_run_backend.py` | Real subprocess: handshake errors, ready event, health via HTTP, graceful shutdown exit code 0, stdin-close shutdown and port release, env-token dev mode |
| `test_session_crypto.py` | DPAPI-wrapped key reuse, AES-GCM roundtrip, purpose binding, tamper detection, missing key never replaced, session/credential stores, corrupted files, atomic writes leave no temp files |
| `test_telegram_auth.py` | Token protection on Telegram routes, validation, code send and phone masking, encrypted persistence (plaintext absent from disk), saved credential reuse, 2FA flow, wrong code retry, FloodWait surfaced with `retry_after`, cancel, logout revocation and cleanup, account verify success and revoked session, missing session file marks unauthorized, secrets absent from logs, account survives restart. Uses a protocol-shaped fake Telethon client; no network access |
| `test_link_parser.py` | Public usernames, post links, private invites (`+`, `joinchat`, `?invite=`), `tg://resolve`/`join`, optional schemes and `www.`, canonical normalization, rejection of non-Telegram hosts/schemes (`javascript:`, `data:`), reserved paths, bad usernames/invite hashes, oversized input, masking (last 4 chars, truncation), batch splitting on whitespace/commas/semicolons, and the 50-link limit |
| `test_queue_api.py` | Windows DPAPI guard; token protection on queue/history routes; empty queue; preview does not write; add encrypts private invites (plaintext absent from DB and API, masked display); duplicate detection in batch and against the queue; invalid-only batches; 50-link limit; lifecycle transitions (start/pause/resume/stop, connected-account requirement, explicit start confirmation and decline/malformed cases, empty-queue completion, rate-limited-only start); retry allowed statuses; remove and processing guard; clear finished; overwritten/interrupted-state recovery; graceful shutdown pauses a running queue; history pagination newest-first; missing-key guards and generic private-label fallback; structured errors |
| `test_join_worker.py` | Windows DPAPI guard; fake Telethon protocol tests for public resolution (non-group, basic chat, already member, confirmation, WebView, unconfirmed retry, FloodWait, fatal auth, RPC/timeout) and private invites (`ChatInviteAlready`, `ChatInvite`, `ChatInvitePeek`, `request_needed`, `InviteRequestSent`, WebView, expired/invalid, unconfirmed retry); error mapping including `AuthKeyNotFound`; real worker tests for confirmation gating, pause/stop finishing an in-flight call before the next item, resume/restart, rate-limit scheduling holding later items until due and retrying earlier first, fatal auth and pre-join session rejection pausing and invalidating the account, network connect failure pausing without invalidating, crash recovery verifying membership before retry, graceful shutdown ordering and WAL-safe outcome, unstarted claim release restoring attempt count; API integration through the real worker verifying sequential completion and absence of invite hashes from API/DB/logs |
| `test_m7_api.py` | Windows DPAPI guard; token protection on dashboard/settings/export routes; settings defaults, round-trip persistence, invalid stored JSON fallback, strict validation and unknown-field rejection; dashboard analytics counts, success rate (including zero-outcome `null`), needs-attention, 7-day totals, recent events and last activity; history search (message/event type/details, wildcard escaping) and event-type filtering with pagination; history CSV export confirmation gating, columns, formula-injection sanitization, filter application and exclude-invite behavior; queue CSV export confirmation gating, decrypted private links, `includes_plaintext_invites`, truncation flag, missing-key `storage_error` and formula sanitization |

## 11. Not implemented yet

- Code signing for the backend executable and installer, and automatic updates (Milestone 9 ships an unsigned installer with a SHA-256 checksum).

Electron integration (implemented in Milestone 3 — see [desktop.md](desktop.md)):

- `electron/backend/backend-manager.ts` spawns the backend with `stdio: ["pipe", "pipe", "pipe"]` and `windowsHide: true`, writes one JSON line `{"token","data_dir"}` to stdin, and keeps the stream open.
- It parses stdout line by line for `ready` / `startup_failed` and captures stderr as redacted diagnostics.
- `electron/backend/backend-client.ts` performs the authenticated health check (`GET /api/v1/health` with `X-TeleJoin-Token`) and requests shutdown (`POST /api/v1/system/shutdown`), then closes stdin and waits for exit.
- The Electron main process uses a 30-second readiness timeout and `tests/electron-smoke.cjs` verifies both the success and failure paths against the real backend.
