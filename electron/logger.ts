/**
 * Minimal JSON-lines logger for the Electron main process.
 *
 * Writes to `<data_dir>\logs\electron.log` using synchronous appends so log
 * lines are never lost when the application exits. The backend's own log
 * lives next to it as `backend.log`.
 */

import fs from "node:fs";
import path from "node:path";

export type AppLogLevel = "INFO" | "WARN" | "ERROR";

export interface AppLogger {
  readonly filePath: string;
  info(message: string): void;
  warn(message: string): void;
  error(message: string): void;
}

const MAX_LOG_BYTES = 1_000_000;

function rotateIfNeeded(filePath: string): void {
  try {
    const stats = fs.statSync(filePath);
    if (stats.size >= MAX_LOG_BYTES) {
      fs.renameSync(filePath, `${filePath}.1`);
    }
  } catch {
    // File does not exist yet or cannot be rotated; appending still works.
  }
}

export function createAppLogger(logsDir: string): AppLogger {
  fs.mkdirSync(logsDir, { recursive: true });
  const filePath = path.join(logsDir, "electron.log");
  rotateIfNeeded(filePath);

  const write = (level: AppLogLevel, message: string): void => {
    const line = JSON.stringify({
      timestamp: new Date().toISOString(),
      level,
      logger: "electron",
      message,
    });
    try {
      fs.appendFileSync(filePath, `${line}\n`, "utf8");
    } catch {
      // Logging must never crash the application.
    }
  };

  return {
    filePath,
    info: (message) => write("INFO", message),
    warn: (message) => write("WARN", message),
    error: (message) => write("ERROR", message),
  };
}
