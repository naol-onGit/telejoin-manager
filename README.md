# TeleJoin Manager

TeleJoin Manager is a local-first Windows desktop application for collecting, validating, and processing Telegram group and channel invitation links. It is designed for non-technical users: install `TeleJoin-Manager-Setup.exe`, connect a Telegram account, paste links, review them, and manage a persistent joining queue and history.

> **Status:** Milestone 9 of 9 and the V2 multi-account upgrade are implemented. V2 includes the backend foundation through Phase 2C — schema/migration/backup (2A), app-level Telegram credentials and multi-account lifecycle/sessions (2B), and account-scoped collected links, intelligent batch queueing, scoped history/dashboard/exports, and multi-account sequential worker (2C) — plus the V2 desktop slice (2D: Telegram accounts page with app-level credentials, sidebar account switcher, link library, batch queue preview/add, account-scoped queue/history/dashboard, main-process link copy, and IPC/preload wiring). The final V2 installer, docs, and local packaged verification are complete: the packaged backend and Electron app pass fresh-install and V1→V2 upgrade checks with schema `0002_v2_account_ownership`. The final clean-machine/Windows Sandbox validation remains a manual release gate. V1-compatible desktop APIs and endpoints remain available. The desktop app stores app-level Telegram API credentials once, then signs in to one or more accounts with a phone number, login code, and optional two-step verification password. The isolated per-account Telethon sessions and API credentials are stored encrypted with AES-256-GCM under a Windows DPAPI-wrapped key. You can paste message text into the selected account's Link library, review extraction/validation/duplicate results, preview an intelligent batch, add eligible links to that account's persistent queue, and run the sequential Telethon join worker after an explicit confirmation. The worker resolves public usernames and private invitations, verifies membership before reporting `joined`, schedules `FloodWait` retries, pauses safely on revoked sessions or connection failures, and lets an active Telegram call finish before pausing, stopping, or shutting down. The queue can be paused, resumed, stopped, retried, and cleared item by item. Private invite links are encrypted at rest, always displayed masked, and never written to logs. The dashboard shows local queue and activity analytics, history supports search, event-type filters, and confirmed CSV export, queue results can be exported to CSV after a plaintext-link warning, and Settings lets you choose the theme, control native Windows notifications, and (with a separate confirmation) delete all local data. Activity history is paginated and local. Milestone 8 added a security hardening pass and a full-stack end-to-end test: loopback request-body limits, stricter host/header/schema validation, invite-pattern log redaction, renderer session network blocking, strengthened data-directory reset validation, and a real Electron + backend E2E scenario covering IPC, UI navigation, confirmation gates, secret leakage, and clean shutdown. Milestone 9 packages the app for Windows: the Python backend is bundled with PyInstaller as `telejoin-backend.exe` (one-directory, with migrations and CA certificates), and electron-builder + NSIS produce `TeleJoin-Manager-Setup.exe` with a SHA-256 checksum. The assisted installer performs a per-user install without administrator rights, creates Start Menu and optional desktop shortcuts, preserves `%LOCALAPPDATA%\TeleJoinManager\` across upgrades and uninstall, and includes an uninstaller and launch-after-install option. End users do not install Python, Node.js, or a database.

## Product direction

- **Desktop:** Electron main process, secure preload bridge, and a React + TypeScript + Tailwind CSS interface.
- **Local backend:** Python + FastAPI + SQLAlchemy, packaged as `telejoin-backend.exe` with PyInstaller.
- **Database:** SQLite stored under `%LOCALAPPDATA%\TeleJoinManager\`.
- **Telegram:** Telethon using the user's own authenticated Telegram accounts (V2 supports multiple independent accounts with isolated sessions and data), with explicit confirmation and strict rate-limit compliance.
- **Distribution:** Windows installer built with electron-builder and NSIS. End users never install Python, Node.js, or a database.

### Telegram account risk

Telethon uses Telegram's client API, not the Bot API. Automated joining can trigger Telegram's anti-spam systems and may lead to rate limits, restrictions, or account bans. This application therefore:

- asks for explicit confirmation before starting a queue;
- uses one sequential worker (one queue item at a time across accounts) and never auto-starts a saved queue;
- respects `FloodWait` and records rate-limited items with a retry time; a rate-limited item blocks later items of that account's queue but not another account's ready queue;
- supports multiple independent accounts with isolated sessions, links, queues, and history, but never runs parallel joining, never uses proxy rotation, and never bypasses rate limits;
- reports `joined` only when Telegram confirms it or the application verifies membership.

## Architecture at a glance

```text
Electron main process
  |-- manages the window, lifecycle, native notifications, and IPC allowlist
  |-- starts telejoin-backend.exe and holds its per-launch local API token
  |
  +-- React renderer (sandboxed, no Node.js access)
        |-- calls only the typed preload bridge: window.telejoin.*
        |-- never talks to Telegram or the local backend directly
  |
  +-- Python backend (FastAPI on 127.0.0.1, random port)
        |-- Telethon -> Telegram MTProto
        |-- queue runner and link validation
        |-- SQLAlchemy -> SQLite in %LOCALAPPDATA%\TeleJoinManager\
```

See [docs/architecture.md](docs/architecture.md) for the full design and [docs/decisions/0001-local-first-desktop-architecture.md](docs/decisions/0001-local-first-desktop-architecture.md) for the rationale.

## Pinned toolchain

| Tool | Version | Pinned in |
|---|---|---|
| Git | 2.51.0 (Windows) | documented in this README |
| Python | 3.14.2 | `.python-version` |
| Node.js | 24.13.0 | `.nvmrc` |
| npm | 11.8.0 | `package.json` (`packageManager`) |

Backend runtime dependencies (FastAPI, Uvicorn, SQLAlchemy, aiosqlite, Alembic, Pydantic, greenlet, Telethon 1.46.0, cryptography 51.0.1) are pinned in `backend\requirements.txt` and installed into `backend\.venv`. Test dependencies are pinned in `backend\requirements-dev.txt`; build-only dependencies (PyInstaller 6.22.3) are pinned in `backend\requirements-build.txt`.

Desktop dependencies are pinned exactly in `package.json` (lockfile: `package-lock.json`): Electron 45.8.2, React 19.3.1, React DOM 19.3.1, lucide-react 1.94.0, TypeScript 7.1.2, Vite 8.4.4, @vitejs/plugin-react 6.3.1, Tailwind CSS 4.3.5, @tailwindcss/vite 4.3.5, concurrently 10.1.0, cross-env 10.1.0, wait-on 9.5.1, @types/node 26.6.12, @types/react 19.3.4, @types/react-dom 19.3.0, and build-only electron-builder 26.18.0.

## Desktop quick start (development only)

End users run the installer (see [Build the Windows installer](#build-the-windows-installer-milestone-9) below), not these commands. From the repository root:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
npm install
npm run build
npm start
```

`npm start` compiles the Electron main/preload code to `dist-electron\`, builds the React renderer to `frontend\dist\`, and opens the desktop window. What you should see:

1. A short loading screen while the local backend starts.
2. A dashboard showing real backend status: version `0.2.0`, schema revision `0002_v2_account_ownership`, a healthy database, the loopback port, the data/log folders, your Telegram connection state, and local analytics (queue totals, finished/successful counts and success rate, items needing attention, pending items, 7-day processed/joined/event totals, history total, last activity, and the 5 most recent events).
3. A sidebar account switcher listing each Telegram account plus a read-only **Legacy V1 data** entry when V1 data was upgraded; Dashboard, Link library, Queue, and History follow the selected account.
4. A **Telegram accounts** page: save the app-level Telegram API ID/API hash once (stored encrypted, never shown again), then add accounts with a phone number, login code, and — only if enabled — two-step verification password. Accounts can be verified, disconnected, reconnected, or removed with confirmation; legacy V1 data stays read-only.
5. A **Link library** page: paste message text or links, preview extraction/add results with masked private invites, review collected links with search/filter/paging, validate them, set manual status overrides, copy links to the clipboard through the main process without displaying private URLs, or remove them.
6. A **Queue** page: select collected links to preview a batch with per-link outcomes (eligible, approval required, needs validation, already member, duplicates, invalid/expired), add only eligible links, then Start / Pause / Resume / Stop, Clear finished, Retry / Remove items, and **Export CSV** after a plaintext-invite warning. Starting asks for explicit confirmation that your Telegram account will join the selected communities and that Telegram limits apply. While running, the queue processes links one at a time and refreshes progress automatically; Pause and Stop let the current Telegram call finish before stopping. Statuses reflect only real Telegram outcomes or membership verification stored by the local backend.
7. A **History** page: account-scoped newest-first local activity (link/account/batch events, join outcomes, rate limits, retries, removals, recovery after restart) with paging, search, event-type filters, and confirmed CSV export of filtered history (history CSV excludes invite secrets). Dashboard analytics, queue state, and history are isolated per selected account.
8. A **Settings** page: theme (`System`, `Dark`, `Light`), notification preferences (enable notifications, notify on queue completion, notify when items need attention), and a separate confirmed **Delete all local data** action that stops the backend, clears the Electron profile/cache, removes the data folder contents, and exits.
9. Native Windows notifications watch each active Telegram account's queue for completion, pause, and items needing attention while the app is running; notification bodies use masked labels for private invites and never include invite codes.
10. Closing the window (or clicking Exit) stops the backend gracefully and leaves no Python process behind.

Telegram sign-in talks directly from this computer to Telegram. API hashes, login codes, two-step passwords, private invite codes, and session strings are never logged. Rate limits (FloodWait) are never bypassed: a rate-limited item stores the wait time Telegram requested and is retried only after that time has passed while the queue is running.

If the backend cannot start, the window shows a diagnostics screen with the error code, exit code, recent backend output, and **Retry / Open logs folder / Exit** buttons.

Other commands:

```powershell
npm run dev        # Vite dev server on 127.0.0.1:5173 + Electron with hot reload
npm run typecheck  # TypeScript checks for electron/ and frontend/
npm run test:unit  # 105 Node tests: locator, API client, preload, IPC, notifications, data reset, backend manager (real backend)
npm run test:smoke # Real Electron launch + shutdown, success path and failure path
npm run test:e2e   # Real Electron + real backend: full renderer -> preload -> IPC -> backend scenario
npm run build:backend  # PyInstaller one-directory backend bundle
npm run dist       # Full release build: typecheck, app build, backend bundle, NSIS installer, SHA-256
npm run test:packaged  # Verify the built release: checksum, packaged backend fresh + V1 upgrade, packaged Electron app
```

In development the app keeps its data under `%LOCALAPPDATA%\TeleJoinManager\` (including Electron's own cache in `electron\`). See [docs/desktop.md](docs/desktop.md) for the process model, IPC surface, security rules, and troubleshooting.

## Build the Windows installer (Milestone 9)

For a packaged release, install the build-only Python dependencies once and run the release script from the repository root:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt
npm run dist
```

`npm run dist` runs the TypeScript typecheck, builds the Electron main/preload code and React renderer, bundles the backend with PyInstaller (`backend\build\dist\telejoin-backend\telejoin-backend.exe`), packages the app with electron-builder + NSIS, and writes:

- `release\TeleJoin-Manager-Setup.exe`
- `release\TeleJoin-Manager-Setup.exe.sha256` (`<sha256>  TeleJoin-Manager-Setup.exe`)

The installer is per-user (no administrator rights), installs under `%LOCALAPPDATA%\Programs\TeleJoin Manager\`, creates a Start Menu shortcut, offers a desktop-shortcut checkbox (checked by default, also created by silent installs), includes an uninstaller, and can launch the app after installation. Upgrading or uninstalling preserves `%LOCALAPPDATA%\TeleJoinManager\`; only **Settings → Delete all local data** removes its contents. The installer contains no user data, Telegram sessions, databases, or secrets.

The installer is **unsigned** for this release. Windows SmartScreen may show an "unknown publisher" warning until a code-signing certificate is purchased. Verify the downloaded installer against the published SHA-256 checksum before running it:

```powershell
Get-FileHash .\release\TeleJoin-Manager-Setup.exe -Algorithm SHA256
Get-Content .\release\TeleJoin-Manager-Setup.exe.sha256
```

Run `npm run test:packaged` (after `npm run dist`) to verify the built package without touching real user data: installer checksum and layout, bundled V1+V2 migrations, packaged backend handshake/health/auth/docs/shutdown, fresh and V1→V2 database upgrades with the pinned pre-V2 backup, and packaged Electron launches with redirected `LOCALAPPDATA`/`APPDATA`. See [docs/qa.md](docs/qa.md) for the automated checks, local packaged-app verification, final V2 build details, and the manual clean-machine (Windows Sandbox or clean VM) checklist.

## Backend quick start (development only)

The backend is not what end users run — they use the installer. These commands are for development and verification.

Run the automated backend tests from the repository root:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Recreate the virtual environment and install pinned dependencies if needed:

```powershell
py -3.14 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

Run the backend manually on loopback (Terminal 1):

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project\backend"
$env:TELEJOIN_TOKEN = 'dev-only-token-0123456789abcdef0123456789abcdef'
$env:TELEJOIN_DATA_DIR = (Join-Path (Get-Location) '.devdata')
.\.venv\Scripts\python.exe run_backend.py
```

Wait for the ready event, for example `{"event":"ready","port":51234,"pid":1234,"version":"0.2.0"}`, then check it from Terminal 2 (replace `<PORT>`):

```powershell
$headers = @{ 'X-TeleJoin-Token' = 'dev-only-token-0123456789abcdef0123456789abcdef' }
Invoke-RestMethod -Uri 'http://127.0.0.1:<PORT>/api/v1/health' -Headers $headers | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:<PORT>/api/v1/system/shutdown' -Headers $headers
```

Expected health result: `status = ok`, `schema_revision = 0002_v2_account_ownership`. The backend writes only to `backend\.devdata\` (ignored by Git) in this mode. See [docs/backend.md](docs/backend.md) for the startup handshake, API, schema, logging, backups, debugging, and the Electron-style stdin test.

## Repository layout

```text
telejoin-manager/
├── electron/           Electron main process, preload, IPC handlers, backend manager
├── frontend/           React + TypeScript + Tailwind renderer (Vite project)
├── backend/            FastAPI backend: app/, migrations/, tests/, run_backend.py, requirements
├── tests/              Node tests for Electron modules and the Electron smoke test
├── scripts/            Build, packaging, and verification scripts
├── installer/          NSIS and icon assets for the Windows installer
├── docs/               Architecture, backend, desktop, and development guides, ADRs
├── package.json        Root scripts and pinned desktop dependencies
└── README.md
```

Build outputs (`dist-electron/`, `frontend/dist/`, `backend/build/`, `release/`, `node_modules/`) and runtime data are ignored by Git. `installer/` holds the generated icon and custom NSIS script; `backend/telejoin-backend.spec` and `electron-builder.yml` define the release packaging.

## V2 multi-account upgrade status

| Phase | Scope | Status |
|---|---|---|
| 2A | Account-ownership schema, V1→V2 migration/backfill, pinned pre-V2 backup and recovery, per-account settings/collected links foundation | Complete |
| 2B | App-level encrypted Telegram API credentials, multi-account sign-in/verify/disconnect/soft-remove, isolated encrypted session files, legacy read-only account | Complete |
| 2C | Account-scoped collected-link library (extract/add/validate/override/soft-remove/main-process copy), intelligent batch queue preview/add, scoped queue lifecycle/history/dashboard/exports, V1-compatible route resolution, multi-account sequential worker | Complete (backend) |
| 2D | V2 desktop pages (accounts, link library, batch queue, scoped dashboard/history, account switcher) and Electron main/preload IPC integration | Complete |
| Final | V2 installer/docs/packaging verification | Complete (local); clean-machine QA pending |

Known V2 limitations:

- App-level Telegram API credentials, theme, and notification preferences are shared across accounts. The `account_settings` table exists as a schema foundation, but no per-account settings API/UI is wired yet.
- Account removal is a soft remove: the account disappears from active use and its sessions are revoked, while historical rows remain for audit/read-only purposes.
- Adding real Telegram accounts requires saving app-level Telegram API credentials first. Live multi-account and join flows must be exercised manually with accounts you own; automated tests never contact Telegram.
- A true clean-machine/Windows Sandbox install and validation remains a manual release gate.

## Milestones

| # | Milestone | Status |
|---|---|---|
| 1 | Repository setup, folder skeleton, docs, ignore rules, toolchain pins | Complete |
| 2 | Backend foundation: local FastAPI server, token auth, SQLite, migrations, backups | Complete |
| 3 | Electron shell, backend manager, secure IPC, graceful shutdown | Complete |
| 4 | Telethon authentication, encrypted session, 2FA, connection status | Complete |
| 5 | Link parser, review UI, persistent queue, history storage | Complete |
| 6 | Telethon resolution, sequential joining engine, FloodWait handling, recovery | Complete |
| 7 | Dashboard analytics, history search/export, settings, native notifications | Complete |
| 8 | Security hardening, end-to-end tests, QA | Complete |
| 9 | PyInstaller build, NSIS installer, clean-machine tests, release | Implemented; V2 package locally verified; clean-machine QA pending |

## Verify the repository setup

Run from the repository root:

```powershell
.\scripts\verify_repository.ps1
```

If PowerShell blocks local scripts, use:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify_repository.ps1
```

The script checks required files, directory structure, tool versions, Git initialization, and that secrets, sessions, databases, and build outputs are ignored. It does not install anything.

Useful read-only commands:

```powershell
git status
py -3.14 --version
node --version
npm --version
git check-ignore -v --no-index .env database/telejoin.db sessions/telegram.session release/TeleJoin-Manager-Setup.exe
```

## Documentation

- [Architecture](docs/architecture.md)
- [Backend guide](docs/backend.md)
- [Desktop guide](docs/desktop.md)
- [Development guide](docs/development.md)
- [Security guide](docs/security.md)
- [QA and release checklist](docs/qa.md)
- [ADR 0001: Local-first Windows desktop architecture](docs/decisions/0001-local-first-desktop-architecture.md)

## Data and secret rules

- Runtime data lives in `%LOCALAPPDATA%\TeleJoinManager\`, never in the installation directory or repository. Electron's Chromium profile is kept in `<data_dir>\electron\` so everything stays under one folder. The application installs to `%LOCALAPPDATA%\Programs\TeleJoin Manager\`.
- The installer contains only the application, its PyInstaller backend bundle, and static assets. It contains no Telegram sessions, databases, API credentials, keys, logs, or user data; upgrades and uninstall preserve the runtime data folder.
- Desktop build output (`dist-electron\`, `frontend\dist\`) is regenerated by `npm run build` and ignored by Git.
- The backend binds only `127.0.0.1` on an ephemeral port, requires the per-launch `X-TeleJoin-Token` passed over stdin, rejects request bodies over 1 MiB, rejects unknown request fields, and returns no-store/CSP/frame/permission security headers. The production renderer CSP uses `connect-src 'none'` and Electron main additionally cancels all renderer HTTP(S)/WebSocket requests. See [docs/security.md](docs/security.md).
- Telegram session files, login codes, two-step passwords, API tokens, API hashes, private keys, databases, and CSV exports must never be committed.
- Telegram session files (`sessions\telegram.session.enc` for the migrated/first account and `sessions\account-<id>.session.enc` for additional accounts) and app-level API credentials (`config\telegram_credentials.enc`) are encrypted at rest with AES-256-GCM using a random key that is wrapped with Windows DPAPI and stored at `config\session.key`. Only the current Windows user profile can unwrap it. A missing key is never silently regenerated over existing encrypted data.
- The database stores only a masked phone number and public profile fields for each account; the full phone number and session string are never written to SQLite or logs.
- V2 account data is isolated in the backend: collected links, queues, history, dashboard analytics, and link/queue/history exports are scoped to their owning account. The hidden `legacy_v1` owner is readable/exportable but read-only; ownership is enforced on every mutation. V2 routes live under `/api/v1/accounts/{account_id}/...`, while V1 routes remain compatible and resolve to the primary real account or legacy/unscoped owner. App preferences (theme and notification toggles) remain application-wide; the `account_settings` table is a schema foundation for future per-account settings.
- Private invite links in the queue are encrypted with the same DPAPI-wrapped key (AES-256-GCM, purpose `queue-invite-url`) and are never returned in plaintext by the regular queue API. Duplicate detection uses a keyed HMAC-SHA256 fingerprint of the normalized link, so invite codes are not stored in plaintext for comparison either. The UI and logs show only masked values such as `t.me/+••••3456`.
- CSV export is always explicit and always plaintext: history export asks for confirmation and contains no invite secrets; queue export asks for confirmation with a warning and includes decrypted private invitation links by design. Exports are written only through the main-process save dialog, are capped at 10,000 rows (reported as truncated), and prefix spreadsheet formula characters with `'`. Exported CSV files must never be committed to Git.
- Settings (theme and notification preferences) are stored as one validated JSON row in the existing `app_settings` table and default safely when missing or invalid.
- **Delete all local data** requires explicit renderer confirmation plus an acknowledgment checkbox; Electron main validates the application data directory before removing its children, after stopping the backend and clearing Chromium storage. It removes the database, session, credentials, key, logs, backups, and Electron profile in the data folder; CSV files saved elsewhere are not deleted.
- Development commands are added milestone by milestone. Do not install dependencies ahead of the milestone that needs them.
