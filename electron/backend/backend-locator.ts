/**
 * Resolves how to launch the local Python backend.
 *
 * In development the backend runs from backend\run_backend.py using the
 * project's virtual environment. In a packaged build it runs the PyInstaller
 * executable bundled under resources\backend (built in Milestone 9).
 */

import fs from "node:fs";
import path from "node:path";

export interface BackendCommand {
  command: string;
  args: string[];
  cwd: string;
}

export interface BackendLocatorOptions {
  isPackaged: boolean;
  appPath: string;
  resourcesPath: string;
  platform?: NodeJS.Platform;
  env?: NodeJS.ProcessEnv;
}

export class BackendLocatorError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "BackendLocatorError";
  }
}

export function resolveBackendCommand(options: BackendLocatorOptions): BackendCommand {
  const platform = options.platform ?? process.platform;
  const env = options.env ?? process.env;

  if (options.isPackaged) {
    const executableName = platform === "win32" ? "telejoin-backend.exe" : "telejoin-backend";
    const backendDir = path.join(options.resourcesPath, "backend");
    const executable = path.join(backendDir, executableName);
    if (!fs.existsSync(executable)) {
      throw new BackendLocatorError(
        `The packaged backend was not found at ${executable}. Reinstall TeleJoin Manager.`
      );
    }
    return { command: executable, args: [], cwd: backendDir };
  }

  const backendDir = path.join(options.appPath, "backend");
  const script = path.join(backendDir, "run_backend.py");
  if (!fs.existsSync(script)) {
    throw new BackendLocatorError(`Backend entry point not found at ${script}.`);
  }

  const overridePython = env.TELEJOIN_PYTHON?.trim();
  const candidates: string[] = [];
  if (overridePython) {
    candidates.push(overridePython);
  }
  candidates.push(
    platform === "win32"
      ? path.join(backendDir, ".venv", "Scripts", "python.exe")
      : path.join(backendDir, ".venv", "bin", "python")
  );

  const python = candidates.find((candidate) => fs.existsSync(candidate));
  if (!python) {
    throw new BackendLocatorError(
      "Backend Python environment not found. In PowerShell run: " +
        "py -3.14 -m venv backend\\.venv; " +
        "backend\\.venv\\Scripts\\python.exe -m pip install -r backend\\requirements-dev.txt"
    );
  }

  return { command: python, args: [script], cwd: backendDir };
}
