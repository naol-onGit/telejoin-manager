# Desktop Guide (Milestones 3-9 + V2)

**Status:** V1 Milestone 9 complete; V2 desktop slice implemented and locally packaged/verified (multi-account workspace, link library, batch queue preview/add, account-scoped dashboard/history, app-level Telegram credentials, main-process private-link copy). Clean-machine/Windows Sandbox validation remains a manual release gate.
**Scope:** Electron main process, secure preload bridge, validated IPC, backend process supervision, React startup/diagnostics/dashboard shell, dashboard analytics, app-level Telegram credentials, multi-account sign-in/management, Link library extraction/validation/override/copy, intelligent batch queue preview/add, persistent queue screen with explicit start confirmation, live progress and warned CSV export, account-scoped history with search/filter/export, settings screen with theme, notification preferences and confirmed local-data deletion, native Windows notifications, automated tests, and the packaged Windows installer (PyInstaller backend bundle + electron-builder/NSIS).

The renderer only displays real backend state and queue/history data returned by the local backend. Starting the queue sends confirmed join requests sequentially through the local backend; the UI asks for explicit confirmation first and then polls the queue while it is running. Electron main watches queue transitions and raises native Windows notifications according to the saved preferences, without exposing any filesystem or shell capability to the renderer.

## 1. Process model

```text
Electron main process (electron/main.ts -> dist-electron/main.js)
  ├── single-instance lock, one hardened BrowserWindow
  ├── BackendManager (electron/backend/backend-manager.ts)
  │     └── spawns backend\.venv\Scripts\python.exe backend\run_backend.py (dev)
  │         or resources\backend\telejoin-backend.exe (packaged)
  │         stdio: ["pipe","pipe","pipe"], windowsHide: true
  ├── BackendClient: authenticated HTTP calls to 127.0.0.1:<random port>
  ├── QueueNotificationWatcher (electron/notifications.ts): polls every active account queue + settings, raises native Notifications
  ├── CSV save dialog writer, main-process clipboard copy, and safe data-directory reset (electron/data-reset.ts)
  ├── IPC handlers (electron/ipc/register-ipc.ts) with sender validation
  └── electron.log writer (electron/logger.ts)

Preload (electron/preload.ts -> dist-electron/preload.js)
  └── self-contained, sandbox-compatible; exposes window.telejoin.system, .telegram, .accounts, .links, .queue, .history, .dashboard, and .settings

Renderer (frontend/, React + TypeScript + Tailwind, sandboxed)
  ├── loading screen
  ├── failure diagnostics screen: Retry / Open logs folder / Exit
  ├── sidebar account switcher (real accounts plus read-only "Legacy V1 data" when present)
  ├── dashboard with live backend, selected-account summary, queue summary, and account-scoped analytics
  ├── Telegram accounts screen: app-level API credentials, account list, add/reconnect wizard (phone -> code -> 2FA), verify/disconnect/remove
  ├── Link library screen: extract preview/add links, filter/search/page library, validate, manual override, copy masked links via main, remove
  ├── Queue screen: account-scoped status/counts/lifecycle, batch preview/add from link library, retry/remove items, confirmed CSV export
  ├── History screen: account-scoped newest-first activity with search, event filter, paging, confirmed CSV export
  └── Settings screen: theme, notification preferences, confirmed delete-all-local-data
```

## 2. Files

| File | Purpose |
|---|---|
| `electron/main.ts` | App lifecycle, single-instance lock, window creation and hardening, session permissions, startup, shutdown, native notifications wiring, CSV save dialog, delete-all-local-data orchestration, smoke-test hook |
| `electron/preload.ts` | `contextBridge.exposeInMainWorld("telejoin", ...)`; no imports besides `electron`; exposes both V1-compatible and V2 account/link/queue/history/dashboard methods |
| `electron/ipc/channels.ts` | IPC channel name constants for all namespaces |
| `electron/ipc/register-ipc.ts` | `ipcMain.handle` handlers, sender validation, credentials/account/link/batch/queue/history/settings input validation, confirmation gates for start/export/delete, main-process clipboard copy returning metadata only |
| `electron/ipc/url-policy.ts` | Pure renderer URL and network-request allow rules (no Electron imports, unit tested in Node) |
| `electron/e2e.ts` | Unpackaged E2E scenario executed inside the sandboxed renderer against the real preload/IPC/backend stack |
| `electron/notifications.ts` | `QueueNotificationWatcher`: polls every active Telegram account queue (V2) or the V1-compatible queue fallback plus settings, detects completion/pause/attention transitions, respects preferences, uses safe labels |
| `electron/data-reset.ts` | Pure-safe `isSafeDataDirectory` / `resetDataDirectory` validation and children-only deletion |
| `electron/backend/types.ts` | `BackendState`, `BackendFailure`, `AppStatePayload` |
| `electron/backend/backend-locator.ts` | Resolves the dev Python command or packaged executable |
| `electron/backend/backend-client.ts` | Health, shutdown, V1-compatible Telegram/queue/history/dashboard/settings, and V2 credentials/accounts/links/batch/scoped queue/history/dashboard API calls with `X-TeleJoin-Token`; strict parsers and `{ ok, data } | { ok, error }` results |
| `electron/backend/backend-manager.ts` | Spawn, stdin handshake, stdout event parsing, readiness polling, stderr tail, redaction, stop/kill; `getClient()` returns the authenticated client only while ready |
| `electron/logger.ts` | JSON-lines `logs\electron.log` (sync append, rotates at 1 MB) |
| `electron/tsconfig.json` | Emits CommonJS to `dist-electron\` |
| `frontend/vite.config.mts` | Vite + React + Tailwind v4, CSP injection (dev vs production), `base: "./"` |
| `frontend/index.html` | CSP placeholder `__TELEJOIN_CSP__`, root element |
| `frontend/src/App.tsx` | Startup/failure/dashboard screens, sidebar navigation with account switcher, accounts/links/queue/history/settings/dashboard wiring, account selection persistence, theme application |
| `frontend/src/AccountsScreen.tsx` | App-level Telegram API credentials status/save/remove, account list, add/reconnect wizard (phone/code/2FA), verify/disconnect/remove confirmations |
| `frontend/src/LinksScreen.tsx` | Link extraction preview/add, library list with search/filter/status counts/paging, validate, override, remove, main-process copy |
| `frontend/src/TelegramScreen.tsx` | Retained V1-compatible Telegram sign-in screen (legacy API) |
| `frontend/src/AddLinksScreen.tsx` | Retained V1-compatible Add links screen (legacy API) |
| `frontend/src/QueueScreen.tsx` | Account-scoped queue status/counts/lifecycle, batch link selection/preview/add, item retry/remove, confirmed CSV export, read-only legacy mode |
| `frontend/src/HistoryScreen.tsx` | Account-scoped or V1-fallback paginated activity list with search, event-type filter, confirmation CSV export |
| `frontend/src/SettingsScreen.tsx` | Theme cards, notification toggles, save/reload, delete-all-local-data confirmation modal |
| `frontend/src/ui.tsx` | Shared small components: error/notice alerts, screen header, stat pills, history event labels, formatters |
| `frontend/src/index.css` | Tailwind import plus light-theme CSS variable overrides |
| `frontend/src/types/telejoin.d.ts` | Types for `window.telejoin` (system, telegram, accounts, links, queue, history, dashboard, settings V1 + V2 APIs and payloads) |
| `electron-builder.yml` | electron-builder configuration: app metadata, asar packaging, bundled backend extraResources, NSIS per-user installer options |
| `installer/nsis/installer.nsh` | Custom NSIS page after the directory page for the optional desktop shortcut; silent installs keep the default (checked) |
| `installer/icons/app.ico` | Generated multi-size application/installer icon |
| `backend/telejoin-backend.spec` | PyInstaller one-directory backend bundle (migrations, CA certificates, hidden imports) |
| `scripts/generate_icon.py` | Regenerates `installer/icons/app.ico` with the Python standard library |
| `scripts/build_release.ps1` | Release build script: typecheck, app build, PyInstaller, electron-builder, SHA-256 checksum |
| `scripts/verify_packaged.py` | Local packaged verification: checksum/layout, packaged backend fresh + V1→V2 upgrade, packaged Electron fresh + V1-upgrade launch with redirected data dirs |

Compiled preload files live in the repository root `dist-electron\` (ignored by Git), not inside `electron/`, so `electron/` stays source-only.

## 3. Window and renderer hardening

- `contextIsolation: true`, `sandbox: true`, `nodeIntegration: false`, `nodeIntegrationInWorker: false`, `nodeIntegrationInSubFrames: false`, `webviewTag: false`, `webSecurity: true`, `allowRunningInsecureContent: false`, `navigateOnDragDrop: false`.
- `devTools` is enabled only in unpackaged builds.
- `setWindowOpenHandler` denies every new window, including for any web contents created later.
- `will-navigate`, `will-redirect`, and `will-frame-navigate` block any URL that is not the single allowed renderer URL (dev server origin, or the exact `index.html` file URL).
- `will-attach-webview` is prevented.
- Session permission requests, permission checks, and device permissions all return `false` (no camera, microphone, notifications, geolocation, USB, etc.).
- The application menu is removed.
- CSP is injected into `index.html` at build time by a small Vite plugin:
  - **Production:** `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`.
  - **Development:** adds `'unsafe-inline'` scripts and `ws://127.0.0.1:5173` for Vite's React refresh and HMR only.
- The renderer makes no network requests. All backend access goes through IPC, so the production CSP forbids connections entirely.
- Defense in depth behind the CSP: `session.defaultSession.webRequest.onBeforeRequest` cancels every `http:`, `https:`, `ws:`, and `wss:` request in production. During development only the Vite origin and its matching local WebSocket are allowed.

## 4. Preload API and IPC

`window.telejoin.system`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `getState()` | `system:get-state` | Returns `AppStatePayload`; first call marks the renderer ready (used by the smoke test) |
| `retryBackend()` | `system:retry-backend` | Calls `manager.start()`, resolves with the resulting payload |
| `openLogsFolder()` | `system:open-logs-folder` | `shell.openPath(logsDir)`; returns `{ ok, error }` |
| `quit()` | `system:quit` | Schedules the normal graceful shutdown |
| `onBackendState(listener)` | `system:backend-state` (main -> renderer push) | Returns an unsubscribe function |

`window.telejoin.telegram`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `getStatus()` | `telegram:get-status` | `GET /api/v1/telegram/account` |
| `verifyAccount()` | `telegram:verify-account` | `POST /api/v1/telegram/account/verify` |
| `startAuth({ apiId, apiHash, phone })` | `telegram:start-auth` | Validates input, then `POST /api/v1/telegram/auth/start` |
| `submitCode(code)` | `telegram:submit-code` | Validates non-empty string up to 16 chars, then `POST /api/v1/telegram/auth/verify-code` |
| `submitPassword(password)` | `telegram:submit-password` | Validates non-empty string up to 256 chars, then `POST /api/v1/telegram/auth/verify-password` |
| `cancelAuth()` | `telegram:cancel-auth` | `POST /api/v1/telegram/auth/cancel` |
| `logout()` | `telegram:logout` | `POST /api/v1/telegram/logout` |
| `getCredentials()` | `telegram:get-credentials` | `GET /api/v1/telegram/credentials`; returns only `{ configured }` (never raw values) |
| `saveCredentials({ apiId, apiHash })` | `telegram:save-credentials` | Validates numeric API ID and non-empty API hash (no unknown fields), then `PUT /api/v1/telegram/credentials`; raw values are never logged or returned |
| `deleteCredentials()` | `telegram:delete-credentials` | `DELETE /api/v1/telegram/credentials` |

`window.telejoin.accounts`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `list()` | `accounts:list` | `GET /api/v1/accounts` (includes the hidden read-only `legacy_v1` account when present) |
| `startAuth({ phone, accountId? })` | `accounts:start-auth` | Validates phone (≤ 64 chars) and optional positive integer account ID, then `POST /api/v1/accounts/auth/start` |
| `submitCode(code)` | `accounts:submit-code` | Validates non-empty code ≤ 16 chars, then `POST /api/v1/accounts/auth/verify-code` |
| `submitPassword(password)` | `accounts:submit-password` | Validates non-empty password ≤ 256 chars, then `POST /api/v1/accounts/auth/verify-password` |
| `cancelAuth()` | `accounts:cancel-auth` | `POST /api/v1/accounts/auth/cancel` |
| `verify(accountId)` | `accounts:verify` | Validates positive integer account ID, then `POST /api/v1/accounts/{id}/verify` |
| `disconnect(accountId)` | `accounts:disconnect` | Validates account ID, then `POST /api/v1/accounts/{id}/disconnect` |
| `remove(accountId)` | `accounts:remove` | Validates account ID, then `DELETE /api/v1/accounts/{id}` |

`window.telejoin.links`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `list(accountId, query)` | `links:list` | Validates account ID and link filters (`status`, `accessRequirement`, `search` ≤ 120 chars, `includeRemoved`, `limit` 1–500 default 100, `offset` ≥ 0, no unknown keys), then `GET /api/v1/accounts/{id}/links` |
| `extract(accountId, text)` / `add(accountId, text)` | `links:extract` / `links:add` | Validates account ID and non-empty text ≤ 120,000 chars, then `POST /api/v1/accounts/{id}/links/extract` or `/links`; private invites stay masked |
| `get(accountId, linkId)` | `links:get` | Validates both IDs, then `GET /api/v1/accounts/{id}/links/{linkId}` |
| `validate(accountId, linkId)` | `links:validate` | Validates both IDs, then `POST /api/v1/accounts/{id}/links/{linkId}/validate` |
| `override(accountId, linkId, { status, note })` | `links:override` | Validates IDs plus allowed manual status (or `null` to clear) and note ≤ 500 chars, then `PUT /api/v1/accounts/{id}/links/{linkId}/override` |
| `remove(accountId, linkId)` | `links:remove` | Validates both IDs, then `DELETE /api/v1/accounts/{id}/links/{linkId}` (soft removal) |
| `copy(accountId, linkId)` | `links:copy` | Validates both IDs, resolves the real URL from the backend, writes it to the Electron clipboard in main, and returns only `{ linkId, linkType, copied: true }`; plaintext invite URLs never reach the renderer, logs, or history. Clipboard failure returns `clipboard_unavailable` |

`window.telejoin.queue` (V1-compatible methods above plus account-scoped methods):

| Method | Channel | Main-process behavior |
|---|---|---|
| `getAccount(accountId)` | `queue:get-account` | `GET /api/v1/accounts/{id}/queue` |
| `previewBatch(accountId, linkIds)` | `queue:preview-batch` | Validates account ID and 1–5000 positive integer link IDs (duplicates preserved so the backend can report `duplicate_batch`), then `POST /api/v1/accounts/{id}/queue/batch/preview` |
| `addBatch(accountId, linkIds)` | `queue:add-batch` | Same validation, then `POST /api/v1/accounts/{id}/queue/batch`; only eligible/approval-required links are added |
| `startAccount(accountId, confirmed)` / `pauseAccount(accountId)` / `resumeAccount(accountId)` / `stopAccount(accountId)` | `queue:*-account` | Validates account ID; start also requires raw IPC argument `true` (`confirmation_required` otherwise), then calls the matching `/api/v1/accounts/{id}/queue/*` endpoint |
| `retryAccountItem(accountId, itemId)` / `removeAccountItem(accountId, itemId)` | `queue:retry-account-item` / `queue:remove-account-item` | Validates both IDs, then `/api/v1/accounts/{id}/queue/items/{itemId}` |
| `clearAccountCompleted(accountId)` | `queue:clear-account-completed` | `POST /api/v1/accounts/{id}/queue/clear-completed` |
| `exportAccountCsv(accountId, confirmed)` | `queue:export-account` | Validates account ID and requires raw confirmation `true`; writes the backend CSV via the main-process save dialog with the same plaintext-invite warning as V1 |

`window.telejoin.queue` V1 methods:

| Method | Channel | Main-process behavior |
|---|---|---|
| `get()` | `queue:get` | `GET /api/v1/queue` |
| `previewLinks(text)` | `queue:preview-links` | Validates non-empty string ≤ 120,000 chars, then `POST /api/v1/queue/links/preview` |
| `addLinks(text)` | `queue:add-links` | Validates non-empty string ≤ 120,000 chars, then `POST /api/v1/queue/links` |
| `start(confirmed)` | `queue:start` | Requires the raw IPC argument to be boolean `true` (`validateQueueStartConfirmation`); rejects everything else with `confirmation_required`, otherwise `POST /api/v1/queue/start` with `{"confirmed": true}` |
| `pause()` | `queue:pause` | `POST /api/v1/queue/pause` |
| `resume()` | `queue:resume` | `POST /api/v1/queue/resume` |
| `stop()` | `queue:stop` | `POST /api/v1/queue/stop` |
| `retryItem(itemId)` | `queue:retry-item` | Validates positive integer ID (1–2,147,483,647), then `POST /api/v1/queue/items/{id}/retry` |
| `removeItem(itemId)` | `queue:remove-item` | Validates positive integer ID, then `DELETE /api/v1/queue/items/{id}` |
| `clearCompleted()` | `queue:clear-completed` | `POST /api/v1/queue/clear-completed` |
| `exportCsv(confirmed)` | `queue:export` | Requires the raw IPC argument to be boolean `true` (`validateQueueExportConfirmation`); otherwise `confirmation_required`. Calls `POST /api/v1/queue/export` with `{"confirmed": true}`, then writes the CSV through the main-process save dialog and returns `{ saved, filePath, rowCount, truncated, includesPlaintextInvites }` |

`window.telejoin.history`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `list({ limit, offset, query, eventType })` | `history:list` | Validates `limit` 1–200 (default 50), `offset` ≥ 0 (default 0), optional `query` ≤ 120 chars, optional `eventType` ≤ 64 chars, then `GET /api/v1/history?limit=&offset=&query=&event_type=` |
| `exportCsv({ confirmed, query, eventType })` | `history:export` | Requires `confirmed === true` plus valid optional filters (`validateHistoryExportInput`); calls `POST /api/v1/history/export`, then saves via the main-process save dialog and returns `{ saved, filePath, rowCount, truncated, includesPlaintextInvites }` |
| `listAccount(accountId, query)` | `history:list-account` | Validates account ID and the same history query rules, then `GET /api/v1/accounts/{id}/history` |
| `exportAccountCsv(accountId, { confirmed, query, eventType })` | `history:export-account` | Validates account ID, confirmation, and filters, then `POST /api/v1/accounts/{id}/history/export` through the main-process save dialog |

`window.telejoin.dashboard`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `get()` | `dashboard:get` | `GET /api/v1/dashboard` (V1-compatible owner resolution) |
| `getAccount(accountId)` | `dashboard:get-account` | Validates account ID, then `GET /api/v1/accounts/{id}/dashboard` |

`window.telejoin.settings`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `get()` | `settings:get` | `GET /api/v1/settings` |
| `update(input)` | `settings:update` | Validates the complete camelCase settings object (`theme` in `system`/`dark`/`light`, strict booleans for the three notification flags, no unknown keys) with `validateSettingsUpdate`, then `PUT /api/v1/settings` with snake_case JSON |
| `deleteAllLocalData(confirmed)` | `settings:delete-all-local-data` | Requires the raw IPC argument to be boolean `true` (`validateDeleteAllLocalDataConfirmation`); stops the backend, clears Chromium storage/cache, safely removes the data-directory children, returns `{ removed, failed }`, and schedules app exit. The renderer never supplies a path |

Every Telegram, accounts, links, queue, history, dashboard, and settings method resolves with `{ ok: true, data }` or `{ ok: false, error }`, where `error` is `{ code, message, hint, retryAfter, status }`. When the backend is not ready, handlers return `backend_unavailable`. Input shapes are validated again in the main process before contacting the backend; API hashes, codes, passwords, and pasted link text are passed through in memory only and never logged by Electron. Malformed or unsupported IPC arguments return `invalid_request` without contacting the backend. The account-scoped start/export methods re-check the raw confirmation argument in main, so even a compromised renderer cannot start or export without confirmation; the legacy audit account is read-only and all its mutation attempts are rejected by the backend (`legacy_account_read_only`).

CSV exports are never written by the renderer: Electron main checks the backend-provided filename (basename only, `[A-Za-z0-9._-]+.csv`), opens a native Save dialog, writes the returned content, and logs only the filename and byte count. Export filename/content never appear in logs or in the renderer's filesystem access (the renderer has none).

Sender validation: every `ipcMain.handle` call must come from the main window's `webContents`, from its top-level `mainFrame`, and the frame URL must match the allowed renderer location (`isTrustedSender` in `register-ipc.ts`). Anything else throws `Unauthorized IPC sender`.

The token and backend port never reach the renderer. The renderer only receives the sanitized state payload:

```ts
interface AppStatePayload {
  backend: BackendState;   // phase, version, pid, port, schemaRevision, databaseStatus, startedAt, failure
  appVersion: string;
  isPackaged: boolean;
  dataDir: string;
  logsDir: string;
  platform: string;
}
```

`BackendState.failure` contains `code`, `message`, `hint`, `exitCode`, and up to 20 redacted `stderrTail` lines.

## 5. BackendManager lifecycle

States: `stopped` -> `starting` -> `ready` -> `stopping` -> `stopped`, or `starting`/`ready` -> `failed` (failed can be retried via `start()`).

Startup sequence:

1. Generate a random 48-byte base64url token per launch (`tokenFactory` can override it in tests).
2. Build a clean environment from `process.env` minus `TELEJOIN_TOKEN`, `TELEJOIN_DATA_DIR`, `TELEJOIN_LOG_LEVEL`, `TELEJOIN_BACKUP_KEEP`, `TELEJOIN_PYTHON`, and `ELECTRON_RUN_AS_NODE`; set `PYTHONUNBUFFERED`, `PYTHONIOENCODING=utf-8`, `PYTHONUTF8=1`.
3. Spawn with `windowsHide: true` and piped stdin/stdout/stderr.
4. Write one JSON line to stdin: `{"token":"...","data_dir":"..."}`. The pipe stays open.
5. Parse stdout line by line as JSON events: `ready` (port, version, pid) or `startup_failed` (code, optional message).
6. On `ready`, poll `GET /api/v1/health` with the token (up to 4 attempts, 250/500/750 ms backoff, 3 s per request). Require `status === "ok"` and `database.status === "ok"`.
7. Emit `ready` with version, schema revision, port, PID, and start time.

Failure codes and hints shown in the diagnostics screen:

| Code | Meaning |
|---|---|
| `locator_failed` | Backend script, venv Python, or packaged executable not found |
| `spawn_failed` | Operating system refused to start the process (or spawn emitted an error) |
| `startup_failed_event` | Backend printed `startup_failed` (exit code 2 = handshake/config; others = startup failure) |
| `startup_timeout` | No ready event within `startupTimeoutMs` (30 s in the app) |
| `exited_early` | Process exited before becoming ready |
| `health_failed` | Ready event arrived but the authenticated health check never passed |
| `crashed` | Process exited unexpectedly after being ready |

Shutdown sequence (`manager.stop()`):

1. If ready, `POST /api/v1/system/shutdown` with the token (best effort; failures are logged).
2. Close stdin, which also triggers the backend's parent-pipe watcher.
3. Wait up to `shutdownTimeoutMs` (10 s in the app) for exit.
4. If the process is still alive, log a warning and kill the process tree (`taskkill /pid <pid> /T /F` on Windows, `SIGKILL` elsewhere), then wait up to 5 s more.

Log handling: every stderr line is redacted (the launch token is replaced with `[REDACTED]`), kept in a bounded 40-line buffer (last 20 shown in failures), and forwarded to `logs\electron.log` as `[backend] ...`. Unknown stdout lines are logged as warnings without their content; the backend never prints the token on stdout.

`stop()` is idempotent and concurrent callers share one promise. `start()` called while starting returns the in-flight promise; called while stopping waits for the stop to finish first.

## 6. Application shutdown

`requestQuit(reason, exitCode)` is guarded so only one shutdown runs. It awaits `manager.stop()`, destroys the window if present, logs `Shutdown complete`, and calls `app.exit(exitCode)`.

Triggers:

- Window close button (`close` event is prevented; shutdown starts).
- `Exit` button in the renderer (`system:quit`).
- `before-quit` (if something calls `app.quit()`).
- `window-all-closed`.
- `SIGINT` / `SIGTERM`.

If Electron crashes or is killed, the OS closes the stdin pipe and the backend's parent-pipe watcher exits it, so no Python process is orphaned.

### Delete all local data

`settings.deleteAllLocalData(true)` (only after the Settings modal's acknowledgment checkbox) runs `deleteAllLocalData()` in main: stop the notification watcher, `manager.stop()`, `session.defaultSession.clearStorageData()` / `clearCache()`, then `resetDataDirectory(dataDir)`. `isSafeDataDirectory` rejects non-strings, empty/whitespace/relative paths, drive roots, the user's home directory, ancestors of the home directory, shallow paths, paths whose basename is not exactly `TeleJoinManager`, and an existing target that is a symlink/junction or not a directory; `resetDataDirectory` validates the raw argument before `path.resolve` (so an empty path can never resolve to the working directory), removes only direct children of the application data directory (symlinks unlinked, directories recursively), and returns counts. Main sets a pending-reset flag, schedules `requestQuit("delete-all-data")`, and the shutdown path runs one final cleanup pass before `app.exit(0)`. CSV files saved elsewhere are untouched. A missing data directory is treated as empty.

## 7. Data locations at runtime

| Path | Contents |
|---|---|
| `%LOCALAPPDATA%\TeleJoinManager\database\telejoin.db` | SQLite database |
| `%LOCALAPPDATA%\TeleJoinManager\logs\backend.log` | Backend JSON logs |
| `%LOCALAPPDATA%\TeleJoinManager\logs\electron.log` | Electron main JSON logs (including redacted backend stderr) |
| `%LOCALAPPDATA%\TeleJoinManager\electron\` | Chromium profile/cache (`app.setPath("userData", ...)`) |
| `%LOCALAPPDATA%\TeleJoinManager\sessions\telegram.session.enc` | Primary/migrated account Telethon `StringSession`, encrypted with AES-256-GCM |
| `%LOCALAPPDATA%\TeleJoinManager\sessions\account-<id>.session.enc` | Additional account sessions, each encrypted independently with AES-256-GCM |
| `%LOCALAPPDATA%\TeleJoinManager\config\session.key` | Random AES-256 key wrapped with Windows DPAPI (current user) |
| `%LOCALAPPDATA%\TeleJoinManager\config\telegram_credentials.enc` | App-level encrypted Telegram API ID and API hash |
| `%LOCALAPPDATA%\TeleJoinManager\backups\` | Timestamped pre-migration database backups (newest 5 kept) plus the pinned `backups\pre-v2\` bundle |

The persistent queue, its items, activity history, and app settings (`app_settings` row `app_preferences`) are stored in `database\telejoin.db`; V1 created those tables in `0001_initial`, and V2 Phase 2A adds account ownership in `0002_v2_account_ownership` with a backward-compatible backfill. V2 also adds an `account_settings` table as a schema foundation, but current theme/notification preferences remain app-level via `app_settings`; no per-account settings API/UI is wired yet. Private invite URLs exist there only as AES-256-GCM ciphertext; duplicate detection uses keyed HMAC fingerprints. CSV exports are never stored in the data folder by the app; the main-process save dialog writes them to a user-chosen location outside it (and the History/Queue UI warns that they are plaintext).

There is no plaintext Telegram `.session` file. If `config\session.key` is missing or belongs to another Windows user, encrypted files cannot be read and the backend reports `storage_error`; it never silently creates a replacement key over existing data.

Unpackaged builds only: `TELEJOIN_DATA_DIR_OVERRIDE` points the app at another data directory (used by the smoke test). It is ignored in packaged builds.

## 8. Renderer screens

- **Loading:** shield icon, spinner, "Checking the local service and database...".
- **Failure diagnostics:** error message, hint, error code, exit code, logs folder path, scrollable recent backend output (redacted), and Retry / Open logs folder / Exit buttons. Retry calls `retryBackend()` and the screen switches back to Loading as soon as the `starting` state arrives.
- **Sidebar account switcher:** lists every account returned by `accounts.list()` plus the hidden read-only **Legacy V1 data** account when V1 data was migrated. The selected account is persisted in renderer local storage, defaults to a connected real Telegram account when available, and scopes Dashboard, Link library, Queue, and History. A read-only banner disables every mutation for the legacy account while keeping review/copy/export available.
- **Dashboard:** real values only — backend version, schema revision, database status, loopback port, process ID, start time, data folder, logs folder, the selected Telegram account summary card (Manage account), an invitation queue summary card (status, total, pending, items needing attention, **Open queue**, **Open link library**), a "What happens next" list, and a **Dashboard analytics** card with refresh and history links. Analytics cards show total links, finished, successful, success rate, needs attention, pending, processed/joined/events in the last 7 days, history total, last activity, current queue status, and the 5 most recent events. Analytics load from `GET /api/v1/accounts/{id}/dashboard` for the selected account (V1 `GET /api/v1/dashboard` fallback when no account exists) and refresh when opening the dashboard, switching accounts, or after queue changes.
- **Telegram accounts:** reachable from the sidebar or dashboard. Shows app-level Telegram API credentials status (Configured / Not configured) with API ID + password-masked API hash inputs to save/replace and a button to remove them; raw values are never shown again. Lists real accounts (legacy hidden) with connection status, masked phone, user ID, connected/last-verified timestamps, and **Use account**, **Verify**, **Disconnect** (inline confirmation), **Reconnect** (when disconnected), and **Remove** (inline confirmation). **Add account** opens a phone → code → 2FA wizard; reopen it from a disconnected account to reconnect that account ID. Errors display the structured message, hint, code, and any FloodWait delay.
- **Link library:** reachable from the sidebar. Paste message text/links and **Extract preview** or **Add to library**; review entries show index, masked display, kind, errors, and status badges (Ready, Added, Already in library, Duplicate in batch, Invalid) with summary pills. The collected-links list supports status count pills, search (≤ 120 chars), effective-status and access filters, include-removed, paging, and **Refresh**. Each row shows masked display, kind, effective status, access requirement, manual override, validation evidence, community, timestamps, and **Validate**, **Copy** (main-process clipboard; UI only reports copied), **Override** (manual status + optional note ≤ 500 chars, save/clear), and **Remove** (inline confirmation). Legacy read-only mode disables all mutations and editing while allowing review and copy.
- **Queue:** account-scoped queue status card (Idle, Running, Paused, Stopped, Completed) with timestamps and state-appropriate controls: **Start** (confirmation modal), **Pause**, **Resume**, **Stop**, **Clear finished (N)**, and **Open link library**. A **batch builder** lists collected links from the selected account's library; selected link IDs are sent to `queue.previewBatch`, and the preview shows per-link outcomes (`eligible`, `approval_required`, `needs_validation`, `already_member`, `invalid`, `expired`, `unavailable`, `duplicate_batch`, `duplicate_queue`, `already_queued`, `missing`) plus summary counts. **Add eligible links** calls `queue.addBatch` only from a fresh preview and shows the added summary. Start and Resume require a connected account for real accounts; the read-only legacy account disables every mutation but still allows CSV export. While running, queue state polls every 1.5 seconds (latest request wins). Pause/Stop let the current Telegram call finish.

  Per-status count tiles cover Pending, Processing, Joined, Already joined, Approval required, Rate limited, Failed, Invalid, and Expired. The item list shows order, masked/plain display, kind badge, status badge, community info, error, retry time, attempts, timestamps, and **Retry** / **Remove**. **Export CSV** opens the plaintext-invite warning modal; after confirmation the renderer calls `queue.exportAccountCsv(accountId, true)` (or V1 `exportCsv(true)` when no account is selected). The result notice reports saved/canceled state, row count, truncation, and plaintext-invite inclusion.
- **History:** account-scoped newest-first activity (`history.listAccount` / `history.exportAccountCsv`, with V1 fallback when no account is selected) with human event labels including V2 account, link, override, validation, removal, and batch events. Search (≤ 120 chars), event-type filter, paging, refresh, load more, empty-state link to the Link library, and confirmed plaintext-warning CSV export with the currently applied filters. Invite codes/secrets never appear.
- **Settings:** app-level preferences: theme cards (`System`, `Dark`, `Light`), three notification toggles, **Save settings**, **Refresh**, and dangerous **Delete all local data** with acknowledgment checkbox and confirmation. After deletion succeeds the main process exits the app; errors show inline.
- **Bridge unavailable:** shown if `window.telejoin` is missing or `getState()` rejects.
- **V1 screens retained:** `TelegramScreen.tsx` and `AddLinksScreen.tsx` remain in the tree for V1 compatibility/e2e history but the V2 sidebar routes to Accounts and Link library.

The dashboard's "Local service connected" badge appears only when `backend.phase === "ready"`. If the backend crashes later, the push event moves the app to the diagnostics screen with code `crashed` and Retry available. Accounts load on backend ready, queue and dashboard state reset and reload when the active account changes, settings load on readiness, and actions update their relevant state directly. The sidebar enables Dashboard, Telegram accounts, Link library, Queue, History, and Settings.

### Native notifications

While the backend is ready, Electron main runs `QueueNotificationWatcher` (default poll every 2.5 s; first snapshot seeds comparisons without notifying). It lists active real Telegram accounts and polls each account's queue independently through the account-scoped endpoints (falling back to the V1-compatible `/queue` endpoint when only legacy/unscoped data exists). On transitions observed while the app is running it raises Electron `Notification` entries only if `notifications_enabled` is true and the corresponding flag (`notify_on_complete` / `notify_on_attention`) is enabled:

- Queue becomes `completed` → "Queue completed" with joined/already-joined/attention counts.
- Queue changes from `running` to `paused` → "Queue paused".
- An item newly becomes `failed`, `rate_limited`, `invalid`, `expired`, or `approval_required` (or its `rate_limited` retry time changes) → an attention notification.

Notification bodies use the community title when known or the item's safe display label (masked for private invites), plus safe error text; invite codes, hashes, and secrets are never passed to Windows. Clicking a notification restores and focuses the window. Backend errors during polling are ignored silently; notification failures are logged as warnings.

## 9. Scripts

| Script | What it does |
|---|---|
| `npm run typecheck` | TypeScript check of `electron/` (emit disabled) and `frontend/` |
| `npm run build:electron` | Compiles `electron/**/*.ts` to `dist-electron/` (CommonJS) |
| `npm run build:renderer` | `vite build frontend` -> `frontend/dist/` |
| `npm run build` | Both of the above |
| `npm start` | `npm run build` then `electron .` |
| `npm run dev` | Runs Vite on `127.0.0.1:5173` and, once it responds, builds Electron and launches it with `VITE_DEV_SERVER_URL` |
| `npm run test:unit` | Builds Electron code, then `node --test` on `tests/backend-*.test.cjs`, `tests/electron-preload.test.cjs`, `tests/electron-ipc.test.cjs`, `tests/notifications.test.cjs`, and `tests/data-reset.test.cjs` |
| `npm run test:smoke` | Builds everything, then runs the real Electron smoke test for the success path and the failure path |
| `npm run test:e2e` | Builds everything, then runs `tests/electron-e2e.cjs`: real Electron + real backend scenario driving the preload bridge and React UI, then scanning logs/data for secrets and orphans |
| `npm run build:backend` | Builds the PyInstaller one-directory backend bundle at `backend\build\dist\telejoin-backend\telejoin-backend.exe` |
| `npm run dist` | Runs `scripts\build_release.ps1`: typecheck, app build, backend bundle, electron-builder NSIS installer, and `release\TeleJoin-Manager-Setup.exe.sha256` |
| `npm run test:packaged` | Runs `scripts\verify_packaged.py` after `npm run dist`: checksum/layout, packaged backend fresh + V1→V2 upgrade, packaged Electron app fresh + V1 upgrade in isolated redirected data dirs |

`npm run dev` only allows a loopback `http://127.0.0.1:<port>` value in `VITE_DEV_SERVER_URL`; anything else is ignored and the built `frontend/dist/index.html` is loaded instead.

### Packaging and installer (Milestone 9 + V2)

`npm run dist` (or `.\scripts\build_release.ps1`) produces the Windows release under `release\`:

- `TeleJoin-Manager-Setup.exe` — NSIS assisted installer (x64), artifact name fixed by `electron-builder.yml`.
- `TeleJoin-Manager-Setup.exe.sha256` — lowercase SHA-256 hash followed by two spaces and the installer filename.
- `win-unpacked\` — unpacked app used for inspection; `resources\app.asar`, `resources\backend\telejoin-backend.exe`, and `resources\backend\_internal\` are present.

Installer behavior:

- Per-user install under `%LOCALAPPDATA%\Programs\TeleJoin Manager\` with no administrator elevation; per-machine install is disabled.
- Assisted UI with installation-directory choice, a custom page after the directory page with a **Create a desktop shortcut for TeleJoin Manager** checkbox (checked by default), Start Menu shortcut `TeleJoin Manager`, uninstaller entry under HKCU, and a launch-after-finish option.
- Silent install (`/S`) skips the custom page and keeps the default: Start Menu and desktop shortcuts are created. `QuietUninstallString` runs the uninstaller with `/currentuser /S`.
- The installer contains only application files, the frontend build, and the bundled backend; it contains no user data or Telegram session material.
- Upgrade/reinstall replaces application files; uninstall removes the application, shortcuts, and HKCU uninstall entry. Both preserve `%LOCALAPPDATA%\TeleJoinManager\` (`deleteAppDataOnUninstall: false`).
- The installer and executables are unsigned; Windows SmartScreen may show an unknown-publisher warning. Publish and verify the `.sha256` checksum with the installer.

Final V2 local package verification (`npm run test:packaged`) passed against `release\win-unpacked` and the bundled `telejoin-backend.exe`: installer checksum/layout; bundled `0001_initial_schema.py` + `0002_v2_account_ownership.py`; fresh packaged backend readiness, schema `0002_v2_account_ownership`, auth/health/accounts/credentials APIs, `/docs` 404, graceful shutdown, no token leak; packaged backend V1→V2 upgrade preserving account/queue/link/history/settings with the pinned `backups\pre-v2\` bundle; and packaged Electron app launches in fresh and V1-upgrade modes with redirected `LOCALAPPDATA`/`APPDATA`, readiness logs, graceful window close (exit 0), no orphaned backend, and no token in logs. The final V2 installer is 142.06 MB, SHA-256 `f0e5e0650fb7d97f85fcfebe6444700c2f6276f8faa2cbd9af0313ca68aed76b`; see [qa.md](qa.md) section 3 for exact results and the remaining clean-machine checklist (including re-running the NSIS install/upgrade/uninstall cycle on the V2 installer).

## 10. Automated tests

| Test | Coverage |
|---|---|
| `tests/backend-locator.test.cjs` | Packaged exe lookup/missing; dev venv lookup; `TELEJOIN_PYTHON` override and fallback; missing venv/script messages |
| `tests/backend-client.test.cjs` | Token header (never URL), health parsing and normalization, non-200 and malformed bodies, shutdown POST; Telegram methods: status parsing, snake_case auth payloads, code/password endpoints, structured FloodWait errors, connection failure errors, cancel/logout endpoints, malformed success payload rejection; V1 queue/history/settings/dashboard/export methods; V2 credentials GET/PUT/DELETE and validation, account list/auth lifecycle/verify/disconnect/remove and validation, collected-link list/extract/add/get/validate/override (including clear)/remove/copy and malformed payload rejection, batch preview/add outcomes, account-scoped queue lifecycle/retry/remove/clear/export, account history/dashboard/export, and invalid-input rejection without fetch |
| `tests/backend-manager.test.cjs` | Real Python backend: handshake, health, files created, token absent from logs, graceful stop, process gone, restart. Failure modes: locator, spawn, early exit with code, `startup_failed` event, startup timeout + kill + token redaction, unhealthy health endpoint. Fake backend: stdin handshake contents, env token stripping, shutdown endpoint, crash detection, retry |
| `tests/electron-preload.test.cjs` | Compiled preload only requires `electron`, channel names match `channels.ts`, exposes `telejoin` via `contextBridge`, channels are unique and namespaced including `accounts:` / `links:`, queue start forwards the confirmation boolean to `queue:start`, export/delete and account-scoped confirmations are forwarded explicitly |
| `tests/electron-ipc.test.cjs` | Renderer URL allow rule and network-request policy; queue start/export and delete-all confirmations accept only boolean `true`; history export/query and settings update validation; V2 credentials, account auth-start, link query/override, and batch link ID validation (including duplicate preservation and length bounds); unknown-field rejection |
| `tests/notifications.test.cjs` | First snapshot seeds without notifying; completion, attention statuses, new rate-limit retry times, queue pause, preference toggles disabled, safe labels never private hashes, independent per-account queue watching, backend errors ignored |
| `tests/data-reset.test.cjs` | Removes every child while keeping the data directory and siblings, missing directory treated as empty, rejects unsafe/relative/empty paths, shallow/ancestor paths, wrong basenames, symlinks/junctions without touching targets or cwd, child-process cwd sentinel proves an empty path never deletes files in the process working directory |
| `tests/electron-smoke.cjs` | Real Electron. Success path: backend ready, renderer loaded and called IPC, dashboard state valid, database/log files exist, Electron log shows readiness and graceful shutdown, backend log shows database ready and graceful stop, backend PID dead and no process references the data folder after exit. Failure path (`--failure`): broken backend yields exit code 1, report with `exited_early`, diagnostics content, and no orphans |

`tests/electron-e2e.cjs` (with `electron/e2e.ts`) runs the real built Electron app against the real Python backend in an unpackaged temporary data folder: preload allowlist (including `accounts`/`links`), no Node globals, CSP and blocked renderer network fetch, dashboard render, ready state, V1 + V2 confirmation gates, strict IPC rejection (including V2 account/batch/link validation), settings round-trip, link preview/add/duplicate masking, history filter/search, dashboard analytics updates, item removal, React sidebar navigation and theme application, secret scan of the entire data folder and logs, graceful shutdown, and orphan check.

`npm run test:unit` runs 105 tests (all passing); the manager's real-backend test and the two smoke runs take several seconds each because the Python venv starts slowly inside OneDrive. `npm run test:e2e` passes 37 checks, backend pytest passes 259 tests (253 fast subset, 1 third-party warning), and `npm run test:packaged` passes all five final-package checks.

## 11. Smoke-test and E2E modes

E2E mode is only active in unpackaged builds when `TELEJOIN_E2E_REPORT` is set. Once the renderer is ready and the backend is `ready`, main runs the scenario exported from `electron/e2e.ts` inside the sandboxed renderer via `executeJavaScript`, writes a JSON report with every check name/result plus backend state, logs `E2E scenario finished (ok=...)`, and exits with the scenario status. `tests/electron-e2e.cjs` launches Electron, supplies a temporary `TeleJoinManager` data folder, and validates the report, logs, secret absence, dead backend PID, and no PowerShell-visible orphan processes.

Smoke mode is only active in unpackaged builds when `TELEJOIN_SMOKE_REPORT` is set. The window stays hidden. Once the renderer has called `system:get-state` over IPC and the backend is `ready` or `failed`, main writes a JSON report to that path and performs the normal graceful shutdown, exiting with code 0 (ready) or 1 (failed). `tests/electron-smoke.cjs` orchestrates this, verifies exit codes, report contents, log files, dead PIDs, and runs a PowerShell `Win32_Process` check to be sure nothing still references the temporary data folder.

## 12. Troubleshooting (development)

- **`Renderer build not found`** — run `npm run build` first.
- **`Backend Python environment not found`** — create `backend\.venv` and install `backend\requirements-dev.txt` (see README).
- **`startup_timeout`** — first launch inside OneDrive can take 6–10 s; the timeout is 30 s. Check `logs\electron.log` and `logs\backend.log`.
- **Electron binary missing after `npm install`** — the postinstall download of the Electron zip (~150 MB) can fail or be very slow on a throttled network. Re-run `node node_modules\electron\install.js`, or use the mirror environment variables shown in `docs/development.md` section 1. The downloaded archive is always checked against `node_modules\electron\checksums.json`.
- **Smoke test says Electron failed to install** — same fix as above; unit tests do not need the Electron binary.

## 13. Not implemented yet (later milestones)

- Code signing for the installer/executables and automatic updates (Milestone 9 ships an unsigned installer with a SHA-256 checksum).
- True clean-machine validation must be completed manually in Windows Sandbox or a clean Windows VM using the checklist in [qa.md](qa.md); local packaged-app smoke checks are documented there. The final V2 NSIS installer should have its silent install/upgrade/uninstall cycle re-run as part of that pass.
- Per-account settings API/UI is not wired yet: theme and notification preferences are app-level (`app_settings`), while the `account_settings` table is a schema foundation. Telegram API credentials are also app-level by design.
- Removed accounts are soft-removed (sessions revoked, historical rows retained); there is no hard-delete/purge UI for account history.
- Adding real Telegram accounts requires app-level API credentials first; live account/link/join flows must be checked manually with accounts you own because automated tests never contact Telegram.
