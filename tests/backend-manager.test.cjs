"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { after, before, describe, it } = require("node:test");

const { BackendClient } = require("../dist-electron/backend/backend-client.js");
const { BackendLocatorError, resolveBackendCommand } = require("../dist-electron/backend/backend-locator.js");
const { BackendManager } = require("../dist-electron/backend/backend-manager.js");

const REPO_ROOT = path.resolve(__dirname, "..");
const TOKEN = "manager-test-token-0123456789abcdef0123456789abcdef";

const FAKE_BACKEND_SOURCE = String.raw`
const fs = require("node:fs");
const http = require("node:http");

let buffer = "";
let started = false;

process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buffer += chunk;
  const index = buffer.indexOf("\n");
  if (!started && index !== -1) {
    started = true;
    start(JSON.parse(buffer.slice(0, index)));
  }
});
process.stdin.on("end", () => process.exit(0));
process.stdin.on("error", () => process.exit(0));

function start(handshake) {
  if (process.argv[2]) {
    fs.writeFileSync(
      process.argv[2],
      JSON.stringify({
        tokenLength: handshake.token.length,
        dataDir: handshake.data_dir,
        envToken: process.env.TELEJOIN_TOKEN ?? null,
        envDataDir: process.env.TELEJOIN_DATA_DIR ?? null,
      })
    );
  }
  const server = http.createServer((req, res) => {
    if (req.method === "GET" && req.url === "/api/v1/health") {
      if (req.headers["x-telejoin-token"] !== handshake.token) {
        res.writeHead(401);
        res.end();
        return;
      }
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          status: "ok",
          service: "telejoin-backend",
          version: "9.9.9",
          uptime_seconds: 0.1,
          database: { status: "ok", schema_revision: "fake_0001" },
        })
      );
      return;
    }
    if (req.method === "POST" && req.url === "/api/v1/system/shutdown") {
      if (req.headers["x-telejoin-token"] !== handshake.token) {
        res.writeHead(401);
        res.end();
        return;
      }
      res.writeHead(202, { "content-type": "application/json" });
      res.end(JSON.stringify({ status: "shutting_down" }));
      setTimeout(() => process.exit(0), 30);
      return;
    }
    res.writeHead(404);
    res.end();
  });
  server.listen(0, "127.0.0.1", () => {
    const port = server.address().port;
    process.stdout.write(
      JSON.stringify({ event: "ready", port, pid: process.pid, version: "9.9.9" }) + "\n"
    );
  });
}
`;

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isAlive(pid) {
  if (!pid) {
    return false;
  }
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === "EPERM";
  }
}

async function waitFor(predicate, timeoutMs, label) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await predicate()) {
      return;
    }
    await delay(50);
  }
  throw new Error(`Timed out waiting for ${label}`);
}

function waitForState(manager, predicate, timeoutMs = 10_000) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      manager.removeListener("state-changed", onState);
      reject(new Error("Timed out waiting for state change"));
    }, timeoutMs);
    const onState = (state) => {
      if (predicate(state)) {
        clearTimeout(timer);
        manager.removeListener("state-changed", onState);
        resolve(state);
      }
    };
    manager.on("state-changed", onState);
  });
}

let tempRoot;
let fakeBackendScript;

before(() => {
  tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-manager-"));
  fakeBackendScript = path.join(tempRoot, "fake-backend.cjs");
  fs.writeFileSync(fakeBackendScript, FAKE_BACKEND_SOURCE, "utf8");
});

after(() => {
  fs.rmSync(tempRoot, { recursive: true, force: true });
});

function makeTempDir(prefix) {
  return fs.mkdtempSync(path.join(tempRoot, `${prefix}-`));
}

function fakeCommand(extraArgs = []) {
  const dir = makeTempDir("fake");
  return {
    dir,
    command: () => ({ command: process.execPath, args: [fakeBackendScript, ...extraArgs], cwd: dir }),
  };
}

describe("BackendManager with the real Python backend", () => {
  it("performs the handshake, health check, graceful stop, and restart", { timeout: 150_000 }, async () => {
    const dataDir = path.join(makeTempDir("real"), "TeleJoinManager");
    const logsDir = path.join(dataDir, "logs");
    const logs = [];
    const manager = new BackendManager({
      resolveCommand: () =>
        resolveBackendCommand({
          isPackaged: false,
          appPath: REPO_ROOT,
          resourcesPath: path.join(REPO_ROOT, "resources"),
        }),
      dataDir,
      logsDir,
      tokenFactory: () => TOKEN,
      startupTimeoutMs: 60_000,
      shutdownTimeoutMs: 15_000,
      log: (level, message) => logs.push(`${level} ${message}`),
    });

    try {
      const state = await manager.start();

      assert.equal(state.phase, "ready", `failure: ${JSON.stringify(state.failure)}`);
      assert.equal(state.version, "0.2.0");
      assert.equal(state.schemaRevision, "0002_v2_account_ownership");
      assert.equal(state.databaseStatus, "ok");
      assert.equal(typeof state.pid, "number");
      assert.ok(state.pid > 0);
      assert.equal(typeof state.port, "number");
      assert.ok(state.port > 1024 && state.port <= 65535);
      assert.equal(state.failure, null);
      assert.ok(state.startedAt && !Number.isNaN(Date.parse(state.startedAt)));

      for (const relative of [
        ["database", "telejoin.db"],
        ["logs", "backend.log"],
        ["sessions"],
        ["backups"],
        ["config"],
      ]) {
        assert.ok(
          fs.existsSync(path.join(dataDir, ...relative)),
          `expected ${relative.join("/")} to exist`
        );
      }

      const health = await new BackendClient({ port: state.port, token: TOKEN }).health();
      assert.equal(health.status, "ok");
      assert.equal(health.database.schema_revision, "0002_v2_account_ownership");

      const backendLog = fs.readFileSync(path.join(logsDir, "backend.log"), "utf8");
      assert.match(backendLog, /Database ready/);
      assert.ok(!backendLog.includes(TOKEN), "token must never reach backend.log");
      assert.ok(!logs.join("\n").includes(TOKEN), "token must never reach manager logs");
      assert.ok(logs.some((line) => line.includes("[backend]")));

      const firstPid = state.pid;
      await manager.stop();

      assert.equal(manager.getState().phase, "stopped");
      assert.equal(manager.getState().pid, null);
      assert.equal(manager.getState().port, null);
      assert.equal(isAlive(firstPid), false, "backend process must not outlive stop()");

      assert.ok(
        fs.readFileSync(path.join(logsDir, "backend.log"), "utf8").includes("Backend stopped"),
        "backend should log a graceful stop"
      );

      const restarted = await manager.start();
      assert.equal(restarted.phase, "ready");
      assert.ok(restarted.pid > 0);
      assert.notEqual(restarted.pid, firstPid, "restart should spawn a new backend process");

      const secondPid = restarted.pid;
      await manager.stop();
      assert.equal(manager.getState().phase, "stopped");
      assert.equal(isAlive(secondPid), false);
    } finally {
      await manager.stop();
    }
  });
});

describe("BackendManager failure handling", () => {
  it("reports locator errors without spawning anything", async () => {
    const dataDir = makeTempDir("locator");
    const states = [];
    const manager = new BackendManager({
      resolveCommand: () => {
        throw new BackendLocatorError("backend executable is missing");
      },
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
    });
    manager.on("state-changed", (state) => states.push(state.phase));

    const state = await manager.start();
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "locator_failed");
    assert.match(state.failure.message, /backend executable is missing/);
    assert.ok(state.failure.hint.length > 0);
    assert.equal(state.failure.exitCode, null);
    assert.ok(states.includes("starting"));
    assert.equal(states[states.length - 1], "failed");
    await manager.stop();
  });

  it("reports spawn errors as spawn_failed", { timeout: 15_000 }, async () => {
    const dataDir = makeTempDir("spawn");
    const missing = path.join(dataDir, "definitely-not-a-real-executable.exe");
    const manager = new BackendManager({
      resolveCommand: () => ({ command: missing, args: [], cwd: dataDir }),
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
    });

    const state = await manager.start();
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "spawn_failed");
    assert.match(state.failure.message, /could not start/i);
    assert.equal(state.failure.exitCode, null);
    await manager.stop();
  });

  it("reports early exits with the child's exit code", { timeout: 15_000 }, async () => {
    const dataDir = makeTempDir("early");
    const manager = new BackendManager({
      resolveCommand: () => ({
        command: process.execPath,
        args: ["-e", "process.stderr.write('boom before ready\\n'); process.exit(5);"],
        cwd: dataDir,
      }),
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
    });

    const state = await manager.start();
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "exited_early");
    assert.equal(state.failure.exitCode, 5);
    assert.ok(state.failure.stderrTail.some((line) => line.includes("boom before ready")));
    await manager.stop();
  });

  it("surfaces a startup_failed event from stdout", { timeout: 15_000 }, async () => {
    const dataDir = makeTempDir("event");
    const script = [
      'process.stdout.write(JSON.stringify({ event: "startup_failed", code: 2, message: "bad handshake" }) + "\\n");',
      "setTimeout(() => process.exit(2), 5000);",
    ].join(" ");
    const manager = new BackendManager({
      resolveCommand: () => ({ command: process.execPath, args: ["-e", script], cwd: dataDir }),
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
    });

    const state = await manager.start();
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "startup_failed_event");
    assert.equal(state.failure.exitCode, 2);
    assert.match(state.failure.message, /bad handshake/);
    await manager.stop();
  });

  it("times out a silent backend, kills it, and redacts the token from stderr", { timeout: 20_000 }, async () => {
    const dataDir = makeTempDir("timeout");
    const logs = [];
    const manager = new BackendManager({
      resolveCommand: () => ({
        command: process.execPath,
        args: [
          "-e",
          "process.stderr.write('leaking token ' + process.argv[1] + '\\n'); setInterval(() => {}, 1000);",
          TOKEN,
        ],
        cwd: dataDir,
      }),
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
      startupTimeoutMs: 600,
      shutdownTimeoutMs: 3000,
      log: (level, message) => logs.push(`${level} ${message}`),
    });

    const state = await manager.start();
    const pid = state.pid;
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "startup_timeout");
    assert.match(state.failure.message, /within/);
    assert.ok(
      state.failure.stderrTail.some((line) => line.includes("leaking token [REDACTED]")),
      `expected redacted stderr tail, got ${JSON.stringify(state.failure.stderrTail)}`
    );
    assert.ok(!JSON.stringify(state.failure).includes(TOKEN), "failure details must not contain the token");
    assert.ok(!logs.join("\n").includes(TOKEN), "manager logs must not contain the token");

    await waitFor(() => !isAlive(pid), 5000, "timed-out child to be terminated");
    await manager.stop();
    assert.equal(manager.getState().phase, "stopped");
  });
});

describe("BackendManager with a protocol-faithful fake backend", () => {
  it("sends the handshake over stdin, strips token env vars, and stops via the shutdown endpoint", { timeout: 20_000 }, async () => {
    const dataDir = makeTempDir("fake-ok");
    const handshakeFile = path.join(dataDir, "handshake.json");
    const { command } = fakeCommand([handshakeFile]);
    const logs = [];
    const manager = new BackendManager({
      resolveCommand: command,
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
      shutdownTimeoutMs: 5000,
      log: (level, message) => logs.push(`${level} ${message}`),
    });

    const previousToken = process.env.TELEJOIN_TOKEN;
    const previousDataDir = process.env.TELEJOIN_DATA_DIR;
    process.env.TELEJOIN_TOKEN = "should-never-reach-the-backend";
    process.env.TELEJOIN_DATA_DIR = "should-never-reach-the-backend";
    let state;
    try {
      state = await manager.start();
    } finally {
      if (previousToken === undefined) {
        delete process.env.TELEJOIN_TOKEN;
      } else {
        process.env.TELEJOIN_TOKEN = previousToken;
      }
      if (previousDataDir === undefined) {
        delete process.env.TELEJOIN_DATA_DIR;
      } else {
        process.env.TELEJOIN_DATA_DIR = previousDataDir;
      }
    }

    try {
      assert.equal(state.phase, "ready");
      assert.equal(state.version, "9.9.9");
      assert.equal(state.schemaRevision, "fake_0001");
      assert.equal(state.databaseStatus, "ok");

      const handshake = JSON.parse(fs.readFileSync(handshakeFile, "utf8"));
      assert.equal(handshake.tokenLength, TOKEN.length);
      assert.equal(handshake.dataDir, dataDir);
      assert.equal(handshake.envToken, null, "TELEJOIN_TOKEN must not be inherited by the backend");
      assert.equal(handshake.envDataDir, null, "TELEJOIN_DATA_DIR must not be inherited by the backend");

      const pid = state.pid;
      await manager.stop();
      assert.equal(manager.getState().phase, "stopped");
      assert.equal(isAlive(pid), false, "fake backend should have exited");
      assert.ok(!logs.join("\n").includes(TOKEN), "token must not be logged");
    } finally {
      await manager.stop();
    }
  });

  it("detects a crash after ready and supports retrying", { timeout: 20_000 }, async () => {
    const dataDir = makeTempDir("fake-crash");
    const { command } = fakeCommand([]);
    const logs = [];
    const manager = new BackendManager({
      resolveCommand: command,
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
      shutdownTimeoutMs: 5000,
      log: (level, message) => logs.push(`${level} ${message}`),
    });

    try {
      const first = await manager.start();
      assert.equal(first.phase, "ready");

      const crashed = waitForState(manager, (s) => s.phase === "failed");
      const result = spawnSync(
        "taskkill",
        ["/pid", String(first.pid), "/T", "/F"],
        { stdio: "ignore", windowsHide: true }
      );
      assert.equal(result.status, 0, "taskkill should terminate the fake backend");

      const failedState = await crashed;
      assert.equal(failedState.failure.code, "crashed");
      assert.match(failedState.failure.message, /stopped unexpectedly/);
      assert.ok(failedState.failure.exitCode !== undefined);
      assert.ok(failedState.failure.stderrTail.length <= 20);

      const retried = await manager.start();
      assert.equal(retried.phase, "ready");
      assert.notEqual(retried.pid, first.pid);
      assert.equal(retried.failure, null);

      const secondPid = retried.pid;
      await manager.stop();
      assert.equal(manager.getState().phase, "stopped");
      assert.equal(isAlive(secondPid), false);
    } finally {
      await manager.stop();
    }
  });

  it("reports an unhealthy health endpoint as health_failed", { timeout: 20_000 }, async () => {
    const dataDir = makeTempDir("fake-unhealthy");
    // A backend that prints a ready event but returns 401 on health checks.
    const script = [
      'process.stdout.write(JSON.stringify({ event: "ready", port: 9, pid: process.pid, version: "0.0.1" }) + "\\n");',
      "setInterval(() => {}, 1000);",
    ].join(" ");
    const manager = new BackendManager({
      resolveCommand: () => ({ command: process.execPath, args: ["-e", script], cwd: dataDir }),
      dataDir,
      logsDir: path.join(dataDir, "logs"),
      tokenFactory: () => TOKEN,
      requestTimeoutMs: 300,
      startupTimeoutMs: 10_000,
      shutdownTimeoutMs: 3000,
    });

    const state = await manager.start();
    assert.equal(state.phase, "failed");
    assert.equal(state.failure.code, "health_failed");
    await manager.stop();
    assert.equal(manager.getState().phase, "stopped");
  });
});
