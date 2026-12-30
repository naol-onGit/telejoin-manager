"""Verify the built Windows release package without touching real user data.

Run after ``npm run dist`` from the repository root:

    backend\\.venv\\Scripts\\python.exe scripts\\verify_packaged.py

Checks performed:
  1. Installer checksum matches ``release\\TeleJoin-Manager-Setup.exe.sha256``.
  2. The bundled backend includes V1 and V2 Alembic migrations.
  3. A fresh packaged backend starts, reports schema 0002, serves authenticated
     API calls, hides docs, stops gracefully, and never logs the token.
  4. A packaged backend upgrades a V1 database in a temporary data folder,
     preserves accounts/queue/links/history/settings, and creates the pinned
     pre-V2 backup bundle.
  5. The packaged Electron app (win-unpacked) reaches backend ready with
     redirected LOCALAPPDATA/APPDATA, shuts down cleanly on window close, leaves
     no orphaned backend, and passes fresh + V1-upgrade checks.

All temporary data lives under a unique directory in the system temp folder
and is removed afterward. The real %LOCALAPPDATA%\\TeleJoinManager is untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
UNPACKED = REPO / "release" / "win-unpacked"
APP_EXE = UNPACKED / "TeleJoin Manager.exe"
BACKEND_EXE = UNPACKED / "resources" / "backend" / "telejoin-backend.exe"
INSTALLER = REPO / "release" / "TeleJoin-Manager-Setup.exe"
CHECKSUM = REPO / "release" / "TeleJoin-Manager-Setup.exe.sha256"
TOKEN = "p" * 48


def read_line_with_timeout(stream, timeout: float) -> str:
    result: queue.Queue[str] = queue.Queue()

    def reader() -> None:
        result.put(stream.readline())

    threading.Thread(target=reader, daemon=True).start()
    return result.get(timeout=timeout)


def http(method: str, url: str, *, body=None, token: str | None = TOKEN):
    data = None
    headers: dict[str, str] = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["X-TeleJoin-Token"] = token
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            parsed = raw
        return exc.code, parsed


class RunningBackend:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.proc: subprocess.Popen[str] | None = None
        self.ready: dict | None = None

    def start(self) -> dict:
        self.proc = subprocess.Popen(
            [str(BACKEND_EXE)],
            cwd=str(BACKEND_EXE.parent),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(
            json.dumps({"token": TOKEN, "data_dir": str(self.data_dir)}) + "\n"
        )
        self.proc.stdin.flush()
        line = read_line_with_timeout(self.proc.stdout, 60)
        if not line:
            raise AssertionError("packaged backend did not emit a ready event")
        self.ready = json.loads(line)
        if self.ready.get("event") != "ready":
            raise AssertionError(f"unexpected handshake event: {self.ready}")
        return self.ready

    def stop(self) -> str:
        assert self.ready and self.proc
        base = f"http://127.0.0.1:{self.ready['port']}/api/v1"
        status, payload = http("POST", f"{base}/system/shutdown")
        if status != 202 or payload != {"status": "shutting_down"}:
            raise AssertionError((status, payload))
        code = self.proc.wait(timeout=30)
        if code != 0:
            raise AssertionError(f"packaged backend exited with {code}")
        if self.proc.stdin:
            self.proc.stdin.close()
        return self.proc.stderr.read() if self.proc.stderr else ""

    def cleanup(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass


def assert_no_token(*texts: str) -> None:
    for text in texts:
        if TOKEN in text:
            raise AssertionError("launch token leaked into logs")
        lowered = text.lower()
        if "x-telejoin-token" in lowered or "authorization: bearer" in lowered:
            raise AssertionError("token/Authorization header material leaked into logs")


def verify_layout_and_checksum() -> None:
    for required in (APP_EXE, BACKEND_EXE, INSTALLER, CHECKSUM):
        if not required.is_file():
            raise AssertionError(f"missing built artifact: {required}")
    for required in (
        UNPACKED / "resources" / "app.asar",
        BACKEND_EXE.parent / "_internal" / "migrations" / "versions" / "0001_initial_schema.py",
        BACKEND_EXE.parent / "_internal" / "migrations" / "versions" / "0002_v2_account_ownership.py",
    ):
        if not required.is_file():
            raise AssertionError(f"missing packaged file: {required}")

    digest = hashlib.sha256(INSTALLER.read_bytes()).hexdigest()
    expected_line = f"{digest}  TeleJoin-Manager-Setup.exe\n"
    actual = CHECKSUM.read_text(encoding="utf-8")
    if actual != expected_line:
        raise AssertionError("installer checksum file does not match the built installer")
    size_mb = INSTALLER.stat().st_size / (1024 * 1024)
    print(f"PASS checksum and package layout: installer {size_mb:.2f} MB, sha256 {digest}")


def verify_backend_fresh() -> None:
    root = Path(tempfile.mkdtemp(prefix="telejoin-packaged-backend-fresh-"))
    data_dir = root / "TeleJoinManager"
    backend = RunningBackend(data_dir)
    try:
        ready = backend.start()
        if ready.get("version") != "0.1.0":
            raise AssertionError(ready)
        base = f"http://127.0.0.1:{ready['port']}/api/v1"
        status, health = http("GET", f"{base}/health")
        if (
            status != 200
            or health["status"] != "ok"
            or health["database"]["schema_revision"] != "0002_v2_account_ownership"
        ):
            raise AssertionError(health)
        status, _ = http("GET", f"http://127.0.0.1:{ready['port']}/docs", token=None)
        if status != 404:
            raise AssertionError(f"/docs returned {status}")
        status, _ = http("GET", f"{base}/queue")
        if status != 200:
            raise AssertionError(f"/queue returned {status}")
        status, accounts = http("GET", f"{base}/accounts")
        if status != 200 or accounts != {"accounts": []}:
            raise AssertionError(accounts)
        status, creds = http("GET", f"{base}/telegram/credentials")
        if status != 200 or creds != {"configured": False}:
            raise AssertionError(creds)
        if not (data_dir / "database" / "telejoin.db").is_file():
            raise AssertionError("database was not created")
        stderr = backend.stop()
        log_text = (data_dir / "logs" / "backend.log").read_text(encoding="utf-8")
        assert_no_token(log_text, stderr)
        if "Backend stopped" not in log_text:
            raise AssertionError("graceful stop was not logged")
        print("PASS packaged backend (fresh): schema 0002, auth API, docs 404, graceful stop, no token logs")
    finally:
        backend.cleanup()
        shutil.rmtree(root, ignore_errors=True)


def seed_v1_database(data_dir: Path) -> None:
    (data_dir / "database").mkdir(parents=True, exist_ok=True)
    (data_dir / "config").mkdir(parents=True, exist_ok=True)
    (data_dir / "sessions").mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "database" / "telejoin.db"

    sys.path.insert(0, str(REPO / "backend"))
    from alembic import command
    from app.services.migration_service import build_alembic_config

    config = build_alembic_config(db_path, REPO / "backend" / "migrations")
    command.upgrade(config, "0001_initial")

    connection = sqlite3.connect(str(db_path))
    now = "2026-12-01 00:00:00.000000"
    try:
        connection.execute(
            "INSERT INTO telegram_account (id, telegram_user_id, username, display_name, phone_masked, session_file, is_authorized, connected_at, last_verified_at, created_at, updated_at) "
            "VALUES (1, 555, 'v1_user', 'V1 User', '+1***1111', 'telegram.session.enc', 1, ?, ?, ?, ?)",
            (now, now, now, now),
        )
        connection.execute(
            "INSERT INTO queues (id, name, status, created_at, updated_at) VALUES (1, 'Join queue', 'idle', ?, ?)",
            (now, now),
        )
        connection.execute(
            "INSERT INTO queue_items (id, queue_id, position, link_type, normalized_url, public_username, invite_url_encrypted, fingerprint, status, attempt_count, created_at, updated_at) "
            "VALUES (1, 1, 1, 'public_username', 'https://t.me/v1_group', 'v1_group', NULL, ?, 'pending', 0, ?, ?)",
            ("a" * 64, now, now),
        )
        connection.execute(
            "INSERT INTO activity_logs (id, event_type, queue_id, queue_item_id, message, details_json, created_at) "
            "VALUES (1, 'link_added', 1, 1, 'Added V1 link', NULL, ?)",
            (now,),
        )
        connection.execute(
            "INSERT INTO app_settings (key, value_json, updated_at) VALUES ('app_preferences', ?, ?)",
            (
                json.dumps(
                    {
                        "theme": "dark",
                        "notifications_enabled": False,
                        "notify_on_complete": True,
                        "notify_on_attention": True,
                    }
                ),
                now,
            ),
        )
        connection.commit()
    finally:
        connection.close()

    (data_dir / "config" / "session.key").write_bytes(b"simulated-dpapi-key")
    (data_dir / "config" / "telegram_credentials.enc").write_bytes(b"simulated-credentials")
    (data_dir / "sessions" / "telegram.session.enc").write_bytes(b"simulated-session")


def assert_v1_data_preserved(data_dir: Path) -> None:
    db_path = data_dir / "database" / "telejoin.db"
    connection = sqlite3.connect(str(db_path))
    try:
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        if revision != "0002_v2_account_ownership":
            raise AssertionError(revision)
        counts = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("telegram_account", "queue_items", "collected_links", "activity_logs")
        }
        if counts != {
            "telegram_account": 1,
            "queue_items": 1,
            "collected_links": 1,
            "activity_logs": 1,
        }:
            raise AssertionError(counts)
    finally:
        connection.close()

    pinned_root = data_dir / "backups" / "pre-v2"
    bundles = [path for path in pinned_root.iterdir() if path.is_dir()] if pinned_root.is_dir() else []
    if len(bundles) != 1:
        raise AssertionError(f"expected one pinned pre-V2 bundle, got {bundles}")
    bundle = bundles[0]
    if (bundle / "config" / "session.key").read_bytes() != b"simulated-dpapi-key":
        raise AssertionError("pinned backup did not preserve config/session.key")
    if (bundle / "sessions" / "telegram.session.enc").read_bytes() != b"simulated-session":
        raise AssertionError("pinned backup did not preserve session file")
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest.get("previous_revision") != "0001_initial"
        or manifest.get("target_revision") != "0002_v2_account_ownership"
    ):
        raise AssertionError(manifest)


def verify_backend_v1_upgrade() -> None:
    root = Path(tempfile.mkdtemp(prefix="telejoin-packaged-backend-v1-"))
    data_dir = root / "TeleJoinManager"
    seed_v1_database(data_dir)
    backend = RunningBackend(data_dir)
    try:
        ready = backend.start()
        base = f"http://127.0.0.1:{ready['port']}/api/v1"
        status, health = http("GET", f"{base}/health")
        if status != 200 or health["database"]["schema_revision"] != "0002_v2_account_ownership":
            raise AssertionError(health)
        status, accounts = http("GET", f"{base}/accounts")
        if status != 200 or len(accounts["accounts"]) != 1:
            raise AssertionError(accounts)
        account = accounts["accounts"][0]
        if account["account_kind"] != "telegram" or account["connected"] is not True:
            raise AssertionError(account)
        status, queue_payload = http("GET", f"{base}/accounts/1/queue")
        if status != 200 or queue_payload["total"] != 1:
            raise AssertionError(queue_payload)
        if queue_payload["items"][0]["public_username"] != "v1_group":
            raise AssertionError(queue_payload)
        status, links = http("GET", f"{base}/accounts/1/links")
        if status != 200 or links["total"] != 1:
            raise AssertionError(links)
        status, history = http("GET", f"{base}/accounts/1/history")
        if status != 200 or history["total"] != 1 or history["events"][0]["account_id"] != 1:
            raise AssertionError(history)
        status, settings = http("GET", f"{base}/settings")
        if status != 200 or settings["theme"] != "dark" or settings["notifications_enabled"] is not False:
            raise AssertionError(settings)
        status, legacy_queue = http("GET", f"{base}/queue")
        if status != 200 or legacy_queue["total"] != 1:
            raise AssertionError(legacy_queue)
        stderr = backend.stop()
        log_text = (data_dir / "logs" / "backend.log").read_text(encoding="utf-8")
        assert_no_token(log_text, stderr)
        assert_v1_data_preserved(data_dir)
        print("PASS packaged backend (V1 upgrade): schema 0002, data preserved, pinned pre-V2 backup, graceful stop")
    finally:
        backend.cleanup()
        shutil.rmtree(root, ignore_errors=True)


def find_packaged_backend_processes() -> list[str]:
    script = (
        "$ErrorActionPreference='SilentlyContinue';"
        f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -eq '{BACKEND_EXE}' }} | "
        "ForEach-Object { '{0} {1}' -f $_.ProcessId, $_.CommandLine }"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=20,
    )
    return [line for line in result.stdout.splitlines() if line.strip()]


def wait_for(predicate, timeout: float = 90.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.25)
    return None


def close_main_window(pid: int) -> None:
    script = (
        f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
        "if ($p) { [void]$p.CloseMainWindow() }"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=20,
    )


def verify_packaged_app(mode: str) -> None:
    root = Path(tempfile.mkdtemp(prefix=f"telejoin-packaged-app-{mode}-"))
    local_app_data = root / "LocalAppData"
    app_data = root / "AppData"
    data_dir = local_app_data / "TeleJoinManager"
    local_app_data.mkdir(parents=True, exist_ok=True)
    app_data.mkdir(parents=True, exist_ok=True)
    if mode == "v1-upgrade":
        seed_v1_database(data_dir)

    env = os.environ.copy()
    for key in (
        "VITE_DEV_SERVER_URL",
        "TELEJOIN_TOKEN",
        "TELEJOIN_DATA_DIR",
        "TELEJOIN_PYTHON",
        "TELEJOIN_SMOKE_REPORT",
        "TELEJOIN_E2E_REPORT",
        "TELEJOIN_DATA_DIR_OVERRIDE",
        "ELECTRON_RUN_AS_NODE",
    ):
        env.pop(key, None)
    env["LOCALAPPDATA"] = str(local_app_data)
    env["APPDATA"] = str(app_data)

    proc = subprocess.Popen(
        [str(APP_EXE)],
        cwd=str(APP_EXE.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        electron_log = data_dir / "logs" / "electron.log"
        backend_log = data_dir / "logs" / "backend.log"

        def ready() -> bool:
            if not electron_log.is_file() or not backend_log.is_file():
                return False
            electron_text = electron_log.read_text(encoding="utf-8", errors="replace")
            backend_text = backend_log.read_text(encoding="utf-8", errors="replace")
            return (
                "Backend ready on 127.0.0.1:" in electron_text
                and "Database ready" in backend_text
            )

        if not wait_for(ready):
            raise AssertionError(
                f"packaged app did not reach ready ({mode}); "
                f"electron log: {electron_log.read_text(encoding='utf-8', errors='replace') if electron_log.exists() else 'missing'}; "
                f"backend log: {backend_log.read_text(encoding='utf-8', errors='replace') if backend_log.exists() else 'missing'}"
            )
        time.sleep(2.0)
        close_main_window(proc.pid)
        try:
            code = proc.wait(timeout=40)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise AssertionError(f"packaged app did not exit after WM_CLOSE ({mode})")
        if code != 0:
            raise AssertionError(f"packaged app exited with code {code} ({mode})")
        if not wait_for(lambda: not find_packaged_backend_processes(), timeout=15):
            raise AssertionError(
                f"orphaned packaged backend process ({mode}): {find_packaged_backend_processes()}"
            )

        electron_text = electron_log.read_text(encoding="utf-8")
        backend_text = backend_log.read_text(encoding="utf-8")
        if "packaged=true" not in electron_text:
            raise AssertionError("packaged app log does not mark packaged=true")
        if "Shutdown requested" not in electron_text or "Shutdown complete" not in electron_text:
            raise AssertionError("packaged app did not complete graceful shutdown")
        if "Backend stopped" not in backend_text or "Database ready" not in backend_text:
            raise AssertionError("packaged backend did not log readiness and graceful stop")
        assert_no_token(electron_text, backend_text)

        db_path = data_dir / "database" / "telejoin.db"
        if not db_path.is_file():
            raise AssertionError("packaged app did not create the database")
        connection = sqlite3.connect(str(db_path))
        try:
            revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            if revision != "0002_v2_account_ownership":
                raise AssertionError(revision)
        finally:
            connection.close()
        if mode == "v1-upgrade":
            assert_v1_data_preserved(data_dir)
        print(
            f"PASS packaged Electron app ({mode}): redirected data dir, backend ready, "
            "graceful close, schema 0002, no orphans, no token logs"
        )
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)
        for stream in (proc.stdout, proc.stderr):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass
        shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    verify_layout_and_checksum()
    verify_backend_fresh()
    verify_backend_v1_upgrade()
    verify_packaged_app("fresh")
    verify_packaged_app("v1-upgrade")
    print("ALL PACKAGED VERIFICATION CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
