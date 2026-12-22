"use strict";

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { describe, it } = require("node:test");

const {
  isSafeDataDirectory,
  resetDataDirectory,
} = require("../dist-electron/data-reset.js");

describe("resetDataDirectory", () => {
  it("removes every child while keeping the data directory itself and siblings", () => {
    const parent = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-reset-"));
    const dataDir = path.join(parent, "TeleJoinManager");
    const sibling = path.join(parent, "keep-me.txt");
    fs.mkdirSync(path.join(dataDir, "database"), { recursive: true });
    fs.mkdirSync(path.join(dataDir, "sessions"), { recursive: true });
    fs.mkdirSync(path.join(dataDir, "config"), { recursive: true });
    fs.writeFileSync(path.join(dataDir, "database", "telejoin.db"), "db");
    fs.writeFileSync(path.join(dataDir, "sessions", "telegram.session.enc"), "enc");
    fs.writeFileSync(path.join(dataDir, "config", "session.key"), "key");
    fs.writeFileSync(path.join(dataDir, "root.tmp"), "root");
    fs.writeFileSync(sibling, "safe");

    const result = resetDataDirectory(dataDir);

    assert.equal(result.failed.length, 0, result.failed.join(", "));
    assert.deepEqual(fs.readdirSync(dataDir), []);
    assert.equal(fs.existsSync(dataDir), true);
    assert.equal(fs.readFileSync(sibling, "utf8"), "safe");
    fs.rmSync(parent, { recursive: true, force: true });
  });

  it("treats a missing data directory as already empty", () => {
    const parent = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-reset-missing-"));
    const dataDir = path.join(parent, "TeleJoinManager");
    assert.deepEqual(resetDataDirectory(dataDir), { removed: [], failed: [] });
    fs.rmSync(parent, { recursive: true, force: true });
  });

  it("refuses unsafe and relative directory targets without touching cwd", () => {
    const root = path.parse(path.resolve(os.tmpdir())).root;
    for (const unsafe of [
      root,
      os.homedir(),
      "",
      "   ",
      ".",
      "..",
      path.relative(process.cwd(), os.tmpdir()),
      path.join(root, "Users"),
      path.join(root, "Windows"),
      path.join(root, "TeleJoinManager"),
      path.join(root, "Users", "another-user"),
      path.join(os.tmpdir(), "NotTeleJoinManager"),
    ]) {
      assert.equal(isSafeDataDirectory(unsafe), false, JSON.stringify(unsafe));
      assert.throws(
        () => resetDataDirectory(unsafe),
        /unsafe data directory/,
        JSON.stringify(unsafe)
      );
    }
    const safe = path.join(os.tmpdir(), "TeleJoinManager");
    assert.equal(isSafeDataDirectory(safe), true);
  });

  it("refuses a directory with a different basename even when it exists", () => {
    const parent = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-reset-name-"));
    const other = path.join(parent, "NotTeleJoinManager");
    const sentinel = path.join(other, "keep-me.txt");
    fs.mkdirSync(other, { recursive: true });
    fs.writeFileSync(sentinel, "keep");
    try {
      assert.equal(isSafeDataDirectory(other), false);
      assert.throws(() => resetDataDirectory(other), /unsafe data directory/);
      assert.equal(fs.readFileSync(sentinel, "utf8"), "keep");
    } finally {
      fs.rmSync(parent, { recursive: true, force: true });
    }
  });

  it("refuses a data directory reached through a symlink or junction", (t) => {
    const parent = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-reset-link-"));
    const target = path.join(parent, "real-data");
    const link = path.join(parent, "TeleJoinManager");
    const sentinel = path.join(target, "keep-me.txt");
    fs.mkdirSync(target, { recursive: true });
    fs.writeFileSync(sentinel, "keep");
    try {
      try {
        fs.symlinkSync(target, link, process.platform === "win32" ? "junction" : "dir");
      } catch (error) {
        t.skip(`could not create symlink: ${error.message}`);
        return;
      }
      assert.equal(isSafeDataDirectory(link), false);
      assert.throws(() => resetDataDirectory(link), /unsafe data directory/);
      assert.equal(fs.readFileSync(sentinel, "utf8"), "keep");
    } finally {
      fs.rmSync(parent, { recursive: true, force: true });
    }
  });

  it("never deletes files in a child process working directory when given an empty path", () => {
    const cwd = fs.mkdtempSync(path.join(os.tmpdir(), "telejoin-reset-cwd-"));
    const sentinel = path.join(cwd, "keep-me.txt");
    fs.writeFileSync(sentinel, "sentinel");
    const modulePath = path.join(__dirname, "..", "dist-electron", "data-reset.js");
    const script = `
      const { resetDataDirectory } = require(${JSON.stringify(modulePath)});
      let threw = false;
      try {
        resetDataDirectory("");
      } catch (error) {
        threw = /unsafe data directory/.test(String(error && error.message));
      }
      process.exit(threw ? 0 : 2);
    `;

    const child = spawnSync(process.execPath, ["-e", script], {
      cwd,
      encoding: "utf8",
    });

    try {
      assert.equal(child.status, 0, child.stderr || child.stdout);
      assert.equal(fs.readFileSync(sentinel, "utf8"), "sentinel");
    } finally {
      fs.rmSync(cwd, { recursive: true, force: true });
    }
  });
});
