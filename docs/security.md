<<<<<<< HEAD
# Security Guide
=======
# Security Guide (Milestone 9 + V2)
>>>>>>> 8869a65 (feat(v2): add multi-account desktop UI and final packaging verification)

TeleJoin Manager is a local-first Windows desktop application that handles a personal Telegram session and private invitation links. This guide summarizes the security controls that are implemented and tested, the threat model they address, and the checks to run before a release.

## 1. Security goals

- Only the signed-in Windows user can read the local data folder contents that matter: Telegram session, API credentials, and private invitation links.
- The local backend is unreachable from other machines and from normal web pages, and every request must carry the per-launch token.
- The renderer has no Node.js, filesystem, shell, or network access. It can only call the fixed `window.telejoin` preload surface, which is validated again in Electron main.
- Secrets (launch token, API hash, login codes, two-step passwords, invite hashes, session strings) never appear in logs, CSV history exports, API responses, UI labels, or notifications.
- Destructive actions (queue start, CSV export, delete all local data) require explicit confirmation at both the renderer and main/backend layers.
- Telegram limits are respected: one sequential worker, no parallel flooding, no proxy rotation, no auto-start of a saved queue, and `joined` only after Telegram confirmation or membership verification.

## 2. Threat model and boundaries

In scope:

- A malicious web page or local unprivileged process trying to reach the loopback API or inject requests into Electron.
- Accidental secret leakage through logs, error messages, exported history, notifications, or Git.
- A compromised or buggy renderer calling IPC with malformed arguments or trying to reach the network.
- Accidental data loss from a bad delete-all-local-data path or a crash during a migration or join.
- A revoked/expired Telegram session, `FloodWait`, or Telegram-side join failures.

Out of scope for the first release:

- An attacker who already has code execution as the same Windows user (they can use DPAPI and read the data folder).
- A compromised Telegram account or Telegram server behavior.
- Code signing and SmartScreen reputation; the release installer and executables are unsigned and integrity is verified with the published SHA-256 checksum.
- Antivirus false positives and OS-level EDR policy.

## 3. Controls by layer

### Local backend and transport

- Binds only `127.0.0.1` on an operating-system-assigned ephemeral port.
- Uvicorn runs with `proxy_headers=False`; `Server` and `Date` headers are disabled at runtime.
- `TrustedHostMiddleware` allows only `127.0.0.1` and `localhost` (no test host exceptions in production code).
- OpenAPI docs (`/docs`, `/redoc`, `/openapi.json`) are disabled and return `404`.
- No CORS middleware; browser origins cannot read responses.
- Every `/api/v1` route requires `X-TeleJoin-Token`; comparison is constant-time, the token is never accepted from the URL, and it is generated per launch from 48 random bytes.
- Electron passes the token and data directory to the backend over stdin, never on the command line or in the environment for normal launches. The backend never prints the token to stdout/stderr.
- Request bodies are capped at 1 MiB by `RequestBodyLimitMiddleware` (`backend/app/middleware.py`), checking both `Content-Length` and streamed bodies and returning `413` without buffering the full body. Valid queue batches are limited to 50 links / 120,000 characters.
- Request schemas reject unknown fields (`extra="forbid"`) and enforce strict booleans for confirmations.
- Responses include `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Resource-Policy: same-origin`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`, and a restrictive `Permissions-Policy`.
- Access logs contain only client address, method, path, and status; headers and bodies are never logged.

### Electron shell and renderer

- `contextIsolation: true`, `sandbox: true`, `nodeIntegration: false`, `nodeIntegrationInWorker: false`, `nodeIntegrationInSubFrames: false`, `webviewTag: false`, `webSecurity: true`, `allowRunningInsecureContent: false`, `navigateOnDragDrop: false`.
- `devTools` is enabled only in unpackaged builds.
- All new windows are denied; `will-navigate`, `will-redirect`, and `will-frame-navigate` block any URL outside the single allowed renderer URL (the exact built `index.html` file URL in production, or the loopback Vite origin in development).
- `<webview>` attachment is prevented.
- Permission requests, permission checks, and device permissions all return `false`.
- Defense in depth behind the renderer CSP: the production Electron session cancels every `http:`, `https:`, `ws:`, and `wss:` request in `webRequest.onBeforeRequest`. In development only the Vite origin (and matching local WebSocket) is allowed.
- Production CSP: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`.
- The preload exposes only `window.telejoin` with the fixed `system`, `telegram`, `accounts`, `links`, `queue`, `history`, `dashboard`, and `settings` namespaces. There is no filesystem, shell, or raw `ipcRenderer` access. V2 link copy resolves the URL in main (backend lookup → Electron clipboard) and returns only `{ linkId, linkType, copied: true }`; private invite URLs never reach the renderer, logs, or history.
- Every `ipcMain.handle` call validates the sender (`webContents` is the main window, main frame only, URL matches the allowed renderer URL), validates argument shapes (rejecting unknown keys and wrong types), and returns structured `{ ok, data | error }` results.
- The token and backend port never reach the renderer; only the sanitized `AppStatePayload` is pushed over IPC.

### Data at rest and deletion

- Runtime data lives only under `%LOCALAPPDATA%\TeleJoinManager\`.
- A random 32-byte AES-256-GCM key is stored at `config\session.key` wrapped with Windows DPAPI (current user). Missing or unreadable keys never cause a silent replacement; the backend returns `storage_error`.
- `sessions\telegram.session.enc` (migrated/first account) and `sessions\account-<id>.session.enc` (additional accounts), plus app-level `config\telegram_credentials.enc`, are AES-256-GCM sealed files with purpose binding and tamper detection. Each account session is isolated; account removal revokes/deletes its session. Account ownership is enforced by the backend for links, queues, history, dashboard, and exports; the hidden `legacy_v1` owner is readable/exportable but rejects every mutation with `legacy_account_read_only`.
- Private queue and collected-link invite URLs are encrypted with AES-256-GCM using the shared `queue-invite-url` purpose; duplicate detection uses keyed HMAC-SHA256 fingerprints. The API, UI, logs, history, and notifications expose only masked values such as `t.me/+...3456`.
- Backups are created before migrations, timestamped, and only the newest 5 regular backups are kept. V1→V2 upgrades create a pinned `backups\pre-v2\` bundle (database plus encrypted config/session files and manifest) that survives normal rotation; failed upgrades restore the pre-migration database and leave a diagnostic copy.
- SQLite runs in WAL mode with foreign keys and `secure_delete`; graceful shutdown checkpoints the WAL.
- **Delete all local data** stops the backend, clears Chromium storage/cache, then removes only direct children of the application data directory. `isSafeDataDirectory` requires an absolute path, the exact basename `TeleJoinManager`, sufficient path depth, rejects drive roots, home directories, and ancestors of the home directory, and refuses a directory that is a symlink/junction or not a directory. `resetDataDirectory` validates the raw argument before resolving it, so an empty path can never resolve to the current working directory.

### Secrets in logs, exports, and notifications

- Logging is JSON lines; a redaction filter replaces configured secrets (including the per-launch token) in messages, arguments, and exception text.
- Private invitation URL patterns (`https://t.me/+...`, `https://t.me/joinchat/...`, `https://telegram.me/...`, `https://telegram.dog/...`, `tg://join?invite=...`) are redacted from log messages even if passed to a logger by mistake.
- Third-party loggers (`aiosqlite`, `asyncio`, `h11`, `httpcore`, `httpx`, `sqlalchemy.engine`, `sqlalchemy.pool`, `telethon`) are held at WARNING so HTTP request bodies, tokens, and SQL parameters are not logged.
- Electron forwards backend stderr to `electron.log` only after replacing the launch token with `[REDACTED]`; unknown stdout lines are logged as warnings without content.
- History CSV export excludes invite secrets and prefixes spreadsheet formula characters with `'`. Queue CSV export is plaintext by design (including decrypted private invites) and requires an explicit confirmation warning. Both exports are capped at 10,000 rows, use backend-validated `telejoin-*.csv` filenames, and are written only through the main-process native Save dialog.
- Native notifications use safe masked labels and never include invite codes or hashes.
- The per-launch token, API hash, login code, two-step password, plaintext invite links, and session strings are intentionally never logged by either process. The end-to-end test scans the whole data folder for a private invite code and checks logs for token/Authorization header material.

### Packaging and distribution (Milestone 9 + V2)

- `TeleJoin-Manager-Setup.exe` is built by electron-builder + NSIS from the built renderer, compiled Electron code, and the PyInstaller one-directory backend bundle. The installer contains no user data, databases, logs, keys, or Telegram sessions.
- Installation is per-user under `%LOCALAPPDATA%\Programs\TeleJoin Manager\` without administrator elevation; the installer does not request or use elevation.
- Upgrades and uninstall preserve `%LOCALAPPDATA%\TeleJoinManager\`; only the confirmed in-app **Delete all local data** action removes its contents.
- The installer and executables are unsigned. `scripts/build_release.ps1` writes `release\TeleJoin-Manager-Setup.exe.sha256`; recipients should verify the hash before running the installer and expect a possible SmartScreen unknown-publisher warning.
- The packaged app still binds only `127.0.0.1` on an ephemeral port, passes the per-launch token over stdin, disables docs, enforces the same headers/body limits/schemas, and keeps the renderer sandbox/CSP/network block. Packaged-app smoke checks confirmed readiness, authenticated health, `/docs` 404, graceful shutdown with no orphaned backend, and no token in logs; `TELEJOIN_DATA_DIR_OVERRIDE` is ignored in packaged builds.
- Final V2 package verification (`npm run test:packaged`, `scripts/verify_packaged.py`) additionally confirmed the bundled backend reports schema `0002_v2_account_ownership`, hides `/docs`, serves authenticated accounts/credentials/queue APIs, upgrades a disposable V1 database with its pinned pre-V2 backup, and performs packaged Electron launches in fresh and V1-upgrade modes with redirected `LOCALAPPDATA`/`APPDATA`, no orphaned backend, and no token/Authorization material in logs. The checks run on temporary data; the NSIS installer install/upgrade/uninstall cycle remains part of clean-machine QA.

## 4. Explicit confirmation gates

| Action | Renderer | Electron main | Backend |
|---|---|---|---|
| Start queue (V1 or account-scoped) | Modal explains joins and Telegram limits; passes `true` only after confirmation | Requires raw IPC argument `=== true` for `queue:start` and `queue:start-account` | `QueueStartRequest.confirmed: StrictBool` plus service check before any worker/Telegram action |
| Export queue CSV (V1 or account-scoped) | Warning that file contains plaintext invitation links | Requires raw IPC argument `=== true` for `queue:export` and `queue:export-account` | `confirmed` field required before building CSV; account ownership enforced |
| Export history CSV | Confirmation warning that CSV is plaintext | `confirmed === true` plus strict filters, unknown keys rejected | `confirmed` field required before querying/building CSV |
| Delete all local data | Acknowledgment checkbox enables the destructive button; passes `true` | Requires raw IPC argument `=== true`; renderer never supplies a path | Not exposed to renderer; data folder is chosen by main |

## 5. Automated security verification

Run from the repository root:

```powershell
npm run typecheck
npm run test:unit
npm run test:smoke
npm run test:e2e
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
.\scripts\verify_repository.ps1
```

The security-relevant tests are:

- Backend `test_api.py`: token required/rejected, untrusted hosts (`evil.example`, `testserver`), security headers, disabled docs, oversized body (declared and streamed), unknown fields, shutdown, startup failure logging.
- Backend `test_logging.py`: token/secret redaction including exceptions and private invitation URL patterns; quiet third-party loggers.
- Backend `test_security.py`, `test_session_crypto.py`, `test_telegram_auth.py`, `test_queue_api.py`, `test_join_worker.py`, `test_m7_api.py`, `test_migrations_v2.py`, `test_accounts_api.py`, `test_links_api.py`, `test_account_data_api.py`, `test_account_worker.py`: constant-time token compare, DPAPI/AES-GCM storage, isolated account session/credentials files, V1→V2 backfill and pinned pre-V2 backup/restore, legacy read-only guard and account-ownership isolation, no plaintext secrets on disk or in API/logs, confirmation gates, CSV formula-injection guards, export caps, and join/FloodWait safety.
- Desktop `tests/electron-ipc.test.cjs`: sender/frame URL rules, renderer network blocking (production and dev), confirmation validators, strict input validation.
- Desktop `tests/electron-preload.test.cjs`: minimal sandbox-compatible preload, channel allowlist, explicit confirmation forwarding.
- Desktop `tests/backend-manager.test.cjs`: handshake through stdin, token redaction in failures/logs, no environment token leak, shutdown/kill behavior.
- Desktop `tests/data-reset.test.cjs`: refuses roots, home, shallow/ancestor paths, wrong basenames, symlinks/junctions, and empty/relative paths; child-process cwd sentinel; removes only data-folder children.
- `tests/electron-e2e.cjs` with `electron/e2e.ts` (37 checks): real Electron + real Python backend scenario driving `window.telejoin` and the React UI: no Node globals, CSP `connect-src 'none'`, renderer network request blocked, V1/V2 confirmation gates, strict IPC validation including account/link/batch parameters, settings/queue/history/dashboard round-trips, masked invites, no secret in logs/data folder, graceful shutdown and no orphaned processes.
- `scripts/verify_repository.ps1`: required files, ignore rules for secrets/runtime/build outputs, repository hygiene.
- `npm run test:packaged` (`scripts/verify_packaged.py`, final V2 local): installer checksum/layout, packaged backend handshake/schema 0002/auth APIs/docs 404/graceful shutdown, disposable V1→V2 upgrade with preserved data and pinned pre-V2 backup, packaged Electron fresh + V1-upgrade launches with redirected `LOCALAPPDATA`/`APPDATA`, graceful close, no orphan, no token leak. Milestone 9 local installer checks additionally covered silent per-user install/reinstall/uninstall with data preservation; see [qa.md](qa.md) section 3.

## 6. Reporting and known limitations

- There is no telemetry, crash reporting, or remote logging.
- The app has no auto-update mechanism yet.
- Accessibility and UI hardening against a compromised renderer rely on Electron sandboxing, CSP, IPC validation, and the network block; the renderer is not a security boundary on its own.
- The installer and executables are unsigned; code signing is not implemented in this release. Until signing is added, verify the installer source and SHA-256 checksum before distribution and expect a possible SmartScreen warning.
- True clean-machine testing (Windows Sandbox or clean VM) remains a manual release gate; see [qa.md](qa.md) section 3. The final V2 NSIS installer's silent install/upgrade/uninstall cycle should be repeated there (`test:packaged` verifies `release\win-unpacked`, not the installer).
- App-level theme/notification preferences are shared across accounts; per-account `account_settings` storage exists but no per-account settings API/UI is wired yet. Removed accounts are soft-removed and their historical rows are retained.
