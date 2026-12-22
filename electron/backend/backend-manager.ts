/**
 * Supervises the local Python backend process.
 *
 * Responsibilities:
 *   - Resolve and spawn the backend hidden, with a private stdin pipe.
 *   - Send the per-launch token and data directory as one JSON handshake line.
 *   - Parse JSON events on stdout (`ready`, `startup_failed`).
 *   - Verify readiness with the authenticated health endpoint.
 *   - Keep a bounded stderr tail for diagnostics and redact the token.
 *   - Report state changes (starting -> ready / failed; stopping -> stopped).
 *   - Stop gracefully via POST /api/v1/system/shutdown, then close stdin, then
 *     force-terminate the process tree if it does not exit in time.
 */

import { spawn, spawnSync, type ChildProcessWithoutNullStreams } from "node:child_process";
import { randomBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

import { BackendClient } from "./backend-client";
import { BackendLocatorError, type BackendCommand } from "./backend-locator";
import {
  cloneBackendState,
  initialBackendState,
  type BackendFailure,
  type BackendState,
  type FailureCode,
} from "./types";

export type ManagerLogLevel = "INFO" | "WARN" | "ERROR";
export type ManagerLog = (level: ManagerLogLevel, message: string) => void;

export interface BackendManagerOptions {
  resolveCommand: () => BackendCommand;
  dataDir: string;
  logsDir: string;
  tokenFactory?: () => string;
  startupTimeoutMs?: number;
  shutdownTimeoutMs?: number;
  requestTimeoutMs?: number;
  log?: ManagerLog;
}

interface StartDeferred {
  promise: Promise<BackendState>;
  resolve: (state: BackendState) => void;
}

const MAX_STDERR_LINES = 40;
const STDERR_TAIL_LIMIT = 20;
const BLOCKED_ENV_VARS = new Set([
  "TELEJOIN_TOKEN",
  "TELEJOIN_DATA_DIR",
  "TELEJOIN_LOG_LEVEL",
  "TELEJOIN_BACKUP_KEEP",
  "TELEJOIN_PYTHON",
  "ELECTRON_RUN_AS_NODE",
]);

function defaultTokenFactory(): string {
  return randomBytes(48).toString("base64url");
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    timer.unref?.();
  });
}

function hintForFailure(code: FailureCode, exitCode: number | null): string {
  switch (code) {
    case "locator_failed":
      return "The local backend program could not be found. Follow the message above, then retry.";
    case "spawn_failed":
      return "The backend program could not be started. The installation may be incomplete; reinstalling keeps your data.";
    case "startup_timeout":
      return "The backend took too long to start. Check the logs for details, then retry.";
    case "startup_failed_event":
      if (exitCode === 2) {
        return "The backend rejected its startup configuration. Check the logs for details.";
      }
      return "The backend failed while preparing the database. A backup is kept before migrations; check the logs for details.";
    case "exited_early":
      return "The backend exited before it was ready. Check the logs for details, then retry.";
    case "health_failed":
      return "The backend started but did not pass its health check. Check the logs for details, then retry.";
    case "crashed":
      return "The backend stopped unexpectedly. Retry to restart it; your saved data is kept.";
    default:
      return "Open the logs folder for details, then retry.";
  }
}

export class BackendManager extends EventEmitter {
  private state: BackendState = initialBackendState();
  private child: ChildProcessWithoutNullStreams | null = null;
  private token: string | null = null;
  private client: BackendClient | null = null;
  private stderrTail: string[] = [];
  private startupTimer: NodeJS.Timeout | null = null;
  private startDeferred: StartDeferred | null = null;
  private stopPromise: Promise<void> | null = null;
  private stoppingIntentionally = false;

  constructor(private readonly options: BackendManagerOptions) {
    super();
  }

  getState(): BackendState {
    return cloneBackendState(this.state);
  }

  /** Authenticated loopback client, available only while the backend is ready. */
  getClient(): BackendClient | null {
    return this.state.phase === "ready" ? this.client : null;
  }

  private setState(patch: Partial<BackendState>): void {
    this.state = { ...this.state, ...patch };
    this.emit("state-changed", this.getState());
  }

  private log(level: ManagerLogLevel, message: string): void {
    const safe = this.redact(message);
    try {
      this.options.log?.(level, safe);
    } catch {
      // Logging must never break supervision.
    }
  }

  private redact(text: string): string {
    const token = this.token;
    return token ? text.split(token).join("[REDACTED]") : text;
  }

  private clearStartupTimer(): void {
    if (this.startupTimer) {
      clearTimeout(this.startupTimer);
      this.startupTimer = null;
    }
  }

  private resolveStart(): void {
    const deferred = this.startDeferred;
    if (!deferred) {
      return;
    }
    this.startDeferred = null;
    deferred.resolve(this.getState());
  }

  private buildEnvironment(): NodeJS.ProcessEnv {
    const env: NodeJS.ProcessEnv = {};
    for (const [key, value] of Object.entries(process.env)) {
      if (value === undefined || BLOCKED_ENV_VARS.has(key.toUpperCase())) {
        continue;
      }
      env[key] = value;
    }
    env.PYTHONUNBUFFERED = "1";
    env.PYTHONIOENCODING = "utf-8";
    env.PYTHONUTF8 = "1";
    return env;
  }

  async start(): Promise<BackendState> {
    if (this.state.phase === "starting" && this.startDeferred) {
      return this.startDeferred.promise;
    }
    if (this.state.phase === "ready" && this.child) {
      return this.getState();
    }
    if (this.stopPromise) {
      await this.stopPromise;
    }

    this.stoppingIntentionally = false;
    this.stderrTail = [];
    this.client = null;
    const token = (this.options.tokenFactory ?? defaultTokenFactory)();
    this.token = token;
    this.setState({
      phase: "starting",
      version: null,
      pid: null,
      port: null,
      schemaRevision: null,
      databaseStatus: null,
      startedAt: null,
      failure: null,
    });

    let resolveStart!: (state: BackendState) => void;
    const promise = new Promise<BackendState>((resolve) => {
      resolveStart = resolve;
    });
    this.startDeferred = { promise, resolve: resolveStart };

    try {
      fs.mkdirSync(this.options.dataDir, { recursive: true });
      fs.mkdirSync(this.options.logsDir, { recursive: true });

      const command = this.options.resolveCommand();
      this.log(
        "INFO",
        `Starting backend process (${path.basename(command.command)})`
      );

      const child = spawn(command.command, command.args, {
        cwd: command.cwd,
        env: this.buildEnvironment(),
        stdio: ["pipe", "pipe", "pipe"],
        windowsHide: true,
      });
      this.child = child;
      this.setState({ pid: child.pid ?? null });
      this.attachChild(child, token);

      child.stdin.on("error", () => {
        // A broken stdin pipe is handled through the process error/exit events.
      });
      child.stdin.write(
        `${JSON.stringify({ token, data_dir: this.options.dataDir })}\n`
      );

      const timeoutMs = this.options.startupTimeoutMs ?? 30_000;
      this.startupTimer = setTimeout(() => {
        if (this.state.phase === "starting") {
          this.fail(
            "startup_timeout",
            `The backend did not become ready within ${Math.round(timeoutMs / 1000)} seconds.`,
            null
          );
          this.terminateChild(child);
        }
      }, timeoutMs);
      this.startupTimer.unref?.();
    } catch (error) {
      const code: FailureCode =
        error instanceof BackendLocatorError ? "locator_failed" : "spawn_failed";
      this.fail(code, errorMessage(error), null);
    }

    return promise;
  }

  async stop(): Promise<void> {
    if (this.stopPromise) {
      return this.stopPromise;
    }

    const child = this.child;
    if (!child) {
      this.clearStartupTimer();
      this.client = null;
      if (this.state.phase !== "stopped") {
        this.stoppingIntentionally = true;
        this.setState({ phase: "stopped", pid: null, port: null });
        this.resolveStart();
      }
      return;
    }

    this.stoppingIntentionally = true;
    this.client = null;
    this.clearStartupTimer();
    const previousPhase = this.state.phase;
    const port = this.state.port;
    const token = this.token;
    this.setState({ phase: "stopping" });

    this.stopPromise = (async () => {
      const waitExit = this.waitForExit(child, this.options.shutdownTimeoutMs ?? 10_000);

      if (previousPhase === "ready" && port !== null && token) {
        try {
          await new BackendClient({
            port,
            token,
            requestTimeoutMs: Math.min(3000, this.options.requestTimeoutMs ?? 3000),
          }).requestShutdown();
        } catch (error) {
          this.log("WARN", `Graceful shutdown request failed: ${errorMessage(error)}`);
        }
      }

      // Closing stdin also triggers the backend's parent-pipe watcher.
      try {
        child.stdin.end();
      } catch {
        // Stream may already be closed.
      }

      const exited = await waitExit;
      if (!exited) {
        this.log("WARN", "Backend did not stop in time; terminating its process tree");
        this.terminateChild(child);
        const killed = await this.waitForExit(child, 5000);
        if (!killed) {
          this.log("ERROR", "Backend process could not be confirmed as stopped");
        }
      }
    })().finally(() => {
      this.stopPromise = null;
    });

    return this.stopPromise;
  }

  private attachChild(child: ChildProcessWithoutNullStreams, token: string): void {
    child.once("error", (error) => {
      if (this.child !== child) {
        return;
      }
      this.child = null;
      this.clearStartupTimer();
      this.fail("spawn_failed", `Could not start the backend process: ${error.message}`, null);
    });

    child.once("exit", (code, signal) => {
      this.handleExit(child, code, signal);
    });

    readline.createInterface({ input: child.stdout }).on("line", (line) => {
      if (this.child === child) {
        this.handleStdoutLine(child, token, line);
      }
    });

    readline.createInterface({ input: child.stderr }).on("line", (line) => {
      if (this.child === child) {
        this.handleStderrLine(line);
      }
    });
  }

  private handleStderrLine(rawLine: string): void {
    const line = this.redact(rawLine).trimEnd();
    if (!line.trim()) {
      return;
    }
    this.stderrTail.push(line);
    if (this.stderrTail.length > MAX_STDERR_LINES) {
      this.stderrTail.shift();
    }
    this.log("INFO", `[backend] ${line}`);
  }

  private handleStdoutLine(
    child: ChildProcessWithoutNullStreams,
    token: string,
    rawLine: string
  ): void {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      return;
    }

    let event: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(trimmed);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        throw new Error("event is not an object");
      }
      event = parsed as Record<string, unknown>;
    } catch {
      this.log("WARN", "Ignoring non-JSON output from backend stdout");
      return;
    }

    if (event.event === "ready") {
      if (this.state.phase !== "starting") {
        return;
      }
      const port = event.port;
      const version = typeof event.version === "string" ? event.version : null;
      if (typeof port !== "number" || !Number.isInteger(port) || port <= 0 || port > 65535) {
        this.fail("startup_failed_event", "The backend reported an invalid readiness event.", null);
        this.terminateChild(child);
        return;
      }
      this.setState({ port, version });
      void this.completeStartup(child, token, port, version);
      return;
    }

    if (event.event === "startup_failed") {
      const code = typeof event.code === "number" ? event.code : null;
      const detail = typeof event.message === "string" && event.message ? `: ${event.message}` : "";
      this.fail(
        "startup_failed_event",
        `The backend failed to start (code ${code ?? "unknown"})${detail}.`,
        code
      );
      this.terminateChild(child);
    }
  }

  private async completeStartup(
    child: ChildProcessWithoutNullStreams,
    token: string,
    port: number,
    version: string | null
  ): Promise<void> {
    const client = new BackendClient({
      port,
      token,
      requestTimeoutMs: Math.min(3000, this.options.requestTimeoutMs ?? 3000),
    });
    let lastError: unknown = null;

    for (let attempt = 0; attempt < 4; attempt += 1) {
      if (this.child !== child || this.state.phase !== "starting") {
        return;
      }
      try {
        const health = await client.health();
        if (this.child !== child || this.state.phase !== "starting") {
          return;
        }
        if (health.status === "ok" && health.database.status === "ok") {
          this.clearStartupTimer();
          this.client = client;
          this.setState({
            phase: "ready",
            version: health.version || version,
            port,
            schemaRevision: health.database.schema_revision,
            databaseStatus: health.database.status,
            startedAt: new Date().toISOString(),
            failure: null,
          });
          this.log(
            "INFO",
            `Backend ready on 127.0.0.1:${port} (version ${health.version}, schema ${
              health.database.schema_revision ?? "unknown"
            })`
          );
          this.resolveStart();
          return;
        }
        lastError = new Error(`unhealthy status '${health.status}'`);
      } catch (error) {
        lastError = error;
      }
      await delay(250 * (attempt + 1));
    }

    if (this.child === child && this.state.phase === "starting") {
      this.fail(
        "health_failed",
        `Backend health check failed: ${errorMessage(lastError ?? "unhealthy")}`,
        null
      );
      this.terminateChild(child);
    }
  }

  private handleExit(
    child: ChildProcessWithoutNullStreams,
    code: number | null,
    signal: NodeJS.Signals | null
  ): void {
    if (this.child !== child) {
      return;
    }
    const wasIntentional = this.stoppingIntentionally;
    const phase = this.state.phase;
    this.child = null;
    this.client = null;
    this.clearStartupTimer();

    if (wasIntentional || phase === "stopping") {
      this.token = null;
      this.setState({ phase: "stopped", pid: null, port: null });
      this.resolveStart();
      return;
    }

    const reason = signal ? `signal ${signal}` : `exit code ${code ?? "unknown"}`;
    if (phase === "starting") {
      this.token = null;
      this.fail("exited_early", `The backend exited before it was ready (${reason}).`, code);
    } else if (phase === "ready") {
      this.token = null;
      this.fail("crashed", `The backend stopped unexpectedly (${reason}).`, code);
    } else {
      this.resolveStart();
    }
  }

  private fail(code: FailureCode, message: string, exitCode: number | null): void {
    this.clearStartupTimer();
    this.client = null;
    const failure: BackendFailure = {
      code,
      message: this.redact(message),
      hint: hintForFailure(code, exitCode),
      exitCode,
      stderrTail: this.stderrTail.slice(-STDERR_TAIL_LIMIT),
    };
    this.log("ERROR", `Backend failure [${code}]: ${failure.message}`);
    this.setState({ phase: "failed", pid: null, port: null, failure });
    this.resolveStart();
  }

  private waitForExit(
    child: ChildProcessWithoutNullStreams,
    timeoutMs: number
  ): Promise<boolean> {
    if (child.exitCode !== null || child.signalCode !== null) {
      return Promise.resolve(true);
    }
    return new Promise<boolean>((resolve) => {
      let settled = false;
      const finish = (exited: boolean): void => {
        if (settled) {
          return;
        }
        settled = true;
        clearTimeout(timer);
        child.removeListener("exit", onExit);
        resolve(exited);
      };
      const onExit = (): void => finish(true);
      const timer = setTimeout(() => finish(false), timeoutMs);
      timer.unref?.();
      child.once("exit", onExit);
    });
  }

  private terminateChild(child: ChildProcessWithoutNullStreams): void {
    if (child.exitCode !== null || child.signalCode !== null) {
      return;
    }
    const pid = child.pid;
    try {
      child.stdin.end();
    } catch {
      // Ignore streams that are already closed.
    }

    if (pid && process.platform === "win32") {
      try {
        const result = spawnSync("taskkill", ["/pid", String(pid), "/T", "/F"], {
          windowsHide: true,
          stdio: "ignore",
          timeout: 5000,
        });
        if (result.status === 0) {
          return;
        }
      } catch {
        // Fall through to child.kill below.
      }
    } else if (pid) {
      try {
        process.kill(pid, "SIGKILL");
        return;
      } catch {
        // Fall through to child.kill below.
      }
    }

    try {
      child.kill("SIGKILL");
    } catch {
      // Process already gone.
    }
  }
}
