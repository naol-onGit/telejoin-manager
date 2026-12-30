# QA and Release Checklist (Milestone 9)

This checklist covers automated verification, packaged-app checks, and manual QA for the desktop app. Automated tests never contact Telegram; manual Telegram/queue checks use your own account deliberately. Destructive checks must only be run with disposable data.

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
```

Expected results:

- `npm run typecheck`: exit code 0, no diagnostics.
- `npm run test:unit`: 79 Node tests, all passing. Covers locator, API client parsers/validators, preload allowlist, IPC sender/input/confirmation validation, renderer network policy, notifications, data-reset safety, and backend manager (including a real Python backend).
- `npm run test:smoke`: two real Electron launches:
  - success: `[smoke] PASSED: ready (version 0.1.0, schema 0002_v2_account_ownership, port <port>), graceful stop, no orphans`
  - failure: `[smoke] PASSED: failure path OK (code exited_early, renderer ready, no orphans)`
- `npm run test:e2e`: `[e2e] PASSED: 32 checks, backend ready, settings/queue/history/dashboard verified, no secret leakage, graceful stop, no orphans`.
- Backend pytest: `225 passed, 1 warning` (fast subset without `test_run_backend.py`: `219 passed, 1 warning`). The one warning is Starlette's `TestClient` deprecation notice from the pinned dependency set. The full run takes under two minutes because `test_run_backend.py` starts real backend subprocesses.
- `scripts/verify_repository.ps1`: `Repository verification passed.`

The E2E scenario (`tests/electron-e2e.cjs` + `electron/e2e.ts`) runs inside the real sandboxed renderer of the built app with a temporary `TeleJoinManager` data folder. It checks:

1. Preload namespaces exactly match the allowlist; no Node.js globals; no filesystem/shell/ipcRenderer bridge.
2. Production CSP includes `connect-src 'none'`; a real `fetch()` to the internet fails/is blocked; dashboard renders "Local service connected" from live backend state.
3. `system.getState()` returns ready backend with schema `0002_v2_account_ownership`.
4. Confirmation gates reject queue start/export/delete-all without explicit `true`; a confirmed start without a Telegram account returns `telegram_not_connected`.
5. Strict IPC validation rejects unknown settings fields, invalid history paging, and invalid queue item IDs.
6. Settings get/update/re-read round-trips.
7. Link preview/add validates public + private links, masks the private invite hash, persists both, detects duplicate queue entries with `duplicateQueue: 1`, and never leaks the invite code.
8. History event-type filter and query search return matching events; dashboard totals reflect queue/history and update after item removal.
9. React UI navigation: Settings screen, saved light theme applied, History screen, back to Dashboard, no bridge error.
10. Whole data folder is scanned for the private invite code; logs are scanned for token/Authorization header material.
11. Exit code 0, renderer ready, graceful backend stop logged, backend PID gone, and no PowerShell-visible process still references the data folder.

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

- [ ] Sign in with your own API ID/hash, phone, login code, and 2FA password if enabled; confirm masked phone/username appear.
- [ ] Verify connection succeeds; sign out and confirm the session file is removed and the account shows disconnected.
- [ ] Submit a wrong code: error message and hint appear, no crash, and no code/password appears in logs.
- [ ] Confirm no `telegram.session`, API hash, login code, or password appears in `logs\backend.log` or `logs\electron.log`.

### Links and queue

- [ ] Paste 50 links with a mix of public usernames, post links, `tg://` links, private invites, invalid strings, and duplicates; preview badges and summary counts are correct.
- [ ] Private invite codes are masked everywhere before and after adding; screenshots/logs do not show the code.
- [ ] Add valid links; totals increase; adding the same batch again reports duplicates and adds nothing.
- [ ] Pasting 51 entries is rejected with a clear error; a 120,001-character input is rejected.
- [ ] Queue start without an account is disabled/shows connect prompt; the IPC/backend gate returns `telegram_not_connected`.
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

## 3. Release build and packaged-app verification (Milestone 9)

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

Final Milestone 9 build on this machine: `release\TeleJoin-Manager-Setup.exe` is 148,856,576 bytes (141.96 MB), SHA-256 `7ca402d5afe1a659a46f54d0c58c2ab1b09f3dadd9e4c612802d25f0fc0aca76`. Rebuilding can produce a different hash; always use the hash in the `.sha256` file generated by the same build.

### 3.2 Local packaged-app verification (performed on the development machine)

These checks were run locally and are not a substitute for the clean-machine checklist in 3.3:

- [x] Silent install `TeleJoin-Manager-Setup.exe /S`: exit code 0; per-user install under `%LOCALAPPDATA%\Programs\TeleJoin Manager\`; no administrator elevation; HKCU uninstall entry present and no HKLM entry; Start Menu shortcut and desktop shortcut created; no processes left running.
- [x] Installed layout includes `TeleJoin Manager.exe`, `Uninstall TeleJoin Manager.exe`, `resources\app.asar`, `resources\backend\telejoin-backend.exe`, and `resources\backend\_internal\`.
- [x] Packaged backend direct handshake test (V1 package): ready event, authenticated health `status = ok` / schema `0001_initial`, `/docs` 404, `/api/v1/queue` 200, `/api/v1/system/shutdown` 202, exit code 0, database/log created, bundled migrations present, token absent from logs. Re-run the check after packaging V2 and expect schema `0002_v2_account_ownership`.
- [x] Installed Electron app launched with `LOCALAPPDATA` and `APPDATA` redirected to a temporary directory (packaged builds ignore `TELEJOIN_DATA_DIR_OVERRIDE`): backend reached `ready` in `logs\electron.log`, data folders/database/logs were created, the window opened, and closing the window exited with code 0 with no orphaned `telejoin-backend.exe`; logs contained no token; real development data under `%LOCALAPPDATA%\TeleJoinManager\` was unchanged.
- [x] Silent reinstall/upgrade over the existing installation: exit code 0; application files replaced; Start Menu and desktop shortcuts present; `%LOCALAPPDATA%\TeleJoinManager\` unchanged.
- [x] Silent uninstall `/currentuser /S`: exit code 0; installation directory, shortcuts, and HKCU uninstall entry removed; `%LOCALAPPDATA%\TeleJoinManager\` preserved and unchanged.
- [x] Interactive installer pages on the development machine: installation mode and directory pages appear, the custom page after the directory page shows **Create a desktop shortcut for TeleJoin Manager** checked by default, unchecking it installs without a desktop shortcut while still creating the Start Menu shortcut, and the launch-after-finish default starts the app. Uninstalling that custom-directory install removed the installation directory, shortcuts, and HKCU entries with no leftover processes.
- [ ] Clean-machine interactive install with the desktop shortcut checked and directory choice exercised manually in 3.3; a true clean-machine test in Windows Sandbox or a clean Windows VM is still required before public distribution.

### 3.3 Manual clean-machine checklist (Windows Sandbox or clean Windows 10/11 x64 VM)

Use a fresh Windows environment with no Python, Node.js, VS Code, Git, or prior TeleJoin data. Copy `TeleJoin-Manager-Setup.exe` and `TeleJoin-Manager-Setup.exe.sha256` into the machine.

- [ ] Verify integrity before running: `Get-FileHash .\TeleJoin-Manager-Setup.exe -Algorithm SHA256` matches the `.sha256` file.
- [ ] Run `TeleJoin-Manager-Setup.exe`: expect an unsigned-publisher SmartScreen warning; confirm no administrator/UAC prompt appears.
- [ ] Interactive installer: choose an installation directory; verify the custom page after the directory page has **Create a desktop shortcut for TeleJoin Manager** checked by default. Complete one install with it checked and one with it unchecked; confirm Start Menu shortcut is always created and the desktop shortcut follows the checkbox. Confirm launch-after-finish option works.
- [ ] Confirm the app launches from the Finish page/Start Menu: loading screen → dashboard with version `0.1.0`, schema `0002_v2_account_ownership`, database OK, loopback port, and real data/log paths. No Python, Node.js, or database setup is requested.
- [ ] Confirm `%LOCALAPPDATA%\TeleJoinManager\` is created at runtime and `%LOCALAPPDATA%\Programs\TeleJoin Manager\resources\backend\telejoin-backend.exe` is running under the app (Task Manager). Confirm `logs\electron.log` and `logs\backend.log` contain no launch token, `Authorization: Bearer`, API hash, login code, 2FA password, session string, or private invite code.
- [ ] Change a setting (for example theme) and add a non-Telegram test link or verify the database exists, close the app, and confirm no `telejoin-backend.exe` process remains in Task Manager.
- [ ] Launch again: saved settings/data persist.
- [ ] Reinstall/upgrade by running the installer over the existing installation: application files update, data under `%LOCALAPPDATA%\TeleJoinManager\` is preserved, shortcuts are correct, and the app launches.
- [ ] Uninstall from Settings → Apps or the uninstaller: installation directory, Start Menu/desktop shortcuts, and HKCU uninstall entry are removed; `%LOCALAPPDATA%\TeleJoinManager\` and its contents are preserved.
- [ ] Reinstall and confirm existing data is still present; then (disposable data only) use **Settings → Delete all local data** with acknowledgment and confirm the app exits and the data-folder contents are removed.
- [ ] Packaged failure diagnostics: temporarily rename `resources\backend\telejoin-backend.exe`, launch the app, and confirm the diagnostics screen shows an error code, recent redacted output, and **Retry / Open logs folder / Exit**; restore the file and Retry recovers.
- [ ] Packaged security spot checks: `/docs`, `/redoc`, and `/openapi.json` are unavailable; renderer has no DevTools/Node access; no direct network requests succeed.
- [ ] Record installer SHA-256, Windows version, and results for the release notes.
