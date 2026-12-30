"use strict";

/**
 * Automated Electron smoke test.
 *
 *   node tests/electron-smoke.cjs            -> real Python backend, expects success
 *   node tests/electron-smoke.cjs --failure  -> broken backend, expects the failure report
 *
 * The script launches the real Electron binary against the built renderer.
 * electron/main.ts runs in smoke mode when TELEJOIN_SMOKE_REPORT is set (and
 * the app is unpackaged): after the renderer has loaded and requested state
 * over IPC, and the backend is either ready or failed, it writes a JSON report
 * and then performs the normal graceful shutdown path.
 */

const assert = require("node:assert/strict");
const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const expectFailure = process.argv.includes("--failure");
const repoRoot = path.resolve(__dirname, "..");

let electronPath;
try {
  electronPath = require("electron");
  if (typeof electronPath !== "string") {
    throw new Error("electron module did not return a path");
  }
} catch (error) {
  console.error(`Electron binary is not available: ${error.message}`);
  process.exit(1);
}

const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-smoke-"));
const dataDir = path.join(tempRoot, "TeleJoinManager");
const reportPath = path.join(tempRoot, "report.json");

const env = { ...process.env };
for (const key of [
  "VITE_DEV_SERVER_URL",
  "TELEJOIN_TOKEN",
  "TELEJOIN_DATA_DIR",
  "TELEJOIN_PYTHON",
  "TELEJOIN_SMOKE_REPORT",
  "TELEJOIN_DATA_DIR_OVERRIDE",
  "ELECTRON_RUN_AS_NODE",
]) {
  delete env[key];
}
env.TELEJOIN_DATA_DIR_OVERRIDE = dataDir;
env.TELEJOIN_SMOKE_REPORT = reportPath;
if (expectFailure) {
  // Makes the backend locator spawn Node.js against run_backend.py, which
  // exits immediately and exercises the diagnostics screen.
  env.TELEJOIN_PYTHON = process.execPath;
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === "EPERM";
  }
}

function tail(text, lines = 20) {
  return text.split(/\r?\n/).filter(Boolean).slice(-lines).join("\n");
}

function findOrphanProcesses() {
  const script = [
    "$ErrorActionPreference = 'SilentlyContinue'",
    "$needle = $env:SMOKE_DATA_DIR",
    "Get-CimInstance Win32_Process |",
    "  Where-Object { $_.CommandLine -and $_.CommandLine.Contains($needle) -and $_.ProcessId -ne $PID } |",
    "  ForEach-Object { '{0} {1}' -f $_.ProcessId, $_.Name }",
  ].join("\n");
  const result = spawnSync(
    "powershell",
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
    {
      env: { ...process.env, SMOKE_DATA_DIR: dataDir },
      encoding: "utf8",
      timeout: 20_000,
      windowsHide: true,
    }
  );
  const output = (result.stdout || "").trim();
  return output ? output.split(/\r?\n/) : [];
}

console.log(
  `[smoke] launching Electron (${expectFailure ? "failure-path" : "success-path"})...`
);

const child = spawn(electronPath, [repoRoot], {
  cwd: repoRoot,
  env,
  stdio: ["ignore", "pipe", "pipe"],
  windowsHide: true,
});

let stdout = "";
let stderr = "";
child.stdout.on("data", (chunk) => {
  stdout += chunk.toString("utf8");
});
child.stderr.on("data", (chunk) => {
  stderr += chunk.toString("utf8");
});

const hardTimeoutMs = 120_000;
let hardTimeout = setTimeout(() => {
  console.error(`[smoke] Electron did not exit within ${hardTimeoutMs / 1000}s; killing it`);
  spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
    stdio: "ignore",
    windowsHide: true,
  });
}, hardTimeoutMs);
hardTimeout.unref?.();

child.on("error", (error) => {
  clearTimeout(hardTimeout);
  console.error(`[smoke] Failed to launch Electron: ${error.message}`);
  process.exit(1);
});

child.on("exit", (code, signal) => {
  clearTimeout(hardTimeout);
  void finish(code, signal);
});

async function finish(code, signal) {
  const failures = [];
  const check = (condition, message) => {
    if (!condition) {
      failures.push(message);
    }
  };

  let report = null;
  if (fs.existsSync(reportPath)) {
    try {
      report = JSON.parse(fs.readFileSync(reportPath, "utf8"));
    } catch (error) {
      failures.push(`Report is not valid JSON: ${error.message}`);
    }
  } else {
    failures.push("Smoke report was not written");
  }

  if (expectFailure) {
    check(code === 1, `Expected exit code 1, got ${code} (signal ${signal ?? "none"})`);
    if (report) {
      check(report.rendererReady === true, "Renderer did not report ready");
      check(report.backend?.phase === "failed", `Expected backend.phase failed, got ${report.backend?.phase}`);
      check(report.backend?.failure?.code === "exited_early", `Expected exited_early, got ${report.backend?.failure?.code}`);
      check(typeof report.backend?.failure?.stderrTail?.length === "number", "Expected stderr diagnostics");
      check(typeof report.backend?.failure?.hint === "string" && report.backend.failure.hint.length > 0, "Expected a failure hint");
      check(report.problems?.length === 0, `Unexpected renderer problems: ${JSON.stringify(report.problems)}`);
    }
  } else {
    check(code === 0, `Expected exit code 0, got ${code} (signal ${signal ?? "none"})`);
    if (report) {
      check(report.rendererReady === true, "Renderer did not report ready");
      check(report.problems?.length === 0, `Unexpected renderer problems: ${JSON.stringify(report.problems)}`);
      check(report.backend?.phase === "ready", `Expected backend.phase ready, got ${report.backend?.phase}`);
      check(report.backend?.version === "0.2.0", `Expected backend version 0.2.0, got ${report.backend?.version}`);
      check(
        report.backend?.schemaRevision === "0002_v2_account_ownership",
        `Expected schema 0002_v2_account_ownership, got ${report.backend?.schemaRevision}`
      );
      check(report.backend?.databaseStatus === "ok", "Expected healthy database");
      check(typeof report.backend?.port === "number", "Expected loopback port");
      check(typeof report.backend?.pid === "number", "Expected backend pid");

      for (const relative of [
        ["database", "telejoin.db"],
        ["logs", "backend.log"],
        ["logs", "electron.log"],
        ["sessions"],
        ["backups"],
        ["config"],
        ["electron"],
      ]) {
        check(
          fs.existsSync(path.join(dataDir, ...relative)),
          `Expected ${relative.join("/")} to exist in the data folder`
        );
      }

      const electronLogPath = path.join(dataDir, "logs", "electron.log");
      if (fs.existsSync(electronLogPath)) {
        const electronLog = fs.readFileSync(electronLogPath, "utf8");
        check(electronLog.includes("Backend ready on 127.0.0.1"), "electron.log should record backend readiness");
        check(electronLog.includes("Renderer reported ready through IPC"), "electron.log should record renderer readiness");
        check(electronLog.includes("Shutdown requested (smoke-test)"), "electron.log should record the shutdown request");
        check(electronLog.includes("Shutdown complete"), "electron.log should record shutdown completion");
        check(electronLog.includes("[backend]"), "electron.log should capture backend output");
      }

      const backendLogPath = path.join(dataDir, "logs", "backend.log");
      if (fs.existsSync(backendLogPath)) {
        const backendLog = fs.readFileSync(backendLogPath, "utf8");
        check(backendLog.includes("Database ready"), "backend.log should record database readiness");
        check(backendLog.includes("Backend stopped"), "backend.log should record a graceful stop");
      }

      if (typeof report.backend?.pid === "number") {
        const pid = report.backend.pid;
        for (let attempt = 0; attempt < 30 && isAlive(pid); attempt += 1) {
          await delay(100);
        }
        check(!isAlive(pid), `Backend process ${pid} is still alive after Electron exited`);
      }
    }
  }

  // Independent orphan check: no process on the machine may reference this
  // run's unique data directory in its command line.
  await delay(300);
  const orphans = findOrphanProcesses();
  check(orphans.length === 0, `Orphaned processes still reference the data folder: ${orphans.join(", ")}`);

  if (failures.length > 0) {
    console.error("[smoke] FAILED");
    for (const failure of failures) {
      console.error(`  - ${failure}`);
    }
    if (report) {
      console.error("--- smoke report ---");
      console.error(JSON.stringify(report, null, 2));
    }
    for (const [name, filePath] of [
      ["electron.log", path.join(dataDir, "logs", "electron.log")],
      ["backend.log", path.join(dataDir, "logs", "backend.log")],
    ]) {
      if (fs.existsSync(filePath)) {
        console.error(`--- ${name} (tail) ---`);
        console.error(tail(fs.readFileSync(filePath, "utf8"), 25));
      }
    }
    if (stdout.trim()) {
      console.error("--- electron stdout (tail) ---");
      console.error(tail(stdout));
    }
    if (stderr.trim()) {
      console.error("--- electron stderr (tail) ---");
      console.error(tail(stderr));
    }
    console.error(`[smoke] Temporary data kept for inspection: ${tempRoot}`);
    process.exit(1);
  }

  const summary = expectFailure
    ? `failure path OK (code ${report.backend.failure.code}, renderer ready, no orphans)`
    : `ready (version ${report.backend.version}, schema ${report.backend.schemaRevision}, port ${report.backend.port}), graceful stop, no orphans`;
  console.log(`[smoke] PASSED: ${summary}`);
  fs.rmSync(tempRoot, { recursive: true, force: true });
  process.exit(0);
}
