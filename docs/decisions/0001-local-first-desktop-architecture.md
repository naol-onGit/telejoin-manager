# ADR 0001: Local-First Windows Desktop Architecture

- **Status:** Accepted
- **Date:** 2026-12-20
- **Decision owner:** TeleJoin Manager project

## Context

The original proposal described a cloud-hosted Telegram Mini App: React frontend, FastAPI backend, PostgreSQL, a background worker, and Bot API integration. That direction was not implemented; the workspace was empty when this decision was recorded.

Three constraints drove the change in direction:

1. **Hosting and payment constraints.** The user is in Africa and cannot reliably obtain an international payment card for cloud free tiers that require card verification. Free tiers that do not require a card sleep, expire, or lack a free background worker.
2. **Telegram platform limitations.** A standard Telegram bot cannot join arbitrary groups or channels on behalf of a user's personal account. The Mini App could only guide the user to open links, not manage joining itself.
3. **Product requirements.** The product should behave like normal Windows software: download one installer, install, launch from the Start Menu, connect Telegram, paste links, and manage a persistent queue without installing developer tools or keeping a developer's PC on.

A separate compliance consideration applies: Telethon uses Telegram's client API with the user's own account. Automated joining can trigger Telegram anti-spam measures, including rate limits, restrictions, or account bans. The design must be transparent, user-confirmed, sequential, and strictly rate-limit compliant.

## Decision

Build TeleJoin Manager as a **local-first Windows desktop application**:

- **Shell:** Electron with a secure preload script and narrow IPC allowlist.
- **Renderer:** React + TypeScript + Tailwind CSS + Lucide icons.
- **Backend:** Python + FastAPI + SQLAlchemy, running only on loopback, packaged as `telejoin-backend.exe` with PyInstaller (one-directory build).
- **Telegram:** Telethon using the user's authenticated personal account. No Bot API, Mini App `initData`, or cloud auth.
- **Database:** SQLite in `%LOCALAPPDATA%\TeleJoinManager\database\telejoin.db`, with Alembic migrations and pre-migration backups.
- **Session protection:** Telethon session and private invite links encrypted with AES-256-GCM under a random data key wrapped by Windows DPAPI.
- **Queue:** persistent SQLite-backed queue with one in-process sequential worker. Queues never auto-start; restored queues are paused. `FloodWait` is persisted as `rate_limited`.
- **Distribution:** electron-builder + NSIS producing `TeleJoin-Manager-Setup.exe`, per-user installation, Start Menu and desktop shortcuts, data preserved across upgrades and uninstall.
- **Notifications:** native Windows notifications while the app is running. No cloud bot notifications.

## Consequences

### Positive

- No recurring hosting bill, international card requirement, or cloud account needed to distribute the app.
- Works offline except when Telegram communication is required.
- Personal account credentials and session material remain on the user's machine.
- Real joining and membership checks are possible through Telethon, unlike Bot API.
- Users get a normal Windows installer and desktop experience.

### Negative and risks

- **Telegram account risk:** automated joining may lead to limits or bans. Mitigations: explicit confirmation, one account, sequential operations, FloodWait compliance, no bypass features, queue starts paused.
- **Installer trust:** without a paid code-signing certificate, SmartScreen may warn about an unknown publisher.
- **Application size:** Electron + Python produces a larger installer than a native app.
- **Local security:** a compromised Windows user session can access decrypted data while the app runs. DPAPI and encryption protect data at rest.
- **Platform scope:** first release targets Windows 10/11 x64 only.
- **Queue availability:** processing and notifications only occur while the application is open.

## Compliance guardrails

The following are mandatory and may not be removed without revisiting this ADR:

- No request for Telegram passwords, login codes, or session files through any remote service.
- No parallel join flooding, proxy rotation, multiple-account evasion, or FloodWait bypass.
- No automatic resumption of an in-progress queue after launch.
- No `joined` status without Telegram confirmation or a clearly labelled membership verification.
- No secrets, session files, invitation codes, or databases in Git or logs.

## Related documents

- [Architecture](../architecture.md)
- [Development guide](../development.md)
- [README](../../README.md)
