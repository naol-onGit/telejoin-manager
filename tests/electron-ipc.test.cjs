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
  validateAccountAuthStartInput,
  validateBatchLinkIds,
  validateDeleteAllLocalDataConfirmation,
  validateHistoryExportInput,
  validateHistoryQuery,
  validateLinkOverrideInput,
  validateLinkQuery,
  validateQueueExportConfirmation,
  validateQueueStartConfirmation,
  validateSettingsUpdate,
  validateTelegramCredentialsInput,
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

describe("validateTelegramCredentialsInput", () => {
  it("accepts api id and api hash with no extra fields", () => {
    assert.deepEqual(validateTelegramCredentialsInput({ apiId: 12345, apiHash: "abc" }), {
      ok: true,
      data: { apiId: 12345, apiHash: "abc" },
    });
  });

  it("rejects invalid ids, hashes, and unknown fields", () => {
    for (const value of [
      undefined,
      null,
      [],
      { apiId: 0, apiHash: "abc" },
      { apiId: 2_147_483_648, apiHash: "abc" },
      { apiId: 1.5, apiHash: "abc" },
      { apiId: 10, apiHash: "" },
      { apiId: 10, apiHash: "   " },
      { apiId: 10, apiHash: "x".repeat(257) },
      { apiId: 10, apiHash: "abc", extra: true },
    ]) {
      const result = validateTelegramCredentialsInput(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateAccountAuthStartInput", () => {
  it("accepts new and reconnect sign-in inputs", () => {
    assert.deepEqual(validateAccountAuthStartInput({ phone: "+14155550123" }), {
      ok: true,
      data: { phone: "+14155550123", accountId: null },
    });
    assert.deepEqual(
      validateAccountAuthStartInput({ phone: "+14155550123", accountId: 4 }),
      { ok: true, data: { phone: "+14155550123", accountId: 4 } }
    );
  });

  it("rejects missing phones, invalid account ids, and unknown fields", () => {
    for (const value of [
      undefined,
      null,
      {},
      { phone: "" },
      { phone: "   " },
      { phone: "x".repeat(65) },
      { phone: "+14155550123", accountId: 0 },
      { phone: "+14155550123", accountId: 1.5 },
      { phone: "+14155550123", extra: true },
    ]) {
      const result = validateAccountAuthStartInput(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateLinkQuery", () => {
  it("defaults filters and accepts all supported fields", () => {
    assert.deepEqual(validateLinkQuery(undefined), {
      ok: true,
      data: { includeRemoved: false, limit: 100, offset: 0 },
    });
    assert.deepEqual(
      validateLinkQuery({
        status: "pending_validation",
        accessRequirement: "approval_required",
        search: "alpha",
        includeRemoved: true,
        limit: 50,
        offset: 10,
      }),
      {
        ok: true,
        data: {
          status: "pending_validation",
          accessRequirement: "approval_required",
          search: "alpha",
          includeRemoved: true,
          limit: 50,
          offset: 10,
        },
      }
    );
  });

  it("rejects invalid filters, paging, and unknown fields", () => {
    for (const value of [
      [],
      { status: 1 },
      { accessRequirement: "maybe" },
      { search: "x".repeat(121) },
      { includeRemoved: "true" },
      { limit: 0 },
      { limit: 501 },
      { limit: 1.5 },
      { offset: -1 },
      { extra: true },
    ]) {
      const result = validateLinkQuery(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateLinkOverrideInput", () => {
  it("accepts allowed statuses, clear, and notes up to 500 chars", () => {
    assert.deepEqual(validateLinkOverrideInput({ status: "joined", note: "manual" }), {
      ok: true,
      data: { status: "joined", note: "manual" },
    });
    assert.deepEqual(validateLinkOverrideInput({ status: null, note: null }), {
      ok: true,
      data: { status: null, note: null },
    });
    assert.deepEqual(validateLinkOverrideInput({}), {
      ok: true,
      data: { status: null, note: null },
    });
  });

  it("rejects invalid statuses, long notes, and unknown fields", () => {
    for (const value of [
      undefined,
      [],
      { status: "removed" },
      { status: 1 },
      { status: "active", note: "x".repeat(501) },
      { status: "active", note: 3 },
      { status: "active", extra: true },
    ]) {
      const result = validateLinkOverrideInput(value);
      assert.equal(result.ok, false, JSON.stringify(value));
      assert.equal(result.error.code, "invalid_request");
    }
  });
});

describe("validateBatchLinkIds", () => {
  it("accepts integer link ids and preserves duplicates for backend reporting", () => {
    assert.deepEqual(validateBatchLinkIds([11, 12, 11]), {
      ok: true,
      data: [11, 12, 11],
    });
  });

  it("rejects empty, oversized, and non-integer selections", () => {
    for (const value of [
      undefined,
      "11",
      [],
      [0],
      [-1],
      [1.5],
      ["11"],
      Array.from({ length: 5001 }, (_, index) => index + 1),
    ]) {
      const result = validateBatchLinkIds(value);
      assert.equal(result.ok, false, typeof value === "object" ? `len=${value?.length}` : String(value));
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
