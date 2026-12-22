# QA and Release Checklist (Milestone 8)

This checklist covers automated verification and manual QA for the desktop app. Automated tests never contact Telegram; manual Telegram/queue checks use your own account deliberately. Destructive checks must only be run with disposable data.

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
  - success: `[smoke] PASSED: ready (version 0.1.0, schema 0001_initial, port <port>), graceful stop, no orphans`
  - failure: `[smoke] PASSED: failure path OK (code exited_early, renderer ready, no orphans)`
- `npm run test:e2e`: `[e2e] PASSED: 32 checks, backend ready, settings/queue/history/dashboard verified, no secret leakage, graceful stop, no orphans`.
- Backend pytest: `211 passed, 1 warning` (fast subset without `test_run_backend.py`: `205 passed, 1 warning`). The one warning is Starlette's `TestClient` deprecation notice from the pinned dependency set. The full run takes about two minutes because `test_run_backend.py` starts real backend subprocesses.
- `scripts/verify_repository.ps1`: `Repository verification passed.`

The E2E scenario (`tests/electron-e2e.cjs` + `electron/e2e.ts`) runs inside the real sandboxed renderer of the built app with a temporary `TeleJoinManager` data folder. It checks:

1. Preload namespaces exactly match the allowlist; no Node.js globals; no filesystem/shell/ipcRenderer bridge.
2. Production CSP includes `connect-src 'none'`; a real `fetch()` to the internet fails/is blocked; dashboard renders "Local service connected" from live backend state.
3. `system.getState()` returns ready backend with schema `0001_initial`.
4. Confirmation gates reject queue start/export/delete-all without explicit `true`; a confirmed start without a Telegram account returns `telegram_not_connected`.
5. Strict IPC validation rejects unknown settings fields, invalid history paging, and invalid queue item IDs.
6. Settings get/update/re-read round-trips.
7. Link preview/add validates public + private links, masks the private invite hash, persists both, detects duplicate queue entries with `duplicateQueue: 1`, and never leaks the invite code.
8. History event-type filter and query search return matching events; dashboard totals reflect queue/history and update after item removal.
9. React UI navigation: Settings screen, saved light theme applied, History screen, back to Dashboard, no bridge error.
10. Whole data folder is scanned for the private invite code; logs are scanned for token/Authorization header material.
11. Exit code 0, renderer ready, graceful backend stop logged, backend PID gone, and no PowerShell-visible process still references the data folder.

## 2. Manual QA checklist

Use `npm start` (or a packaged build once Milestone 9 exists). Apply the destructive steps only with disposable data.

### Startup, failure, shutdown

- [ ] Fresh launch shows the loading screen, then the dashboard with backend version `0.1.0`, schema `0001_initial`, database OK, loopback port, and real data/log paths.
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

## 3. Release readiness gate for Milestone 9

Before packaging and distributing:

- [ ] All automated checks above pass on a clean checkout.
- [ ] `git status` is clean and `scripts/verify_repository.ps1` passes (no secrets/runtime/build outputs staged).
- [ ] Manual QA checklist passes on a disposable profile.
- [ ] Decide on code signing; verify installer and backend executable hashes.
- [ ] Test the NSIS installer on a clean Windows machine or Windows Sandbox: per-user install, Start Menu shortcut, optional desktop shortcut, data preserved across upgrade/uninstall, no Python/Node installed.
- [ ] Re-run the E2E scenario against the packaged app if packaging changes renderer/backend loading paths (Milestone 9 adds this check).
