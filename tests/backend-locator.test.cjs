"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { afterEach, beforeEach, describe, it } = require("node:test");

const {
  BackendLocatorError,
  resolveBackendCommand,
} = require("../dist-electron/backend/backend-locator.js");

let tempRoot;

beforeEach(() => {
  tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-locator-"));
});

afterEach(() => {
  fs.rmSync(tempRoot, { recursive: true, force: true });
});

function touch(filePath) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, "", "utf8");
  return filePath;
}

describe("resolveBackendCommand (packaged)", () => {
  it("returns the bundled executable for a packaged Windows build", () => {
    const resourcesPath = path.join(tempRoot, "resources");
    const executable = touch(path.join(resourcesPath, "backend", "telejoin-backend.exe"));

    const command = resolveBackendCommand({
      isPackaged: true,
      appPath: path.join(tempRoot, "app.asar"),
      resourcesPath,
      platform: "win32",
      env: {},
    });

    assert.equal(command.command, executable);
    assert.deepEqual(command.args, []);
    assert.equal(command.cwd, path.dirname(executable));
  });

  it("throws a locator error when the packaged executable is missing", () => {
    const resourcesPath = path.join(tempRoot, "resources");

    assert.throws(
      () =>
        resolveBackendCommand({
          isPackaged: true,
          appPath: path.join(tempRoot, "app.asar"),
          resourcesPath,
          platform: "win32",
          env: {},
        }),
      (error) => {
        assert.ok(error instanceof BackendLocatorError);
        assert.match(error.message, /telejoin-backend\.exe/);
        return true;
      }
    );
  });
});

describe("resolveBackendCommand (development)", () => {
  it("uses the project virtual environment and backend script", () => {
    const appPath = path.join(tempRoot, "project");
    const script = touch(path.join(appPath, "backend", "run_backend.py"));
    const python = touch(path.join(appPath, "backend", ".venv", "Scripts", "python.exe"));

    const command = resolveBackendCommand({
      isPackaged: false,
      appPath,
      resourcesPath: path.join(tempRoot, "resources"),
      platform: "win32",
      env: {},
    });

    assert.equal(command.command, python);
    assert.deepEqual(command.args, [script]);
    assert.equal(command.cwd, path.join(appPath, "backend"));
  });

  it("prefers TELEJOIN_PYTHON when it points to an existing interpreter", () => {
    const appPath = path.join(tempRoot, "project");
    const script = touch(path.join(appPath, "backend", "run_backend.py"));
    touch(path.join(appPath, "backend", ".venv", "Scripts", "python.exe"));
    const override = touch(path.join(tempRoot, "custom-python", "python.exe"));

    const command = resolveBackendCommand({
      isPackaged: false,
      appPath,
      resourcesPath: path.join(tempRoot, "resources"),
      platform: "win32",
      env: { TELEJOIN_PYTHON: override },
    });

    assert.equal(command.command, override);
    assert.deepEqual(command.args, [script]);
  });

  it("ignores TELEJOIN_PYTHON when it does not exist and falls back to the venv", () => {
    const appPath = path.join(tempRoot, "project");
    touch(path.join(appPath, "backend", "run_backend.py"));
    const python = touch(path.join(appPath, "backend", ".venv", "Scripts", "python.exe"));

    const command = resolveBackendCommand({
      isPackaged: false,
      appPath,
      resourcesPath: path.join(tempRoot, "resources"),
      platform: "win32",
      env: { TELEJOIN_PYTHON: path.join(tempRoot, "missing-python.exe") },
    });

    assert.equal(command.command, python);
  });

  it("throws a helpful error when the virtual environment is missing", () => {
    const appPath = path.join(tempRoot, "project");
    touch(path.join(appPath, "backend", "run_backend.py"));

    assert.throws(
      () =>
        resolveBackendCommand({
          isPackaged: false,
          appPath,
          resourcesPath: path.join(tempRoot, "resources"),
          platform: "win32",
          env: {},
        }),
      (error) => {
        assert.ok(error instanceof BackendLocatorError);
        assert.match(error.message, /py -3\.14 -m venv backend\\\.venv/);
        assert.match(error.message, /requirements-dev\.txt/);
        return true;
      }
    );
  });

  it("throws when backend/run_backend.py is missing", () => {
    const appPath = path.join(tempRoot, "project");
    fs.mkdirSync(appPath, { recursive: true });

    assert.throws(
      () =>
        resolveBackendCommand({
          isPackaged: false,
          appPath,
          resourcesPath: path.join(tempRoot, "resources"),
          platform: "win32",
          env: {},
        }),
      (error) => {
        assert.ok(error instanceof BackendLocatorError);
        assert.match(error.message, /run_backend\.py/);
        return true;
      }
    );
  });
});
