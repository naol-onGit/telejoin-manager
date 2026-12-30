"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { describe, it } = require("node:test");

const { IPC_CHANNELS } = require("../dist-electron/ipc/channels.js");

const preloadSource = fs.readFileSync(
  path.join(__dirname, "..", "dist-electron", "preload.js"),
  "utf8"
);

describe("sandboxed preload bundle", () => {
  it("only requires the electron module (sandbox-compatible)", () => {
    const required = [...preloadSource.matchAll(/require\((["'])([^"']+)\1\)/g)].map((m) => m[2]);
    assert.ok(required.length > 0, "preload should require electron");
    assert.deepEqual([...new Set(required)], ["electron"]);
  });

  it("keeps its channel names in sync with electron/ipc/channels.ts", () => {
    for (const [name, channel] of Object.entries(IPC_CHANNELS)) {
      assert.ok(
        preloadSource.includes(JSON.stringify(channel)),
        `preload is missing channel ${name} (${channel})`
      );
    }
  });

  it("exposes the telejoin namespace through contextBridge only", () => {
    assert.match(preloadSource, /exposeInMainWorld\(["']telejoin["']/);
    assert.ok(!preloadSource.includes("nodeIntegration"));
    assert.ok(!preloadSource.includes("sendSync"));
  });

  it("forwards the explicit start confirmation to the main process", () => {
    assert.match(
      preloadSource,
      /start:\s*\(confirmed\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.queueStart,\s*confirmed\)/
    );
  });

  it("forwards export and delete confirmations explicitly", () => {
    assert.match(
      preloadSource,
      /deleteAllLocalData:\s*\(confirmed\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.settingsDeleteAll,\s*confirmed\)/
    );
    assert.match(
      preloadSource,
      /exportCsv:\s*\(confirmed\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.queueExport,\s*confirmed\)/
    );
    assert.match(
      preloadSource,
      /exportCsv:\s*\(input\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.historyExport,\s*input\)/
    );
  });

  it("forwards account-scoped confirmations with the account id", () => {
    assert.match(
      preloadSource,
      /startAccount:\s*\(accountId,\s*confirmed\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.queueStartAccount,\s*accountId,\s*confirmed\)/
    );
    assert.match(
      preloadSource,
      /exportAccountCsv:\s*\(accountId,\s*confirmed\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.queueExportAccount,\s*accountId,\s*confirmed\)/
    );
    assert.match(
      preloadSource,
      /exportAccountCsv:\s*\(accountId,\s*input\)\s*=>\s*[\w.]+\.ipcRenderer\.invoke\([\w.]+\.historyExportAccount,\s*accountId,\s*input\)/
    );
  });
});

describe("IPC channel names", () => {
  it("are unique and namespaced", () => {
    const values = Object.values(IPC_CHANNELS);
    assert.equal(new Set(values).size, values.length);
    for (const channel of values) {
      assert.match(
        channel,
        /^(system|telegram|queue|history|dashboard|settings|accounts|links):[a-z-]+$/
      );
    }
  });
});
