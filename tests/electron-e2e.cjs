"use strict";

/**
 * Automated end-to-end test of the built Electron application.
 *
 * Launches the real Electron binary with the real Python backend and a
 * temporary data directory. Electron main runs the scenario in electron/e2e.ts
 * inside the sandboxed renderer, driving window.telejoin (preload -> validated
 * IPC -> main -> authenticated loopback backend) and the React UI.
 *
 * Checks:
 *   - renderer security posture (no Node globals, CSP, blocked network)
 *   - confirmation gates for queue start, exports, and delete-all
 *   - settings round-trip, link preview/add/duplicate, history search/filter,
 *     dashboard analytics, and item removal
 *   - private invite code is masked in every API response, log, and data file
 *   - native UI navigation + saved theme application
 *   - graceful shutdown with no orphaned backend processes
 */

const { spawn, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const repoRoot = path.resolve(__dirname, "..");
const INVITE_CODE = "AbCdEf123456";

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

const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-e2e-"));
const dataDir = path.join(tempRoot, "TeleJoinManager");
const reportPath = path.join(tempRoot, "e2e-report.json");

const env = { ...process.env };
for (const key of [
  "VITE_DEV_SERVER_URL",
  "TELEJOIN_TOKEN",
  "TELEJOIN_DATA_DIR",
  "TELEJOIN_PYTHON",
  "TELEJOIN_SMOKE_REPORT",
  "TELEJOIN_E2E_REPORT",
  "TELEJOIN_DATA_DIR_OVERRIDE",
  "ELECTRON_RUN_AS_NODE",
]) {
  delete env[key];
}
env.TELEJOIN_DATA_DIR_OVERRIDE = dataDir;
env.TELEJOIN_E2E_REPORT = reportPath;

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

function tail(text, lines = 25) {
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

function walkFiles(directory) {
  const files = [];
  if (!fs.existsSync(directory)) {
    return files;
  }
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      files.push(...walkFiles(fullPath));
    } else if (entry.isFile()) {
      files.push(fullPath);
    }
  }
  return files;
}

console.log("[e2e] launching Electron (full renderer -> preload -> IPC -> backend scenario)...");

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

const hardTimeoutMs = 150_000;
const hardTimeout = setTimeout(() => {
  console.error(`[e2e] Electron did not exit within ${hardTimeoutMs / 1000}s; killing it`);
  spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
    stdio: "ignore",
    windowsHide: true,
  });
}, hardTimeoutMs);
hardTimeout.unref?.();

child.on("error", (error) => {
  clearTimeout(hardTimeout);
  console.error(`[e2e] Failed to launch Electron: ${error.message}`);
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
      failures.push(`E2E report is not valid JSON: ${error.message}`);
    }
  } else {
    failures.push("E2E report was not written");
  }

  check(code === 0, `Expected exit code 0, got ${code} (signal ${signal ?? "none"})`);
  if (report) {
    check(report.rendererReady === true, "Renderer did not report ready");
    check(report.ok === true, "E2E report did not mark the scenario as passed");
    check(report.backend?.phase === "ready", `Expected backend.phase ready, got ${report.backend?.phase}`);
    check(Array.isArray(report.checks) && report.checks.length >= 20, "Expected at least 20 scenario checks");
    for (const item of report.checks || []) {
      check(
        item && item.ok === true,
        `Scenario check failed: ${item?.name ?? "unknown"}${item?.detail ? ` (${item.detail})` : ""}`
      );
    }

    if (typeof report.backend?.pid === "number") {
      const pid = report.backend.pid;
      for (let attempt = 0; attempt < 30 && isAlive(pid); attempt += 1) {
        await delay(100);
      }
      check(!isAlive(pid), `Backend process ${pid} is still alive after Electron exited`);
    }
  }

  const electronLogPath = path.join(dataDir, "logs", "electron.log");
  const backendLogPath = path.join(dataDir, "logs", "backend.log");
  const electronLog = fs.existsSync(electronLogPath)
    ? fs.readFileSync(electronLogPath, "utf8")
    : "";
  const backendLog = fs.existsSync(backendLogPath)
    ? fs.readFileSync(backendLogPath, "utf8")
    : "";
  if (report) {
    check(electronLog.includes("E2E scenario finished (ok=true"), "electron.log should record the E2E scenario result");
    check(electronLog.includes("Shutdown complete"), "electron.log should record shutdown completion");
    check(backendLog.includes("Backend stopped"), "backend.log should record a graceful stop");
  }

  // The per-launch API token is not known to this test, but no log may ever
  // mention the token header, an Authorization header, or token query params.
  const tokenPattern = /x-telejoin-token|authorization:\s*bearer|telejoin[_-]?token\s*=|\?token=/i;
  check(
    !tokenPattern.test(electronLog),
    "electron.log must not contain token or Authorization header material"
  );
  check(
    !tokenPattern.test(backendLog),
    "backend.log must not contain token or Authorization header material"
  );

  // The private invite code must never appear in any log or file in the data
  // folder (database, WAL, backups, sessions, Electron profile, logs).
  const needle = Buffer.from(INVITE_CODE, "utf8");
  for (const filePath of walkFiles(dataDir)) {
    let content;
    try {
      content = fs.readFileSync(filePath);
    } catch {
      continue;
    }
    if (content.includes(needle)) {
      failures.push(`Private invite code leaked into ${path.relative(dataDir, filePath)}`);
    }
  }

  await delay(300);
  const orphans = findOrphanProcesses();
  check(orphans.length === 0, `Orphaned processes still reference the data folder: ${orphans.join(", ")}`);

  if (failures.length > 0) {
    console.error("[e2e] FAILED");
    for (const failure of failures) {
      console.error(`  - ${failure}`);
    }
    if (report) {
      console.error("--- E2E report ---");
      console.error(JSON.stringify(report, null, 2));
    }
    for (const [name, content] of [
      ["electron.log", electronLog],
      ["backend.log", backendLog],
    ]) {
      if (content) {
        console.error(`--- ${name} (tail) ---`);
        console.error(tail(content));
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
    console.error(`[e2e] Temporary data kept for inspection: ${tempRoot}`);
    process.exit(1);
  }

  console.log(
    `[e2e] PASSED: ${report.checks.length} checks, backend ready, settings/queue/history/dashboard verified, no secret leakage, graceful stop, no orphans`
  );
  fs.rmSync(tempRoot, { recursive: true, force: true });
  process.exit(0);
}
