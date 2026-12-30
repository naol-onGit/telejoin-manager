# TeleJoin Manager — System Architecture

**Status:** Accepted for implementation (updated for V2 multi-account backend)
**Date:** 2026-12-20 (V2 backend update 2026-12-30)
**Scope:** Local-first Windows desktop application

## 1. Goals and constraints

TeleJoin Manager lets a non-technical Windows user:

1. Install the application from a single `.exe` installer.
2. Connect their own Telegram account.
3. Paste and review up to 50 Telegram group/channel links.
4. Run a persistent, user-controlled joining queue.
5. Review results, history, and exports.

Constraints:

- The application must work without Python, Node.js, a manually started server, or a manually configured database on the user's machine.
- No cloud hosting, hosted PostgreSQL, Telegram Mini App, or bot token is required for the core product.
- All Telegram account operations happen locally through Telethon and Telegram's MTProto API, using the user's own account.
- Internet access is required only for Telegram communication.
- Telegram ToS and anti-spam limits apply. The application must never bypass rate limits or conceal automated activity.

## 2. System context

```text
+--------------------------- Windows desktop ---------------------------+
|                                                                        |
|  Electron main process                                                 |
|   - single-instance lock, window lifecycle                             |
|   - spawns and monitors telejoin-backend.exe                           |
|   - holds a random per-launch backend token                            |
|   - exposes a narrow IPC allowlist                                     |
|   - shows native Windows notifications                                 |
|        |                                                               |
|        | loopback HTTP + token (main process only)                     |
|        v                                                               |
|  Python backend process (PyInstaller build)                            |
|   - FastAPI + Uvicorn on 127.0.0.1:<ephemeral port>                    |
|   - multi-account auth, scoped links/queues, history, exports          |
|   - one sequential runner switching per-account Telethon clients       |
|   - Telethon client -----------------------------> Telegram MTProto    |
|   - SQLAlchemy + aiosqlite                                              |
|        |                                                               |
|        v                                                               |
|  %LOCALAPPDATA%\TeleJoinManager\                                       |
|   - telejoin.db (SQLite, WAL)                                          |
|   - encrypted Telethon session + DPAPI-wrapped data key                 |
|   - rotating logs and pre-migration backups                            |
|                                                                        |
|  Preload bridge (contextBridge)                                        |
|        |                                                               |
|  React renderer (sandboxed, contextIsolation, no Node.js)               |
|   - Dashboard, Connect Telegram, Add Links, Queue, History, Settings    |
|                                                                        |
+------------------------------------------------------------------------+
```

## 3. Component responsibilities

### 3.1 Electron main process

- Owns application startup, shutdown, and the single-instance lock.
- Creates the desktop window only after the backend is ready.
- Resolves packaged resources: frontend build and `telejoin-backend.exe`.
- Starts the backend hidden, passes the data directory and local token over a private channel, and reads the backend's readiness message from stdout.
- Polls backend health and forwards status/events to the renderer through IPC.
- Raises native Windows notifications for queue events.
- Never exposes the backend token, arbitrary shell access, or arbitrary filesystem access to the renderer.

### 3.2 Preload bridge and renderer

- The renderer is a normal React + TypeScript + Tailwind CSS single-page application.
- The preload script exposes a small, typed, domain-specific API as `window.telejoin.*`.
- The renderer has no Node.js integration, no direct network access to Telegram, and no direct access to the backend port or token.
- Pages: Dashboard, Connect Telegram, Add Links, Queue, History, Settings.
- The UI polls or subscribes via IPC for queue progress; it does not call the local HTTP API directly.

### 3.3 Python backend

- Packaged as a PyInstaller **one-directory** build (`telejoin-backend.exe`) because one-file builds are slower to launch and more likely to trigger antivirus heuristics.
- Runs as one process: FastAPI/Uvicorn, one in-process queue worker, short-lived Telethon clients for sign-in/link validation, and a background Telethon client switched to the account owning the current queue item.
- Listens only on `127.0.0.1` on an ephemeral port.
- Requires the per-launch token on every request and disables interactive API documentation.
- Holds all business logic and all access to Telegram and SQLite.
- Runs Alembic migrations at startup after creating a database backup.

### 3.4 Local storage

Runtime data is stored outside the installation directory so upgrades and uninstallation do not destroy user data:

```text
%LOCALAPPDATA%\TeleJoinManager\
├── database\telejoin.db
├── sessions\telegram.session.enc, account-<id>.session.enc
├── config\session.key (DPAPI-wrapped), telegram_credentials.enc
├── electron\ (Chromium profile)
├── logs\backend.log, electron.log
└── backups\telejoin-YYYYMMDD-HHMMSS.db
```

See [Local data and sessions](#7-local-data-and-sessions).

### 3.5 Telegram integration

- **Telethon only** for account operations. The Bot API is not part of the desktop architecture.
- App-level Telegram API credentials (`api_id`/`api_hash`) are configured once, stored encrypted, and never returned to the renderer.
- Multiple independent Telegram accounts are supported. Each account has its own encrypted session file, collected links, queue, history, dashboard, and connection status; ownership is enforced in the backend. Theme/notification preferences and app-level Telegram API credentials are shared across accounts; per-account settings storage exists in the schema but is not wired to an API/UI yet.
- Authentication: phone number -> login code -> optional two-step password -> encrypted per-account Telethon session.
- Public links: resolve the username and verify the target is a group or channel. Reads and validation never join.
- Private invitations: inspect the invite hash, detect already-member, invalid, expired, and approval-required states, then join only after explicit user start.
- Membership outcomes are based on Telegram responses or verification checks, never on optimistic UI state.
- Joining remains sequential: one operation at a time, no proxies or parallel joining. A rate-limited item blocks later items of that account's queue but does not block another account's ready queue, and only one Telethon client is active at a time.

## 4. Queue model and statuses

### Queue states

```text
idle -> running -> paused -> running
                -> stopped -> running
                -> completed
```

- V2 keeps one queue per account. Reads, mutations, history, dashboard analytics, and exports are scoped to that account; cross-account IDs are rejected as not found.
- Before queueing, links are extracted into an account-scoped collected-link library, optionally validated against Telegram without joining, and classified in an intelligent batch preview. Only `eligible` and `approval_required` links are added; `needs_validation`, `already_member`, `invalid`, `expired`, `unavailable`, duplicates, and missing links are skipped with explicit reasons.
- The user explicitly starts a queue for a specific account.
- Starting a queue shows a confirmation explaining that the user's Telegram account will join the selected communities and that Telegram limits apply.
- A queue restored at application startup is always **paused** (or stopped), never automatically running.
- Pause and Stop let the current Telegram call finish, save its result, then stop before the next item.
- A fatal authentication failure pauses only the claiming account's queue and marks only that account as needing attention; other accounts' running queues continue.

### Item statuses

| Status | Meaning |
|---|---|
| `pending` | Waiting to be processed |
| `processing` | Being validated or joined right now |
| `joined` | Telegram confirmed the join or membership verification succeeded |
| `already_joined` | The account was already a participant |
| `approval_required` | A join request was sent and administrator approval is needed |
| `invalid` | Malformed, unresolvable, or rejected link |
| `expired` | Invitation link is no longer valid |
| `failed` | Terminal error not covered by another status; retry is allowed only where appropriate |
| `rate_limited` | Telegram returned a wait period; stored with `retry_at`, returned to processing only when due and the queue is running |

Allowed transitions are enforced by the queue service, not by API callers.

### Crash and shutdown recovery

- If the backend stops while an item is `processing`, the next startup returns that item to `pending` with an activity log entry scoped to its account.
- When retrying an uncertain join, the backend first checks current membership so a join that actually succeeded becomes `already_joined`, not a duplicate attempt.
- Database writes are transactional so a confirmed join result is not lost.
- The hidden legacy V1 owner account is readable/exportable but read-only; legacy queues and links are preserved rather than rewritten.

## 5. Local communication and IPC

- Backend binds `127.0.0.1` and chooses its own port; it announces the port to Electron main via stdout.
- A random token is generated by Electron main for each launch and delivered to the backend over stdin. It is never placed in command-line arguments or logs.
- Electron main is the only client of the local HTTP API. It validates inputs and maps narrow IPC channels to backend endpoints.
- FastAPI still validates every payload with Pydantic and enforces its own ownership/state rules.
- The renderer calls only methods such as `auth.getStatus`, `queue.addLinks`, `queue.start`, `history.search`, and `settings.update`; it cannot send arbitrary HTTP requests or shell commands.
- V2 backend routes are account-scoped (`/api/v1/accounts/{id}/...`); private-invite plaintext is resolved by the main process from backend IDs for clipboard copy and never sent to the renderer.
- IPC handlers verify the sender frame and reject untrusted origins.

## 6. Process lifecycle

### Startup sequence

1. Electron acquires the single-instance lock and prepares `%LOCALAPPDATA%\TeleJoinManager\`.
2. Electron starts the packaged backend hidden and waits for readiness.
3. Backend initializes logging, loads the DPAPI-wrapped data key, backs up the database, runs migrations, recovers interrupted items, and starts Uvicorn.
4. Backend emits a ready event containing its local port.
5. Electron performs an authenticated health check.
6. Electron loads the React interface and shows the dashboard.

### Startup failure

- Electron waits a bounded time for readiness.
- On failure, it shows a diagnostics screen with **Retry**, **Open logs folder**, and **Exit** instead of a blank window.
- Backend stderr and exit codes are written to `logs\backend.log`.

### Shutdown sequence

1. Electron intercepts window close.
2. Main sends an authenticated graceful shutdown request.
3. Backend tells the queue runner to stop, waits for the active Telegram call to settle, persists the outcome, disconnects Telethon, checkpoints SQLite, and exits.
4. Main waits up to a bounded grace period, then terminates the process tree if required.
5. The backend monitors its parent/stdin and exits if Electron disappears unexpectedly.

## 7. Local data and sessions

### Tables

| Table | Purpose |
|---|---|
| `telegram_account` | Multiple account records (V1 single row preserved on upgrade): Telegram user ID, username, display name, masked phone, session reference, account kind, connection status, timestamps |
| `account_settings` | Per-account key/value settings as JSON text (schema foundation; current theme/notification settings remain app-level in `app_settings`) |
| `collected_links` | Account-scoped public/private links with separate visibility, access requirement, validation status, manual override, and soft removal |
| `queues` | Account-owned queue name, status, timestamps |
| `queue_items` | Link, type, encrypted private invite, fingerprint, community metadata, status, retry time, attempt count, error details, batch fields, collected-link reference, timestamps |
| `activity_logs` | Account-attributed safe event history without secrets |
| `app_settings` | Theme and notification preferences |
| `alembic_version` | Migration version managed by Alembic |

### Protection rules

- A random 256-bit data key encrypts each account's Telethon session, app-level Telegram API credentials, and private invitation URLs using AES-256-GCM with purpose-bound associated data.
- The data key is stored wrapped by Windows DPAPI for the current Windows user (`config\session.key`). A missing or unreadable key is never regenerated over existing encrypted data.
- Session files are isolated per account: `sessions\telegram.session.enc` for the migrated/first account and `sessions\account-<id>.session.enc` for additional accounts. App credentials live only in `config\telegram_credentials.enc`.
- Codes and two-step passwords are never written to disk, logs, or crash reports.
- Private invite codes are never logged or returned in plaintext by list/history/queue APIs. Deduplication uses a keyed HMAC fingerprint; extraction displays only masked values such as `t.me/+••••3456`.
- Logs are rotated and redact tokens, session material, phone numbers, and invite codes.
- CSV exports contain plaintext invitation links by design and are created only after a user warning.
- The installer contains no user data or session files.

### SQLite settings

- WAL journal mode, foreign keys enabled, busy timeout configured.
- A single backend process owns all writes.
- A timestamped backup is taken before each migration; the five newest regular backups are retained. V1→V2 upgrades also create a pinned pre-V2 bundle (database plus encrypted files and manifest) outside normal rotation. Failed upgrades preserve a diagnostic copy and restore the pre-migration database.

### Directory handling

- Installation directory: `%LOCALAPPDATA%\Programs\TeleJoin Manager\` (per-user, no administrator rights).
- Data directory: `%LOCALAPPDATA%\TeleJoinManager\`.
- Upgrades and uninstall remove or replace application files but preserve the data directory.
- A separate, confirmed **Delete all local data** action in Settings removes the data directory contents.

## 8. Packaging and distribution

1. Vite builds the React renderer.
2. TypeScript builds the Electron main/preload files.
3. PyInstaller builds `telejoin-backend.exe` as a one-directory bundle with migrations and CA certificates included (`backend/telejoin-backend.spec`).
4. electron-builder packages the app with NSIS into `release/TeleJoin-Manager-Setup.exe` (`electron-builder.yml`, `installer/nsis/installer.nsh`).
5. Installer defaults: per-user install (no administrator rights), Start Menu shortcut, optional desktop shortcut (checked by default; silent installs create it), uninstaller, launch-after-install option.
6. `scripts/build_release.ps1` writes `release/TeleJoin-Manager-Setup.exe.sha256` with the installer's SHA-256 hash. Release artifacts are the installer and checksum file; they can be attached to a GitHub Release when distributing.

The installer is initially unsigned. Windows SmartScreen may show an unknown-publisher warning until a code-signing certificate is purchased. The installer contains no user data or Telegram session material.

## 9. Security boundaries and residual risks

- Renderer compromise must not yield direct backend, filesystem, or Telegram access; IPC allowlist and preload isolation enforce this.
- Backend compromise yields account access; therefore only the backend decrypts the session and invite links.
- Malware running as the same Windows user can potentially access data while the app is open; local encryption protects data at rest, not against a fully compromised user session.
- Telethon automation carries Telegram account-restriction risk. Compliance guardrails in this architecture are mandatory, not optional features.

## 10. Out of scope for the first release

- Cloud sync, multi-device sync, and hosted accounts.
- Telegram bot notifications or Telegram Mini App hosting.
- Proxy rotation or any rate-limit bypass.
- Parallel joining across accounts (V2 supports multiple accounts with isolated data but still joins sequentially).
- macOS/Linux installers or Windows ARM64 builds.
- Auto-update delivery (manual installer upgrades preserve user data).

## 11. Related documents

- [Backend guide](backend.md)
- [Desktop guide](desktop.md)
- [Development guide](development.md)
- [ADR 0001: Local-first Windows desktop architecture](decisions/0001-local-first-desktop-architecture.md)
- [Repository README](../README.md)
