# QA and Release Checklist (Milestone 9 + V2)

This checklist covers automated verification, packaged-app checks, and manual QA for the desktop app, including the V2 multi-account upgrade. Automated tests never contact Telegram; manual Telegram/queue checks use your own account deliberately. Destructive checks must only be run with disposable data.

## 1. Automated verification (offline, no Telegram contact)

Run from the repository root:

```powershell
Set-Location "C:\Users\naoly\OneDrive\Documents\Default Project"
npm run typecheck
npm run test:unit
npm run test:smoke
npm run test:e2e
backend\.venv\Scripts\python.exe -m pytest backend\tests -q
.\scripts\verify_repository.ps1
npm run test:packaged   # only after npm run dist and only with the V2 release build present
```

Expected results:

- `npm run typecheck`: exit code 0, no diagnostics.
- `npm run test:unit`: 105 Node tests, all passing. Covers locator, V1/V2 API client parsers/validators, preload allowlist, IPC sender/input/confirmation validation, renderer network policy, notifications, data-reset safety, and backend manager (including a real Python backend).
- `npm run test:smoke`: two real Electron launches:
  - success: `[smoke] PASSED: ready (version 0.1.0, schema 0002_v2_account_ownership, port <port>), graceful stop, no orphans`
  - failure: `[smoke] PASSED: failure path OK (code exited_early, renderer ready, no orphans)`
- `npm run test:e2e`: `[e2e] PASSED: 37 checks, backend ready, settings/queue/history/dashboard verified, no secret leakage, graceful stop, no orphans`.
- Backend pytest: `259 passed, 1 warning` (fast subset without `test_run_backend.py`: `253 passed, 1 warning`). The one warning is Starlette's `TestClient` deprecation notice from the pinned dependency set. The full run takes under two minutes because `test_run_backend.py` starts real backend subprocesses.
- `scripts/verify_repository.ps1`: `Repository verification passed.`
- `npm run test:packaged`: five PASS lines (checksum/layout, packaged backend fresh, packaged backend V1 upgrade, packaged Electron app fresh, packaged Electron app V1 upgrade) followed by `ALL PACKAGED VERIFICATION CHECKS PASSED`. The script verifies only `release\win-unpacked` and the bundled backend in temporary directories; it does not install the NSIS package or touch real `%LOCALAPPDATA%\TeleJoinManager\` data.

The E2E scenario (`tests/electron-e2e.cjs` + `electron/e2e.ts`) runs inside the real sandboxed renderer of the built app with a temporary `TeleJoinManager` data folder. Its 37 checks cover:

1. Preload namespaces exactly match the allowlist (including `accounts` and `links`); no Node.js globals; no filesystem/shell/ipcRenderer bridge.
2. Production CSP includes `connect-src 'none'`; a real `fetch()` to the internet fails/is blocked; dashboard renders "Local service connected" from live backend state.
3. `system.getState()` returns ready backend with schema `0002_v2_account_ownership`.
4. Confirmation gates reject V1 and account-scoped queue start/export/delete-all without explicit `true`; a confirmed start without a Telegram account returns `telegram_not_connected`.
5. Strict IPC validation rejects unknown settings fields, invalid history paging, invalid queue item IDs, invalid V2 account/link/batch IDs and empty batch selections.
6. Settings get/update/re-read round-trips.
7. V2 `accounts.list` returns the isolated account-record envelope; invalid account/link/copy queries are rejected before fetch.
8. Link preview/add validates public + private links, masks the private invite hash, persists both, detects duplicate queue entries with `duplicateQueue: 1`, and never leaks the invite code.
9. History event-type filter and query search return matching events; dashboard totals reflect queue/history and update after item removal.
10. React UI navigation: Settings screen, saved light theme applied, History screen, back to Dashboard, no bridge error.
11. Whole data folder is scanned for the private invite code; logs are scanned for token/Authorization header material.
12. Exit code 0, renderer ready, graceful backend stop logged, backend PID gone, and no PowerShell-visible process still references the data folder.

Backend pytest additionally covers the V2 schema/backfill and pinned backup (`test_migrations_v2.py`), app-level credentials and per-account sign-in/session isolation (`test_accounts_api.py`, `test_telegram_auth.py`), account-scoped links/batch queue/scoped history/dashboard/exports (`test_links_api.py`, `test_account_data_api.py`), and the multi-account sequential worker (`test_account_worker.py`).

## 2. Manual QA checklist

Use `npm start` (unpackaged) or the installed `TeleJoin-Manager-Setup.exe` app (packaged). Apply the destructive steps only with disposable data.

### Startup, failure, shutdown

- [ ] Fresh launch shows the loading screen, then the dashboard with backend version `0.1.0`, schema `0002_v2_account_ownership`, database OK, loopback port, and real data/log paths.
- [ ] Dashboard analytics load from the live backend; **Refresh analytics** works.
- [ ] Failure diagnostics: in an unpackaged build, launch with `TELEJOIN_PYTHON` pointing at a non-existent executable (or temporarily break the venv path). Confirm the diagnostics screen shows code, exit code, recent redacted output, and **Retry / Open logs folder / Exit** all work. Retry after fixing the path recovers.
- [ ] Close the window while the queue is idle: app exits cleanly; Task Manager / `Get-Process python -ErrorAction SilentlyContinue` shows no remaining backend process.
- [ ] Kill Electron from Task Manager while the backend is running: the backend exits on its own (parent-pipe watcher) and no Python process remains.
- [ ] Start the app twice: the single-instance lock focuses the existing window.

### Telegram account

- [ ] On **Telegram accounts**, save app-level API ID/hash, then sign in with your phone, login code, and 2FA password if enabled; confirm masked phone/username appear and raw credentials are not shown again.
- [ ] Verify connection succeeds; disconnect and confirm that account's session file is removed and the account shows disconnected.
- [ ] Submit a wrong code: error message and hint appear, no crash, and no code/password appears in logs.
- [ ] Confirm no `telegram.session`, `account-*.session.enc`, API hash, login code, or password contents appear in `logs\backend.log` or `logs\electron.log`.

### Links and queue

- [ ] Paste message text with a mix of public usernames, post links, `tg://` links, private invites, invalid strings, and duplicates into **Link library**; Extract preview / Add review badges and summary counts are correct.
- [ ] Private invite codes are masked everywhere before and after adding; screenshots/logs do not show the code.
- [ ] Add valid links; totals increase; adding the same batch again reports duplicates and adds nothing. Validate, set/clear an override, copy (private URL never displayed), and remove with confirmation.
- [ ] A 120,001-character input is rejected. Selecting no links for queue batch preview is rejected; selecting links previews outcomes/summary and adds only eligible/approval-required links.
- [ ] Queue start without a connected account for the selected account is disabled/shows a connect prompt; the IPC/backend gate returns `telegram_not_connected`.
- [ ] Start with an account: confirmation modal appears; Cancel changes nothing; Start queues sequentially and live progress updates.
- [ ] Pause/Stop let the current Telegram call finish; Resume works only with a connected account; Stop keeps pending items.
- [ ] Retry/Remove behave as labeled (Remove disabled for processing items); Clear finished removes only finished items.
- [ ] Close and reopen while a queue is running: after restart the queue is paused and no join auto-starts; the interrupted item is pending and re-checks membership before joining again.
- [ ] If a rate limit occurs, item status is `rate_limited` with a retry time; it is not retried before that time; later items do not bypass it.

### History, dashboard, settings, notifications

- [ ] History shows newest-first events with search, event-type filter, clear filters, Refresh, and Load more; no invite codes appear.
- [ ] History CSV export requires confirmation, saves through the native dialog, has safe headers/rows, and does not include invite codes; Cancel saves nothing.
- [ ] Queue CSV export shows the plaintext-invite warning; after confirming, saved rows include decrypted invitation links; Cancel saves nothing.
- [ ] Spreadsheet formula-like text starting with `=`, `+`, `-`, or `@` is prefixed with `'` in exported CSV.
- [ ] Settings theme System/Dark/Light applies immediately, saves, and survives restart; notification toggles persist and clear unsaved-change state.
- [ ] With notifications enabled, queue completion/pause/attention transitions raise a Windows notification with a masked label and no invite code; disabling the relevant toggle suppresses it.

### Delete all local data (destructive; disposable data only)

- [ ] Button is disabled until the acknowledgment checkbox is checked; Cancel closes without deleting.
- [ ] Confirm the deletion: the app exits, the data folder exists but its contents are removed (database, sessions, config/key, logs, backups, Electron profile), and a CSV exported elsewhere survives.
- [ ] Attempting the IPC call with `false`, a string, or an object is rejected with `confirmation_required`.
- [ ] Confirm no files outside `%LOCALAPPDATA%\TeleJoinManager\` were touched.

### Security spot checks

- [ ] `logs\electron.log` and `logs\backend.log` contain no launch token, `Authorization: Bearer`, API hash, login code, 2FA password, session string, or private invite code.
- [ ] With DevTools unavailable in a packaged build, the renderer still has no Node globals (the E2E test asserts this in the built app).
- [ ] An untrusted host header (`Host: evil.example`) gets `400`; unauthenticated API calls get `401`; `/docs`, `/redoc`, `/openapi.json` return `404`; responses carry the security headers.
- [ ] A request body over 1 MiB gets `413`.

### V2 multi-account upgrade (manual, disposable data for destructive steps)

- [ ] Fresh launch with no accounts shows the account switcher empty state, a usable Dashboard/Link library/Queue/History, and the Telegram accounts page prompting for app-level API ID/API hash.
- [ ] Save app-level credentials; confirm only **Configured** status is shown afterward (API ID/hash never redisplayed); restart and confirm they persist; attempting to delete credentials while accounts exist is rejected with a clear message.
- [ ] Add two Telegram accounts (use accounts you own): sign in with phone, login code, and 2FA if enabled; confirm isolated session files (`telegram.session.enc` / `account-<id>.session.enc`), masked phone/username, and independent connection status.
- [ ] Add one account's link in the Link library; switch accounts and confirm the other account does not see it. Paste duplicate/already-present links; confirm appropriate `added` / `duplicate` results and masked private invites.
- [ ] Validate links, set and clear a manual override, remove a link with confirmation, and confirm the read-only legacy account (if present from a V1 upgrade) rejects every mutation.
- [ ] In Queue, select collected links, preview a batch, confirm outcome entries/summary, add eligible links, then start after the confirmation modal. Confirm only that account's queue changes and another account's queue can still be started independently; only one item processes at a time overall.
- [ ] Switch accounts and confirm Dashboard analytics, Queue state, History events, and CSV exports are isolated; History CSV contains no invite secrets; queue CSV warns about plaintext invites and is written only through the save dialog.
- [ ] Copy a private link from the Link library and confirm the clipboard receives the URL while the UI/logs/history show only masked values (and copy failures are reported without exposing the URL).
- [ ] Enable notifications and confirm queue transitions from multiple accounts produce masked Windows notifications.
- [ ] Update a V1 data folder via the packaged backend/app and confirm accounts, queue items, links, history, settings, and `backups\pre-v2\` are preserved; the legacy V1 data entry is selectable and read-only.
- [ ] Settings (theme/notifications) are app-level and apply across account switches; per-account settings UI is not yet implemented.

## 3. Release build and packaged-app verification (Milestone 9 + V2)

### 3.1 Build the release

Run from the repository root (requires `backend\requirements-build.txt` and `npm install`):

```powershell
npm run dist
```

Expected results:

- `backend\build\dist\telejoin-backend\telejoin-backend.exe` exists (one-directory bundle with `_internal\`, migrations, and CA certificates).
- `release\TeleJoin-Manager-Setup.exe` and `release\TeleJoin-Manager-Setup.exe.sha256` exist.
- The checksum file contains `<lowercase sha256>  TeleJoin-Manager-Setup.exe`, and `Get-FileHash release\TeleJoin-Manager-Setup.exe -Algorithm SHA256` matches it.
- `release\win-unpacked\resources\backend\telejoin-backend.exe` and `resources\app.asar` exist.

Final V2 build on this machine: `release\TeleJoin-Manager-Setup.exe` is 148,959,500 bytes (142.06 MB), SHA-256 `f0e5e0650fb7d97f85fcfebe6444700c2f6276f8faa2cbd9af0313ca68aed76b`. The bundled `telejoin-backend.exe` includes migrations `0001_initial_schema.py` and `0002_v2_account_ownership.py`. Rebuilding can produce a different hash; always use the hash in the `.sha256` file generated by the same build.

### 3.2 Local packaged-app verification (performed on the development machine)

These checks were run locally and are not a substitute for the clean-machine checklist in 3.3. `npm run test:packaged` (`scripts/verify_packaged.py`) was run against the final V2 build and passed all five checks:

- [x] Checksum and package layout: installer checksum matches `release\TeleJoin-Manager-Setup.exe.sha256`; `release\win-unpacked\` contains `TeleJoin Manager.exe`, `resources\app.asar`, `resources\backend\telejoin-backend.exe`, and both bundled V1/V2 migrations.
- [x] Packaged backend, fresh data folder: stdin handshake `ready` event; authenticated health `status = ok`, database `schema_revision = 0002_v2_account_ownership`; `/docs` 404; `/api/v1/queue`, `/api/v1/accounts` (empty list) and `/api/v1/telegram/credentials` (`configured: false`) 200; `/api/v1/system/shutdown` 202; exit code 0; database/log created; token absent from logs and stderr.
- [x] Packaged backend, V1→V2 upgrade: a disposable database at `0001_initial` with one V1 account, queue item, activity row, app settings row, and simulated encrypted config/session files was upgraded on startup to `0002_v2_account_ownership`. The migrated account (`account_kind = telegram`, `connected = true`), queue item, collected link, history, settings, and V1-compatible `/api/v1/queue` were preserved; `backups\pre-v2\` contained one backup bundle with database, secret files, and manifest (`previous_revision = 0001_initial`, `target_revision = 0002_v2_account_ownership`); graceful stop succeeded; token absent from logs.
- [x] Packaged Electron app, fresh and V1-upgrade modes: launched `release\win-unpacked\TeleJoin Manager.exe` with `LOCALAPPDATA` and `APPDATA` redirected to unique temporary directories (packaged builds ignore `TELEJOIN_DATA_DIR_OVERRIDE`); `logs\electron.log` reported `packaged=true` and `Backend ready on 127.0.0.1:<port>`; `logs\backend.log` reported `Database ready` and schema `0002_v2_account_ownership`; closing the window produced exit code 0 and graceful shutdown logs; no orphaned `telejoin-backend.exe` remained; logs contained no token/Authorization material; V1-upgrade mode preserved the seeded data and pinned pre-V2 backup. Real `%LOCALAPPDATA%\TeleJoinManager\` was untouched.
- [x] Previous Milestone 9 installer lifecycle checks (performed on the earlier V1 installer, retained for the installer design): silent per-user install under `%LOCALAPPDATA%\Programs\TeleJoin Manager\` with Start Menu/desktop shortcuts and HKCU uninstall entry and no elevation; installed layout matched; silent reinstall/upgrade replaced files and preserved `%LOCALAPPDATA%\TeleJoinManager\`; silent uninstall removed application, shortcuts, and HKCU entry while preserving data; interactive pages, custom desktop-shortcut checkbox, launch-after-finish, and custom-directory uninstall behaved as designed. Installer configuration is unchanged for V2, but these lifecycle checks were not repeated with the final V2 `TeleJoin-Manager-Setup.exe`.
- [ ] V2 installer silent install → launch → reinstall/upgrade → uninstall cycle on a disposable machine or clean Windows Sandbox/VM. Because `test:packaged` verifies `release\win-unpacked\` rather than running the NSIS installer, include this in 3.3.
- [ ] Clean-machine interactive install with the desktop shortcut checked and directory choice exercised manually in 3.3; a true clean-machine test in Windows Sandbox or a clean Windows VM is still required before public distribution.

### 3.3 Manual clean-machine checklist (Windows Sandbox or clean Windows 10/11 x64 VM)

Use a fresh Windows environment with no Python, Node.js, VS Code, Git, or prior TeleJoin data. Copy `TeleJoin-Manager-Setup.exe` and `TeleJoin-Manager-Setup.exe.sha256` into the machine.

- [ ] Verify integrity before running: `Get-FileHash .\TeleJoin-Manager-Setup.exe -Algorithm SHA256` matches the `.sha256` file.
- [ ] Run `TeleJoin-Manager-Setup.exe`: expect an unsigned-publisher SmartScreen warning; confirm no administrator/UAC prompt appears.
- [ ] Interactive installer: choose an installation directory; verify the custom page after the directory page has **Create a desktop shortcut for TeleJoin Manager** checked by default. Complete one install with it checked and one with it unchecked; confirm Start Menu shortcut is always created and the desktop shortcut follows the checkbox. Confirm launch-after-finish option works.
- [ ] Confirm the app launches from the Finish page/Start Menu: loading screen → dashboard with version `0.1.0`, schema `0002_v2_account_ownership`, database OK, loopback port, and real data/log paths. No Python, Node.js, or database setup is requested.
- [ ] Confirm `%LOCALAPPDATA%\TeleJoinManager\` is created at runtime and `%LOCALAPPDATA%\Programs\TeleJoin Manager\resources\backend\telejoin-backend.exe` is running under the app (Task Manager). Confirm `logs\electron.log` and `logs\backend.log` contain no launch token, `Authorization: Bearer`, API hash, login code, 2FA password, session string, or private invite code.
- [ ] Open **Telegram accounts** and confirm the app-level API ID/API hash form appears (no raw values shown after saving); on a fresh profile no legacy account appears. Add a public link in **Link library**, preview/add it in **Queue**, and confirm the corresponding **History** events; legacy V1 data (if upgrading an existing folder) is selectable but all mutation controls are disabled.
- [ ] Change a setting (for example theme), close the app, and confirm no `telejoin-backend.exe` process remains in Task Manager.
- [ ] Launch again: saved settings, links, queue, and history persist.
- [ ] Reinstall/upgrade by running the installer over the existing installation: application files update, data under `%LOCALAPPDATA%\TeleJoinManager\` is preserved, shortcuts are correct, and the app launches (this also exercises the V2 installer over an installed V1/V2 build).
- [ ] Uninstall from Settings → Apps or the uninstaller: installation directory, Start Menu/desktop shortcuts, and HKCU uninstall entry are removed; `%LOCALAPPDATA%\TeleJoinManager\` and its contents are preserved.
- [ ] Reinstall and confirm existing data is still present; then (disposable data only) use **Settings → Delete all local data** with acknowledgment and confirm the app exits and the data-folder contents are removed.
- [ ] Packaged failure diagnostics: temporarily rename `resources\backend\telejoin-backend.exe`, launch the app, and confirm the diagnostics screen shows an error code, recent redacted output, and **Retry / Open logs folder / Exit**; restore the file and Retry recovers.
- [ ] Packaged security spot checks: `/docs`, `/redoc`, and `/openapi.json` are unavailable; renderer has no DevTools/Node access; no direct network requests succeed.
- [ ] Record installer SHA-256, Windows version, and results for the release notes.
