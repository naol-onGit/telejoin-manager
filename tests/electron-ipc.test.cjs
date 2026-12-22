"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { describe, it } = require("node:test");

const {
  isAllowedRendererRequestUrl,
  isAllowedRendererUrl,
} = require("../dist-electron/ipc/url-policy.js");
const {
  validateDeleteAllLocalDataConfirmation,
  validateHistoryExportInput,
  validateHistoryQuery,
  validateQueueExportConfirmation,
  validateQueueStartConfirmation,
  validateSettingsUpdate,
} = require("../dist-electron/ipc/register-ipc.js");

const FILE_URL = pathToFileURL(
  path.join(__dirname, "..", "frontend", "dist", "index.html")
).href;
const DEV_URL = "http://127.0.0.1:5173/";

describe("isAllowedRendererRequestUrl", () => {
  it("blocks all network protocols for the production renderer", () => {
    for (const url of [
      "http://127.0.0.1:5173/",
      "http://example.com/",
      "https://api.telegram.org/",
      "ws://127.0.0.1:5173/",
      "wss://example.com/",
    ]) {
      assert.equal(isAllowedRendererRequestUrl(url, null), false, url);
    }
  });

  it("allows local renderer document and asset protocols", () => {
    for (const url of [
      "file:///C:/app/frontend/dist/index.html",
      "data:text/plain,hello",
      "blob:null/1234",
      "devtools://devtools/bundled/inspector.html",
    ]) {
      assert.equal(isAllowedRendererRequestUrl(url, null), true, url);
    }
    assert.equal(isAllowedRendererRequestUrl("javascript:alert(1)", null), false);
    assert.equal(isAllowedRendererRequestUrl("not a url", null), false);
  });

  it("allows only the Vite dev origin and its WebSocket during development", () => {
    const dev = "http://127.0.0.1:5173/";
    assert.equal(isAllowedRendererRequestUrl("http://127.0.0.1:5173/src/main.tsx", dev), true);
    assert.equal(isAllowedRendererRequestUrl("ws://127.0.0.1:5173/", dev), true);
    for (const url of [
      "http://127.0.0.1:5174/",
      "http://localhost:5173/",
      "https://127.0.0.1:5173/",
      "ws://127.0.0.1:5174/",
      "https://example.com/",
      "ws://example.com/",
    ]) {
      assert.equal(isAllowedRendererRequestUrl(url, dev), false, url);
    }
  });
});

describe("validateQueueStartConfirmation", () => {
  it("accepts only the explicit boolean true", () => {
    assert.deepEqual(validateQueueStartConfirmation(true), { ok: true, data: true });
  });

  it("rejects omitted, falsy, string, and object confirmations", () => {
    for (const value of [undefined, null, false, 0, 1, "true", {}, [], { confirmed: true }]) {
      const result = validateQueueStartConfirmation(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "confirmation_required");
      assert.match(result.error.hint, /Telegram limits apply/);
    }
  });
});

describe("validateQueueExportConfirmation", () => {
  it("accepts only true and warns about plaintext invitation links", () => {
    assert.deepEqual(validateQueueExportConfirmation(true), { ok: true, data: true });
    for (const value of [undefined, false, 1, "true", {}]) {
      const result = validateQueueExportConfirmation(value);
      assert.equal(result.ok, false);
      assert.equal(result.error.code, "confirmation_required");
      assert.match(result.error.hint, /plaintext invitation links/);
    }
  });
});

describe("validateDeleteAllLocalDataConfirmation", () => {
  it("requires an explicit boolean true confirmation", () => {
    assert.deepEqual(validateDeleteAllLocalDataConfirmation(true), { ok: true, data: true });
    for (const value of [undefined, false, "true", 1, {}]) {
      const result = validateDeleteAllLocalDataConfirmation(value);
      assert.equal(result.ok, false);
      assert.equal(result.error.code, "confirmation_required");
      assert.match(result.error.hint, /permanently removes/);
    }
  });
});

describe("validateHistoryExportInput", () => {
  it("requires confirmation and validates optional filters", () => {
    assert.deepEqual(validateHistoryExportInput({ confirmed: true }), {
      ok: true,
      data: { confirmed: true, query: null, eventType: null },
    });
    assert.deepEqual(
      validateHistoryExportInput({ confirmed: true, query: "alpha", eventType: "item_joined" }),
      { ok: true, data: { confirmed: true, query: "alpha", eventType: "item_joined" } }
    );
  });

  it("rejects missing confirmation, bad types, and overlong filters", () => {
    for (const value of [undefined, {}, { confirmed: false }, { confirmed: "true" }]) {
      const result = validateHistoryExportInput(value);
      assert.equal(result.ok, false);
      assert.equal(result.error.code, "confirmation_required");
    }
    for (const value of [
      { confirmed: true, query: 7 },
      { confirmed: true, query: "x".repeat(121) },
      { confirmed: true, eventType: "x".repeat(65) },
      { confirmed: true, eventType: [] },
      { confirmed: true, extra: "nope" },
    ]) {
      const result = validateHistoryExportInput(value);
      assert.equal(result.ok, false);
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateSettingsUpdate", () => {
  const valid = {
    theme: "light",
    notificationsEnabled: false,
    notifyOnComplete: true,
    notifyOnAttention: false,
  };

  it("accepts complete validated settings objects", () => {
    assert.deepEqual(validateSettingsUpdate(valid), { ok: true, data: valid });
  });

  it("rejects invalid themes, non-boolean flags, missing fields, and unknown keys", () => {
    for (const value of [
      undefined,
      null,
      [],
      { ...valid, theme: "neon" },
      { ...valid, notificationsEnabled: "false" },
      { ...valid, notifyOnComplete: 1 },
      { theme: valid.theme, notificationsEnabled: true },
      { ...valid, extra: true },
    ]) {
      const result = validateSettingsUpdate(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateHistoryQuery", () => {
  it("defaults paging and accepts optional search filters", () => {
    assert.deepEqual(validateHistoryQuery(undefined), {
      ok: true,
      data: { limit: 50, offset: 0 },
    });
    assert.deepEqual(
      validateHistoryQuery({ limit: 25, offset: 5, query: "alpha", eventType: "item_failed" }),
      { ok: true, data: { limit: 25, offset: 5, query: "alpha", eventType: "item_failed" } }
    );
  });

  it("rejects invalid paging and filter types", () => {
    for (const value of [
      { limit: 0 },
      { limit: 201 },
      { offset: -1 },
      { query: "x".repeat(121) },
      { query: 3 },
      { eventType: "x".repeat(65) },
      { eventType: {} },
      { limit: 10, unexpected: true },
      { query: "x", result: [] },
    ]) {
      const result = validateHistoryQuery(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("isAllowedRendererUrl (production file://)", () => {
  it("allows only the exact index.html file URL", () => {
    assert.equal(isAllowedRendererUrl(FILE_URL, FILE_URL), true);
    assert.equal(isAllowedRendererUrl(`${FILE_URL}#/dashboard`, FILE_URL), false);
    assert.equal(
      isAllowedRendererUrl(pathToFileURL(path.join(__dirname, "..", "frontend", "dist", "other.html")).href, FILE_URL),
      false
    );
    assert.equal(isAllowedRendererUrl("file:///C:/Windows/System32/calc.exe", FILE_URL), false);
    assert.equal(isAllowedRendererUrl("https://example.com/", FILE_URL), false);
    assert.equal(isAllowedRendererUrl("about:blank", FILE_URL), false);
  });
});

describe("isAllowedRendererUrl (development http://127.0.0.1)", () => {
  it("allows pages on the same loopback origin", () => {
    assert.equal(isAllowedRendererUrl(DEV_URL, DEV_URL), true);
    assert.equal(isAllowedRendererUrl(`${DEV_URL}index.html`, DEV_URL), true);
    assert.equal(isAllowedRendererUrl("http://127.0.0.1:5173/src/main.tsx?t=1", DEV_URL), true);
  });

  it("rejects every other origin", () => {
    for (const url of [
      "http://127.0.0.1:5174/",
      "http://localhost:5173/",
      "https://127.0.0.1:5173/",
      "http://127.0.0.1:5173.evil.example/",
      "http://127.0.0.1:5173@evil.example/",
      "https://example.com/http://127.0.0.1:5173/",
      "javascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "file:///C:/Windows/System32/calc.exe",
      "about:blank",
      "",
    ]) {
      assert.equal(isAllowedRendererUrl(url, DEV_URL), false, url);
    }
  });

  it("rejects malformed URLs and empty inputs", () => {
    assert.equal(isAllowedRendererUrl("not a url", DEV_URL), false);
    assert.equal(isAllowedRendererUrl(DEV_URL, "not a url"), false);
    assert.equal(isAllowedRendererUrl("", ""), false);
  });
});
