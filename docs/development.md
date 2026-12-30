# Development Guide

## 1. Toolchain

Milestone 1 pins the tools that are installed on the development machine:

| Tool | Pinned version | Source of truth |
|---|---|---|
| Git | 2.51.0 (Windows) | documented; minimum 2.40 required |
| Python | 3.14.2 | `.python-version` |
| Node.js | 24.13.0 | `.nvmrc` |
| npm | 11.8.0 | `package.json` -> `packageManager` |

Dependencies are installed one milestone at a time and pinned when first installed:

| Milestone | Dependencies now pinned |
|---|---|
| 2 | Backend runtime in `backend\requirements.txt` (FastAPI 0.168.3, Uvicorn 0.58.0, SQLAlchemy 2.1.10, aiosqlite 0.22.1, Alembic 1.20.1, Pydantic 2.14.4, pydantic-settings 2.16.4, greenlet 3.5.6); tests in `backend\requirements-dev.txt` (pytest 9.2.0, pytest-asyncio 1.5.0, httpx 0.29.0) |
| 3 | Desktop in `package.json` / `package-lock.json`: Electron 45.8.2, React 19.3.1, React DOM 19.3.1, lucide-react 1.94.0, TypeScript 7.1.2, Vite 8.4.4, @vitejs/plugin-react 6.3.1, Tailwind CSS 4.3.5, @tailwindcss/vite 4.3.5, concurrently 10.1.0, cross-env 10.1.0, wait-on 9.5.1, @types/node 26.6.12, @types/react 19.3.4, @types/react-dom 19.3.0. Tests use Node's built-in `node --test` runner (no extra test framework) |
| 4 | Backend runtime in `backend\requirements.txt` adds Telethon 1.46.0 (with pyaes 1.6.1 and rsa 4.9.1 as transitive dependencies) and cryptography 51.0.1 for AES-256-GCM. No new desktop packages |
| 5 | No new runtime dependencies. Link parsing, queue service, and history reuse Pydantic, SQLAlchemy, and the existing AES-256-GCM cipher (`SecretCipher`) |
| 6 | No new runtime dependencies. The join engine and sequential queue worker reuse Telethon 1.46.0, SQLAlchemy, and asyncio |
| 7 | No new runtime dependencies. Dashboard analytics, history search, settings, CSV export, and native notifications reuse FastAPI, SQLAlchemy, the existing `app_settings` table, Electron `Notification`/`dialog`, and the existing React/Tailwind/lucide stack |
| 8 | No new runtime dependencies. Security hardening and the Electron E2E scenario reuse FastAPI, Electron `webRequest`, and Node's built-in test runner |
| 9 | Build-only dependencies: PyInstaller 6.22.3 in `backend\requirements-build.txt`; electron-builder 26.18.0 as an exact devDependency in `package.json` / `package-lock.json`. The installer icon is generated with the Python standard library by `scripts\generate_icon.py` (no Pillow) |

PyInstaller and electron-builder are installed only for release builds; runtime dependencies are unchanged.

**Backend environment created in Milestone 2:** `backend\.venv` (ignored by Git). Initial setup commands:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
py -3.14 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

**Desktop dependencies installed in Milestone 3:** `node_modules\` (ignored by Git) via `npm install` at the repository root. `npm install` also downloads the Electron binary (~150 MB) into `node_modules\electron\dist`. If that download fails or is slow on your network:

```powershell
# Option A: re-run the downloader (it verifies the checksum from checksums.json)
node node_modules\electron\install.js

# Option B: use a mirror if GitHub release downloads are throttled or blocked
$env:ELECTRON_MIRROR = 'https://mirrors.huaweicloud.com/electron/'
$env:ELECTRON_CUSTOM_DIR = '{{ version }}'
node node_modules\electron\install.js
Remove-Item Env:ELECTRON_MIRROR, Env:ELECTRON_CUSTOM_DIR
```

To reproduce the installation from the lockfile on another machine: `npm ci`.

## 2. Open the project in PowerShell

Replace `<repo-root>` with the folder that contains this repository:

```powershell
Set-Location "<repo-root>"
```

The current development folder contains a space (`Default Project`), so always quote the full path.

## 3. Verify Milestone 1 (repository setup)

Read-only tool checks:

```powershell
git --version
py -3.14 --version
node --version
npm --version
```

Expected versions: Git 2.51.0, Python 3.14.2, Node v24.13.0, npm 11.8.0.

Run the repository verification script:

```powershell
.\scripts\verify_repository.ps1
```

If PowerShell blocks script execution:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify_repository.ps1
```

Expected final line: `Repository verification passed.`

Check Git state:

```powershell
git status
git log --oneline --decorate -3
```

Check that sensitive files and build outputs are ignored (Git prints the matching rule):

```powershell
git check-ignore -v --no-index .env database/telejoin.db sessions/telegram.session backend/build/telejoin-backend.exe release/TeleJoin-Manager-Setup.exe
```

## 4. Verify Milestone 2 (backend foundation)

Run all backend tests from the repository root:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Expected final line: `259 passed, 1 warning` (one third-party deprecation warning from Starlette's TestClient is expected and harmless). The suite takes under two minutes because `test_run_backend.py` starts the real backend process several times.

Run only the fast tests while developing:

```powershell
backend\.venv\Scripts\python.exe -m pytest backend\tests -q --ignore=backend\tests\test_run_backend.py
```

Expected final line: `253 passed, 1 warning`. The Milestone 4-8–7 tests (`test_session_crypto.py`, `test_telegram_auth.py`, `test_queue_api.py`, `test_join_worker.py`, `test_m7_api.py`) and the V2 tests (`test_migrations_v2.py`, `test_accounts_api.py`, `test_links_api.py`, `test_account_data_api.py`, `test_account_worker.py`) need Windows because they use real DPAPI calls, and they never contact Telegram: fakes are injected through `create_app(...)` and the join worker uses protocol-shaped fake Telethon clients and a mutable clock.

To install the Milestone 4 backend dependencies on a fresh checkout:

```powershell
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

The manual test flow in section 8 of [backend.md](backend.md) also works for Telegram endpoints (all relayed through the local backend). For the real sign-in UI use `npm start` and open **Telegram accounts**.

Optional: inspect the pinned runtime environment:

```powershell
backend\.venv\Scripts\python.exe -m pip freeze
```

To try the backend by hand (manual environment-token mode), see section 8 of [backend.md](backend.md). It is not needed for normal development because the automated tests cover the same startup, health, and shutdown paths. Runtime data created by manual runs goes to `backend\.devdata\` and is ignored by Git.

## 5. Verify Milestones 3-8 (desktop shell, Telegram auth, links, queue, join worker, analytics/settings/notifications, hardening)

From the repository root:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
npm install        # only needed on a fresh checkout; already done on this machine
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
npm run typecheck
npm run test:unit
npm run test:smoke
npm run test:e2e
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
```

Expected results:

- `npm run typecheck` exits with code 0 and no output.
- `npm run test:unit` prints `tests 105`, `pass 105`, `fail 0` (one test starts the real Python backend and restarts it). Includes backend client parsing for V1/V2 queue/history/settings/dashboard/link/account/batch APIs and renderer network policy, export endpoints, explicit V1/V2 start/export/delete confirmation validation, notification watcher behavior (including multi-account queues), data-reset safety (including the child-process cwd sentinel), and preload channel sync.
- `npm run test:smoke` runs two real Electron launches (hidden window, temporary data folder):
  - success path: `[smoke] PASSED: ready (version 0.1.0, schema 0002_v2_account_ownership, port <port>), graceful stop, no orphans`
  - failure path: `[smoke] PASSED: failure path OK (code exited_early, renderer ready, no orphans)`
- `npm run test:e2e` prints `[e2e] PASSED: 37 checks, backend ready, settings/queue/history/dashboard verified, no secret leakage, graceful stop, no orphans`.
- Backend pytest prints `259 passed, 1 warning` (`253 passed, 1 warning` without the subprocess tests).

Run the app manually:

```powershell
npm start
```

Open **Telegram accounts** in the sidebar. Save the app-level API ID and API hash from `my.telegram.org` once (they are stored encrypted and never shown again), then **Add account** with your phone number in international format, the login code Telegram sends, and your two-step password if enabled. Use the sidebar account switcher to move between accounts; any upgraded V1 data appears as a read-only **Legacy V1 data** entry. Afterward the dashboard and account page show the active account, and **Verify** re-checks the stored encrypted session with Telegram. **Disconnect** revokes the session and removes that account's encrypted session file. You can delete `%LOCALAPPDATA%\TeleJoinManager\` if you want a clean state, but that also removes the database and backups.

Then open **Link library**, paste message text/links (up to 120,000 characters per request), **Extract preview** or **Add to library**, and review the masked/duplicate results. Validate collected links, set or clear manual overrides, copy a link through the main process, or remove it with confirmation. Open **Queue**, select collected links, preview the batch (eligible / approval required / needs validation / already member / duplicates / invalid / expired), add the eligible links, and use Start (requires a connected account and an explicit confirmation dialog), Pause, Resume, Stop, Retry/Remove items, and Clear finished. While the queue is running it processes links one at a time through Telethon across accounts, verifies membership before reporting `joined`, stores `FloodWait` retry times, and pauses on genuine connection or session failures. Pause and Stop let the current Telegram call finish before stopping; closing the app stops the worker, saves any in-flight result, pauses the queue, disconnects Telethon, and checkpoints SQLite. Open **History** to see the account-scoped activity recorded for those actions and join outcomes. Only test with real accounts deliberately; automated tests never contact Telegram. The V1-compatible `TelegramScreen.tsx` / `AddLinksScreen.tsx` sources remain in the tree but the V2 sidebar routes to Telegram accounts and Link library.

Milestone 7 additions to try in the same run:

- **Dashboard analytics:** after adding links or running the queue, the analytics cards show real totals, success rate, needs-attention and pending counts, 7-day processed/joined/event totals, history total, last activity, and the 5 most recent events; **Refresh analytics** reloads them.
- **History search and export:** type text in the history search box and/or choose an event type, apply filters, confirm a page shows only matching events, then **Export CSV** (after confirming the plaintext warning) and inspect the saved file; history export must not contain private invite links.
- **Queue export:** on the Queue screen click **Export CSV**, confirm the plaintext-invitation warning, and verify the saved file contains the expected rows and that the result notice reports truncation/plaintext-invite inclusion.
- **Settings and theme:** open **Settings**, switch between System/Dark/Light, save, and confirm the theme changes and survives an app restart; toggle notification preferences and save.
- **Native notifications:** with notifications enabled and the app running, complete a queue or trigger an attention status (for example a rate limit) and confirm a Windows notification appears with a masked label and no invite code. Automated tests never trigger real notifications.
- **Delete all local data (destructive — test only with disposable data):** open the confirmation modal, verify the delete button stays disabled until the acknowledgment checkbox is checked, then confirm and check that the app exits and the data-directory contents were removed while a CSV exported elsewhere survives.

Milestone 8 additions and QA:

- Read [security.md](security.md) for the implemented controls and threat model, and [qa.md](qa.md) for the automated test matrix and the complete manual QA checklist.
- The automated E2E scenario (`npm run test:e2e`) drives the real React UI and `window.telejoin` against the real backend: it verifies CSP/no-Node globals, blocked renderer network access, confirmation gates, strict IPC validation, settings round-trip, link preview/add/duplicate masking, history search/filter, dashboard updates, UI navigation/theme, no secret in logs or the data folder, and graceful shutdown with no orphans.
- Manual security spot checks: confirm `/docs`, `/redoc`, and `/openapi.json` are unavailable, an untrusted `Host` header is rejected, logs contain no token/header/secret material, and the destructive delete-all confirmation stays disabled until acknowledged. Run destructive checks only with disposable data.

Milestone 9 additions and release build:

- Install the build-only Python dependency once: `backend\.venv\Scripts\python.exe -m pip install -r backend\requirements-build.txt`.
- Run the full release build from the repository root: `npm run dist` (or `.\scripts\build_release.ps1`). It typechecks, builds the Electron main/preload and renderer, runs PyInstaller to produce `backend\build\dist\telejoin-backend\telejoin-backend.exe` (one-directory bundle with migrations and `certifi` CA certificates), packages with electron-builder + NSIS into `release\TeleJoin-Manager-Setup.exe`, and writes `release\TeleJoin-Manager-Setup.exe.sha256`.
- Optional targeted steps: `npm run build:backend` rebuilds only the PyInstaller bundle; `.\scripts\generate_icon.py` (via the venv Python) regenerates `installer\icons\app.ico`.
- The installed app is per-user at `%LOCALAPPDATA%\Programs\TeleJoin Manager\` (no administrator rights); it includes `resources\backend\telejoin-backend.exe` and `resources\backend\_internal\`. Runtime data remains at `%LOCALAPPDATA%\TeleJoinManager\` and is preserved by upgrade and uninstall.
- The installer is unsigned; SmartScreen may warn. Verify `release\TeleJoin-Manager-Setup.exe.sha256` against `Get-FileHash ... -Algorithm SHA256` before sharing or installing.
- Follow the packaged-app verification and clean-machine checklist in [qa.md](qa.md) section 3. The packaged app ignores `TELEJOIN_DATA_DIR_OVERRIDE`; for isolated local tests, launch it with `LOCALAPPDATA` and `APPDATA` pointed at a temporary directory.
- On a machine with slow or blocked GitHub downloads, electron-builder's first build downloads Electron, NSIS, winCodeSign, and 7-Zip archives into `%LOCALAPPDATA%\electron-builder\Cache` and `%LOCALAPPDATA%\electron\Cache`. Pre-seeding those verified caches or using a reliable mirror avoids timeouts; no cache content is stored in the repository.

V2 multi-account upgrade verification:

- V2 backend tests are part of the full pytest run above (`259 passed, 1 warning`; fast subset `253 passed, 1 warning`): migration/backfill/pinned backup, app-level credentials + multi-account sessions, account-scoped links/batch queue/history/dashboard/exports, and the multi-account sequential worker.
- `npm run test:unit` passes 105 tests and `npm run test:e2e` passes 37 checks, including V2 IPC allowlist/validation/confirmation gates, account-scoped notification watching, and V2 device/preload coverage.
- After `npm run dist`, run `npm run test:packaged` (`backend\.venv\Scripts\python.exe scripts\verify_packaged.py`) to verify the built package without touching real user data. It checks the installer checksum/layout, bundled V1+V2 migrations, fresh packaged backend handshake/auth/docs 404/shutdown/no token leak, packaged backend V1→V2 upgrade with data preservation and pinned `backups\pre-v2\` backup, and packaged Electron startup/graceful-close/no-orphan checks in fresh and V1-upgrade modes using redirected `LOCALAPPDATA`/`APPDATA` (packaged builds ignore `TELEJOIN_DATA_DIR_OVERRIDE`).
- The final V2 installer was built on this machine at 142.06 MB with SHA-256 `f0e5e0650fb7d97f85fcfebe6444700c2f6276f8faa2cbd9af0313ca68aed76b`. The script does not run the NSIS installer; repeat install/upgrade/uninstall and interactive checks in a disposable clean environment per [qa.md](qa.md) section 3 before public distribution.

Close the window to shut it down; check Task Manager (or `Get-Process python -ErrorAction SilentlyContinue` for development, or `Get-Process telejoin-backend -ErrorAction SilentlyContinue` for the packaged app) and confirm no backend process remains. Manual runs store data in `%LOCALAPPDATA%\TeleJoinManager\`; remove that folder only if you do not need the data (or use **Settings → Delete all local data**).

For live reload during UI work:

```powershell
npm run dev
```

This starts Vite on `http://127.0.0.1:5173` and launches Electron once the dev server responds. Closing the Electron window ends both processes (`concurrently -k`).

See [desktop.md](desktop.md) for the process model, IPC surface, failure codes, and troubleshooting.

## 6. Milestone workflow

Each milestone follows the same loop:

1. Read the milestone goal and architecture constraints.
2. Install only the dependencies needed for that milestone.
3. Implement the smallest complete slice.
4. Run automated tests and the milestone's manual checks.
5. Update the milestone status in `README.md` and relevant docs.
6. Commit with a Conventional Commit message.
7. Explain what was built, how it works, how to test it, what remains, and the next milestone.
8. Wait for confirmation before starting the next milestone.

## 7. Coding and repository conventions

- **Line endings:** LF in Git for source and docs; CRLF on checkout for `.ps1`, `.bat`, and `.cmd` (`.gitattributes`). `.editorconfig` sets 2-space indentation by default and 4 spaces for Python.
- **Commits:** use [Conventional Commits](https://www.conventionalcommits.org/), for example `chore: initialize desktop project structure`, `feat(backend): add local API foundation and database`, `build(release): package Windows installer`.
- **Branches:** work on `main` for this solo project; do not rewrite history that has been pushed.
- **No secrets in Git:** never commit `.env*`, API tokens, private keys, Telegram `.session` files, SQLite databases, DPAPI blobs, logs, or exported CSV history.
- **Runtime data:** the packaged app writes to `%LOCALAPPDATA%\TeleJoinManager\`. Development-only runtime data belongs in an ignored folder such as `backend/.devdata/`. The unpackaged Electron app also uses `%LOCALAPPDATA%\TeleJoinManager\` unless `TELEJOIN_DATA_DIR_OVERRIDE` points it elsewhere (smoke tests use a temporary folder).
- **No network code in tests:** automated tests mock Telethon and Telegram; real accounts are used only for deliberate manual checks.
- **Dependencies:** pin exact versions in lockfiles/requirements at the milestone where they are introduced.

## 8. Environment notes

- The project directory is inside OneDrive. Dependency folders, virtual environments, build outputs, databases, and installers are ignored by Git. If OneDrive file locking causes build issues, pause OneDrive sync temporarily or exclude build directories from sync. Never place runtime user data in this folder.
- `backend\.venv` is inside OneDrive, and Python/library startup can be noticeably slower there than on a local disk (the backend test subprocesses take several seconds each). If it becomes a problem, pause OneDrive sync during development or exclude `backend\.venv` from sync. Never place runtime user data in this folder.
- Windows PowerShell 5.1 and PowerShell 7 are both acceptable for running the scripts unless a later milestone states otherwise.
- The default development target is Windows 10/11 x64. Windows ARM64, macOS, and Linux are not first-release targets.

## 9. Milestone command summary

- Milestone 4 (done): Telethon 1.46.0 and cryptography 51.0.1 are pinned in `backend\requirements.txt`; Telegram authentication endpoints, encrypted storage, IPC, and UI are implemented.
- Milestone 5 (done): link parser, queue/history endpoints, `SecretCipher`, IPC bridge, and Add links / Queue / History screens added with no new dependencies.
- Milestone 6 (done): join engine, sequential queue worker, explicit start confirmation, live queue polling, and worker tests added with no new dependencies.
- Milestone 7 (done): dashboard analytics, history search/filter, validated settings (theme and notification preferences), confirmed history/queue CSV export, native Windows notifications, and safe delete-all-local-data added with no new dependencies.
- Milestone 8 (done): security hardening, request/transport/logging/schema safeguards, renderer network block, stronger data-reset validation, and the real Electron E2E scenario added with no new dependencies.
- Milestone 9 (done): PyInstaller 6.22.3 and electron-builder 26.18.0 added for release builds; `telejoin-backend.exe` one-directory bundle, NSIS per-user installer, custom desktop-shortcut page, icon, and SHA-256 checksum script implemented. Remaining manual gate: run the clean-machine/Windows Sandbox checklist in [qa.md](qa.md) before public distribution; code signing and auto-update are not implemented.
- V2 multi-account upgrade (done, local packaged verification passed): schema/migration/backup (2A), app-level encrypted credentials + multi-account lifecycle/sessions (2B), account-scoped links/batch queue/history/dashboard/exports + multi-account sequential worker (2C), V2 desktop pages/IPC/preload (2D), and V2 installer/docs/local packaged verification. Remaining manual gate: clean-machine/Windows Sandbox validation including a V2 installer install/upgrade/uninstall pass. Known scope limits: app-level settings (no per-account settings UI yet), soft-removed accounts retained, live Telegram flows require manual testing with owned accounts.
