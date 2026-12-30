# Desktop Guide (Milestones 3-9)

**Status:** Milestone 9 complete
**Scope:** Electron main process, secure preload bridge, validated IPC, backend process supervision, React startup/diagnostics/dashboard shell, dashboard analytics, Telegram account sign-in screen, Add links review screen, persistent queue screen with explicit start confirmation, live progress and warned CSV export, history screen with search/filter/export, settings screen with theme, notification preferences and confirmed local-data deletion, native Windows notifications, automated tests, and the packaged Windows installer (PyInstaller backend bundle + electron-builder/NSIS).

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
  ├── QueueNotificationWatcher (electron/notifications.ts): polls queue/settings, raises native Notifications
  ├── CSV save dialog writer and safe data-directory reset (electron/data-reset.ts)
  ├── IPC handlers (electron/ipc/register-ipc.ts) with sender validation
  └── electron.log writer (electron/logger.ts)

Preload (electron/preload.ts -> dist-electron/preload.js)
  └── self-contained, sandbox-compatible; exposes window.telejoin.system, .telegram, .queue, .history, .dashboard, and .settings

Renderer (frontend/, React + TypeScript + Tailwind, sandboxed)
  ├── loading screen
  ├── failure diagnostics screen: Retry / Open logs folder / Exit
  ├── dashboard with live backend, Telegram account, queue summary, and local analytics
  ├── Telegram account screen: credentials -> code -> 2FA -> connected -> verify/logout
  ├── Add links screen: paste up to 50 links, preview validation/duplicates, add to queue
  ├── Queue screen: status, counts, start/pause/resume/stop, clear finished, retry/remove items, CSV export
  ├── History screen: newest-first local activity with search, event filter, paging, CSV export
  └── Settings screen: theme, notification preferences, confirmed delete-all-local-data
```

## 2. Files

| File | Purpose |
|---|---|
| `electron/main.ts` | App lifecycle, single-instance lock, window creation and hardening, session permissions, startup, shutdown, native notifications wiring, CSV save dialog, delete-all-local-data orchestration, smoke-test hook |
| `electron/preload.ts` | `contextBridge.exposeInMainWorld("telejoin", ...)`; no imports besides `electron` |
| `electron/ipc/channels.ts` | IPC channel name constants |
| `electron/ipc/register-ipc.ts` | `ipcMain.handle` handlers, sender validation, Telegram/queue/history/settings input validation, confirmation gates for start/export/delete |
| `electron/ipc/url-policy.ts` | Pure renderer URL and network-request allow rules (no Electron imports, unit tested in Node) |
| `electron/e2e.ts` | Unpackaged E2E scenario executed inside the sandboxed renderer against the real preload/IPC/backend stack |
| `electron/notifications.ts` | `QueueNotificationWatcher`: polls queue/settings, detects completion/pause/attention transitions, respects preferences, uses safe labels |
| `electron/data-reset.ts` | Pure-safe `isSafeDataDirectory` / `resetDataDirectory` validation and children-only deletion |
| `electron/backend/types.ts` | `BackendState`, `BackendFailure`, `AppStatePayload` |
| `electron/backend/backend-locator.ts` | Resolves the dev Python command or packaged executable |
| `electron/backend/backend-client.ts` | Health, shutdown, Telegram, queue, history, dashboard, settings, and export API calls with `X-TeleJoin-Token`; strict parsers and `{ ok, data } | { ok, error }` results |
| `electron/backend/backend-manager.ts` | Spawn, stdin handshake, stdout event parsing, readiness polling, stderr tail, redaction, stop/kill; `getClient()` returns the authenticated client only while ready |
| `electron/logger.ts` | JSON-lines `logs\electron.log` (sync append, rotates at 1 MB) |
| `electron/tsconfig.json` | Emits CommonJS to `dist-electron\` |
| `frontend/vite.config.mts` | Vite + React + Tailwind v4, CSP injection (dev vs production), `base: "./"` |
| `frontend/index.html` | CSP placeholder `__TELEJOIN_CSP__`, root element |
| `frontend/src/App.tsx` | Startup/failure/dashboard screens, sidebar navigation, Telegram/queue/settings/dashboard loading, theme application |
| `frontend/src/TelegramScreen.tsx` | Telegram sign-in wizard, connected account view, verify and disconnect confirmation |
| `frontend/src/AddLinksScreen.tsx` | Bulk link textarea, review preview with validation/duplicate badges, add-to-queue summary |
| `frontend/src/QueueScreen.tsx` | Queue status card, per-status counts, lifecycle controls, item list with retry/remove, confirmed CSV export |
| `frontend/src/HistoryScreen.tsx` | Paginated activity list with search, event-type filter, confirmation CSV export |
| `frontend/src/SettingsScreen.tsx` | Theme cards, notification toggles, save/reload, delete-all-local-data confirmation modal |
| `frontend/src/ui.tsx` | Shared small components: error/notice alerts, screen header, stat pills, history event labels, formatters |
| `frontend/src/index.css` | Tailwind import plus light-theme CSS variable overrides |
| `frontend/src/types/telejoin.d.ts` | Types for `window.telejoin` (system, telegram, queue, history, dashboard, settings APIs and M7 payloads) |
| `electron-builder.yml` | electron-builder configuration: app metadata, asar packaging, bundled backend extraResources, NSIS per-user installer options |
| `installer/nsis/installer.nsh` | Custom NSIS page after the directory page for the optional desktop shortcut; silent installs keep the default (checked) |
| `installer/icons/app.ico` | Generated multi-size application/installer icon |
| `backend/telejoin-backend.spec` | PyInstaller one-directory backend bundle (migrations, CA certificates, hidden imports) |
| `scripts/generate_icon.py` | Regenerates `installer/icons/app.ico` with the Python standard library |
| `scripts/build_release.ps1` | Release build script: typecheck, app build, PyInstaller, electron-builder, SHA-256 checksum |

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

`window.telejoin.queue`:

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

`window.telejoin.dashboard`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `get()` | `dashboard:get` | `GET /api/v1/dashboard` |

`window.telejoin.settings`:

| Method | Channel | Main-process behavior |
|---|---|---|
| `get()` | `settings:get` | `GET /api/v1/settings` |
| `update(input)` | `settings:update` | Validates the complete camelCase settings object (`theme` in `system`/`dark`/`light`, strict booleans for the three notification flags, no unknown keys) with `validateSettingsUpdate`, then `PUT /api/v1/settings` with snake_case JSON |
| `deleteAllLocalData(confirmed)` | `settings:delete-all-local-data` | Requires the raw IPC argument to be boolean `true` (`validateDeleteAllLocalDataConfirmation`); stops the backend, clears Chromium storage/cache, safely removes the data-directory children, returns `{ removed, failed }`, and schedules app exit. The renderer never supplies a path |

Every Telegram, queue, history, dashboard, and settings method resolves with `{ ok: true, data }` or `{ ok: false, error }`, where `error` is `{ code, message, hint, retryAfter, status }`. When the backend is not ready, handlers return `backend_unavailable`. Input shapes are validated again in the main process before contacting the backend; API hashes, codes, passwords, and pasted link text are passed through in memory only and never logged by Electron. Malformed or unsupported IPC arguments return `invalid_request` without contacting the backend.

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
| `%LOCALAPPDATA%\TeleJoinManager\sessions\telegram.session.enc` | Telethon `StringSession`, encrypted with AES-256-GCM |
| `%LOCALAPPDATA%\TeleJoinManager\config\session.key` | Random AES-256 key wrapped with Windows DPAPI (current user) |
| `%LOCALAPPDATA%\TeleJoinManager\config\telegram_credentials.enc` | Encrypted Telegram API ID and API hash |
| `%LOCALAPPDATA%\TeleJoinManager\backups\` | Timestamped pre-migration database backups (newest 5 kept) |

The persistent queue, its items, activity history, and app settings (`app_settings` row `app_preferences`) are stored in `database\telejoin.db`; V1 created those tables in `0001_initial`, and V2 Phase 2A adds account ownership in `0002_v2_account_ownership` with a backward-compatible backfill. Private invite URLs exist there only as AES-256-GCM ciphertext; duplicate detection uses keyed HMAC fingerprints. CSV exports are never stored in the data folder by the app; the main-process save dialog writes them to a user-chosen location outside it (and the History/Queue UI warns that they are plaintext).

There is no plaintext Telegram `.session` file. If `config\session.key` is missing or belongs to another Windows user, encrypted files cannot be read and the backend reports `storage_error`; it never silently creates a replacement key over existing data.

Unpackaged builds only: `TELEJOIN_DATA_DIR_OVERRIDE` points the app at another data directory (used by the smoke test). It is ignored in packaged builds.

## 8. Renderer screens

- **Loading:** shield icon, spinner, "Checking the local service and database...".
- **Failure diagnostics:** error message, hint, error code, exit code, logs folder path, scrollable recent backend output (redacted), and Retry / Open logs folder / Exit buttons. Retry calls `retryBackend()` and the screen switches back to Loading as soon as the `starting` state arrives.
- **Dashboard:** real values only — backend version, schema revision, database status, loopback port, process ID, start time, data folder, logs folder, a Telegram account summary card (Connect account / Manage account), an invitation queue summary card (status, total, pending, items needing attention, **Open queue**, **Add links**), a "What happens next" list (local service ready, Telegram account connected, links pasted/saved, queue started/run), and a **Dashboard analytics** card with refresh and history links. Analytics cards show total links, finished, successful, success rate, needs attention, pending, processed/joined/events in the last 7 days, history total, last activity, current queue status, and the 5 most recent events. Analytics are loaded from `GET /api/v1/dashboard` on backend readiness and refreshed when opening the dashboard or after queue changes.
- **Telegram account:** reachable from the sidebar or dashboard. When disconnected it shows a three-step wizard: API ID/API hash and phone number (or a checked "Use saved API credentials" option after a previous sign-in), login code, and two-step verification password only when Telegram requests it. The phone number is shown masked after the code is requested; "Start over" cancels the pending login. When connected it shows display name, username, masked phone, Telegram user ID, connected/last-verified times, **Verify connection**, and **Disconnect** with an inline confirmation explaining that the session is revoked and the encrypted session file removed. Errors display the message, hint, error code, and any FloodWait delay.
- **Add links:** a textarea for up to 50 links (live `n / 50` counter), **Review links** to validate without saving, and **Clear**. Review results show each entry's index, masked raw input, kind badge (Public/Private), display value, error message for invalid entries, and a status badge (Ready, Added, Duplicate in batch, Already in queue, Invalid) plus summary pills. Only valid non-duplicate entries can be added; **Add N links to queue** shows the added/duplicate/invalid summary and a link to the queue. Private invite hashes are always shown masked. A short note explains local-only handling and encryption.
- **Queue:** queue status card (Idle, Running, Paused, Stopped, Completed) with timestamps and state-appropriate controls: **Start** (idle/stopped/completed with pending or rate-limited items), **Pause** (running), **Resume** (paused), **Stop** (running or paused), **Clear finished (N)**, and **Add links**. Start and Resume are disabled until a Telegram account is connected, with an inline **Connect account** prompt. Clicking Start opens a confirmation modal explaining that the user's Telegram account will join the selected communities in queue order and that Telegram rate limits and account restrictions apply; only **Cancel** or **Start queue** proceed, and the renderer passes `true` only after the user confirms. While the queue status is `running`, the app refreshes queue state every 1.5 seconds (with an in-flight guard) so progress and outcomes appear live. Pause and Stop let the current Telegram call finish before stopping.

  Per-status count tiles cover Pending, Processing, Joined, Already joined, Approval required, Rate limited, Failed, Invalid, and Expired. The item list shows order, masked/plain display, kind badge, status badge, community info when set, error message/code, retry time, attempts, processed/added timestamps, and **Retry** (failed, rate limited, invalid, expired) / **Remove** (not while processing). Refresh reloads from the backend; errors show the structured alert. **Export CSV** opens a warning modal explaining that the CSV contains plaintext invitation links (including private invites) and is saved outside the app data folder; only after confirmation does the renderer call `queue.exportCsv(true)`. The result notice reports saved/canceled state, row count, truncation, and whether plaintext invites were included.
- **History:** newest-first list of local activity events with a human label (including join outcomes, rate limits, invalid/expired links, and queue completion), queue/item references, timestamp, message, and detail chips (never invite codes). A search field (max 120 chars) and an event-type dropdown filter the history; applying filters resets to the first page and shows active-filter chips with a clear action. **Refresh** reloads the newest page with the current page size (capped at 200); **Load more** appends the next 50 until all events are shown. Empty state links to Add links. **Export CSV** opens a confirmation modal warning that CSV is plaintext (history CSV excludes invite secrets); it exports with the currently applied filters, reports saved/canceled, row count, truncation, and offers feedback if the file was saved outside the app.
- **Settings:** reachable from the sidebar. Theme cards (`System`, `Dark`, `Light`), three notification toggles (enable notifications, notify on completion, notify when attention is needed), **Save settings**, and **Refresh**. Saving persists via `PUT /api/v1/settings`; unsaved-change notice is shown; errors show the structured alert. Theme applies immediately after loading/saving (system follows `prefers-color-scheme`) through `data-theme` and `color-scheme` CSS variables; light palette overrides live in `frontend/src/index.css`. A dangerous **Delete all local data** section opens a modal listing what will be permanently deleted (database, encrypted session/credentials/key, logs, backups, Electron profile) and noting that CSV exports saved elsewhere are not deleted; deletion requires checking an acknowledgment checkbox, then calls `settings.deleteAllLocalData(true)`. After success the main process exits the app; errors are shown inline.
- **Bridge unavailable:** shown if `window.telejoin` is missing or `getState()` rejects.

The dashboard's "Local service connected" badge appears only when `backend.phase === "ready"`. If the backend crashes later, the push event moves the app to the diagnostics screen with code `crashed` and Retry available. Telegram account status, queue state, settings, and dashboard analytics are fetched whenever the backend reaches `ready`, and are updated directly after sign-in, verification, logout, queue actions, and settings save. Opening the Queue screen refreshes the queue; opening the Dashboard refreshes analytics. The sidebar enables Dashboard, Telegram account, Add links, Queue, History, and Settings.

### Native notifications

While the backend is ready, Electron main runs `QueueNotificationWatcher` (default poll every 2.5 s; first snapshot seeds comparisons without notifying). On transitions observed while the app is running it raises Electron `Notification` entries only if `notifications_enabled` is true and the corresponding flag (`notify_on_complete` / `notify_on_attention`) is enabled:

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

`npm run dev` only allows a loopback `http://127.0.0.1:<port>` value in `VITE_DEV_SERVER_URL`; anything else is ignored and the built `frontend/dist/index.html` is loaded instead.

### Packaging and installer (Milestone 9)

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

## 10. Automated tests

| Test | Coverage |
|---|---|
| `tests/backend-locator.test.cjs` | Packaged exe lookup/missing; dev venv lookup; `TELEJOIN_PYTHON` override and fallback; missing venv/script messages |
| `tests/backend-client.test.cjs` | Token header (never URL), health parsing and normalization, non-200 and malformed bodies, shutdown POST; Telegram methods: status parsing, snake_case auth payloads, code/password endpoints, structured FloodWait errors, connection failure errors, cancel/logout endpoints, malformed success payload rejection; queue methods: GET queue parsing, preview/add POST bodies, start confirmation body (`confirmed: true/false`), lifecycle/retry/remove/clear endpoints, structured errors, invalid ID rejection without fetch, malformed payload rejection; history method: default and explicit paging, search filters as query parameters, invalid query rejection; settings/dashboard methods: snake_case conversion, malformed payload rejection, settings pre-validation; export methods: confirmed history/queue exports, rejection of unknown fields/filters and unsafe filenames |
| `tests/backend-manager.test.cjs` | Real Python backend: handshake, health, files created, token absent from logs, graceful stop, process gone, restart. Failure modes: locator, spawn, early exit with code, `startup_failed` event, startup timeout + kill + token redaction, unhealthy health endpoint. Fake backend: stdin handshake contents, env token stripping, shutdown endpoint, crash detection, retry |
| `tests/electron-preload.test.cjs` | Compiled preload only requires `electron`, channel names match `channels.ts`, exposes `telejoin` via `contextBridge`, channels are unique and namespaced (`system:` / `telegram:` / `queue:` / `history:` / `dashboard:` / `settings:`), queue start forwards the confirmation boolean to `queue:start`, export and delete confirmations are forwarded explicitly |
| `tests/electron-ipc.test.cjs` | Renderer URL allow rule and network-request policy (all network protocols blocked in production, only the Vite origin/WebSocket in development, local document/asset schemes allowed); queue start/export and delete-all confirmations accept only boolean `true`; history export input and settings update validation; history query defaults, filters, unknown-field rejection and paging validation |
| `tests/notifications.test.cjs` | First snapshot seeds without notifying; completion, attention statuses, new rate-limit retry times, queue pause, preference toggles disabled, safe labels never private hashes, backend errors ignored |
| `tests/data-reset.test.cjs` | Removes every child while keeping the data directory and siblings, missing directory treated as empty, rejects unsafe/relative/empty paths, shallow/ancestor paths, wrong basenames, symlinks/junctions without touching targets or cwd, child-process cwd sentinel proves an empty path never deletes files in the process working directory |
| `tests/electron-smoke.cjs` | Real Electron. Success path: backend ready, renderer loaded and called IPC, dashboard state valid, database/log files exist, Electron log shows readiness and graceful shutdown, backend log shows database ready and graceful stop, backend PID dead and no process references the data folder after exit. Failure path (`--failure`): broken backend yields exit code 1, report with `exited_early`, diagnostics content, and no orphans |

`tests/electron-e2e.cjs` (with `electron/e2e.ts`) runs the real built Electron app against the real Python backend in an unpackaged temporary data folder: preload allowlist, no Node globals, CSP and blocked renderer network fetch, dashboard render, ready state, confirmation gates, strict IPC rejection, settings round-trip, link preview/add/duplicate masking, history filter/search, dashboard analytics updates, item removal, React sidebar navigation and theme application, secret scan of the entire data folder and logs, graceful shutdown, and orphan check.

`npm run test:unit` runs 79 tests (all passing); the manager's real-backend test and the two smoke runs take several seconds each because the Python venv starts slowly inside OneDrive.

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
- True clean-machine validation must be completed manually in Windows Sandbox or a clean Windows VM using the checklist in [qa.md](qa.md); local packaged-app smoke checks are documented there.
