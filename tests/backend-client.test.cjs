"use strict";

const assert = require("node:assert/strict");
const { describe, it } = require("node:test");

const { BackendClient } = require("../dist-electron/backend/backend-client.js");

const TOKEN = "test-token-0123456789abcdef0123456789abcdef";

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function recordingFetch(responder) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url: String(url), init });
    return responder(String(url), init);
  };
  return { calls, fetchImpl };
}

const HEALTHY_BODY = {
  status: "ok",
  service: "telejoin-backend",
  version: "0.1.0",
  uptime_seconds: 12.5,
  database: { status: "ok", schema_revision: "0002_v2_account_ownership" },
};

describe("BackendClient.health", () => {
  it("sends the token in the header (never the URL) and parses the payload", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(HEALTHY_BODY));
    const client = new BackendClient({ port: 43210, token: TOKEN, fetchImpl });

    const health = await client.health();

    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "http://127.0.0.1:43210/api/v1/health");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.ok(!calls[0].url.includes(TOKEN), "token must not appear in the URL");
    assert.deepEqual(health, {
      status: "ok",
      service: "telejoin-backend",
      version: "0.1.0",
      uptime_seconds: 12.5,
      database: { status: "ok", schema_revision: "0002_v2_account_ownership" },
    });
  });

  it("normalizes optional fields when the backend omits them", async () => {
    const { fetchImpl } = recordingFetch(() =>
      jsonResponse({ status: "degraded", version: "1.2.3", database: { status: "unavailable" } })
    );
    const client = new BackendClient({ port: 1234, token: TOKEN, fetchImpl });

    const health = await client.health();

    assert.equal(health.status, "degraded");
    assert.equal(health.service, "telejoin-backend");
    assert.equal(health.uptime_seconds, 0);
    assert.deepEqual(health.database, { status: "unavailable", schema_revision: null });
  });

  it("throws on a non-200 response", async () => {
    const { fetchImpl } = recordingFetch(() => jsonResponse({ detail: "Unauthorized" }, 401));
    const client = new BackendClient({ port: 1234, token: TOKEN, fetchImpl });

    await assert.rejects(() => client.health(), /HTTP 401/);
  });

  it("throws on a malformed or unexpected response body", async () => {
    for (const body of [
      null,
      [],
      { status: "weird", version: "0.1.0", database: { status: "ok" } },
      { status: "ok", version: 42, database: { status: "ok" } },
      { status: "ok", version: "0.1.0", database: { status: "unknown" } },
      { status: "ok", version: "0.1.0" },
    ]) {
      const { fetchImpl } = recordingFetch(() => jsonResponse(body));
      const client = new BackendClient({ port: 1234, token: TOKEN, fetchImpl });
      await assert.rejects(() => client.health(), /unexpected/i, JSON.stringify(body));
    }
  });
});

describe("BackendClient.requestShutdown", () => {
  it("POSTs to the shutdown endpoint with authentication", async () => {
    const { calls, fetchImpl } = recordingFetch(() =>
      jsonResponse({ status: "shutting_down" }, 202)
    );
    const client = new BackendClient({ port: 5555, token: TOKEN, fetchImpl });

    await client.requestShutdown();

    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "http://127.0.0.1:5555/api/v1/system/shutdown");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
  });

  it("throws when the shutdown request is rejected", async () => {
    const { fetchImpl } = recordingFetch(() => jsonResponse({ detail: "Unauthorized" }, 401));
    const client = new BackendClient({ port: 5555, token: TOKEN, fetchImpl });

    await assert.rejects(() => client.requestShutdown(), /HTTP 401/);
  });
});

describe("BackendClient Telegram methods", () => {
  it("parses account status and sends the token header", async () => {
    const { calls, fetchImpl } = recordingFetch(() =>
      jsonResponse({
        connected: true,
        credentials_saved: true,
        account: {
          telegram_user_id: 123,
          username: "alice",
          display_name: "Alice Example",
          phone_masked: "+14***23",
          connected_at: "2026-01-01T00:00:00Z",
          last_verified_at: "2026-01-02T00:00:00Z",
        },
      })
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.getTelegramStatus();

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/telegram/account");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.deepEqual(result, {
      ok: true,
      data: {
        connected: true,
        credentialsSaved: true,
        account: {
          telegramUserId: 123,
          username: "alice",
          displayName: "Alice Example",
          phoneMasked: "+14***23",
          connectedAt: "2026-01-01T00:00:00Z",
          lastVerifiedAt: "2026-01-02T00:00:00Z",
        },
      },
    });
  });

  it("posts auth input as snake_case JSON and parses the start result", async () => {
    const { calls, fetchImpl } = recordingFetch(() =>
      jsonResponse(
        {
          status: "code_sent",
          phone_masked: "+14***23",
          code_type: "SentCodeTypeApp",
          timeout_seconds: 60,
          next_code_type: null,
        },
        202
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.startTelegramAuth({
      apiId: 12345,
      apiHash: "hash-value",
      phone: "+14155550123",
    });

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/telegram/auth/start");
    assert.equal(calls[0].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[0].init.body), {
      api_id: 12345,
      api_hash: "hash-value",
      phone: "+14155550123",
    });
    assert.deepEqual(result, {
      ok: true,
      data: {
        status: "code_sent",
        phoneMasked: "+14***23",
        codeType: "SentCodeTypeApp",
        timeoutSeconds: 60,
        nextCodeType: null,
      },
    });
  });

  it("posts verification codes and passwords to their own endpoints", async () => {
    const { calls, fetchImpl } = recordingFetch((url) =>
      jsonResponse(
        url.endsWith("/verify-password")
          ? { status: "connected", account: null }
          : { status: "password_required", account: null }
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const codeResult = await client.submitTelegramCode("12345");
    const passwordResult = await client.submitTelegramPassword("secret-pass");

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/telegram/auth/verify-code");
    assert.deepEqual(JSON.parse(calls[0].init.body), { code: "12345" });
    assert.deepEqual(codeResult, {
      ok: true,
      data: { status: "password_required", account: null },
    });
    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/telegram/auth/verify-password");
    assert.deepEqual(JSON.parse(calls[1].init.body), { password: "secret-pass" });
    assert.deepEqual(passwordResult, {
      ok: true,
      data: { status: "connected", account: null },
    });
  });

  it("returns structured backend errors such as FloodWait", async () => {
    const { fetchImpl } = recordingFetch(() =>
      jsonResponse(
        {
          detail: {
            code: "flood_wait",
            message: "Telegram asked to wait 42 seconds before trying again.",
            hint: "Wait for the requested time, then retry.",
            retry_after: 42,
          },
        },
        429
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.submitTelegramCode("12345");

    assert.deepEqual(result, {
      ok: false,
      error: {
        code: "flood_wait",
        message: "Telegram asked to wait 42 seconds before trying again.",
        hint: "Wait for the requested time, then retry.",
        retryAfter: 42,
        status: 429,
      },
    });
  });

  it("returns a structured error when the connection fails", async () => {
    const fetchImpl = async () => {
      throw new Error("connect ECONNREFUSED");
    };
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.cancelTelegramAuth();

    assert.equal(result.ok, false);
    assert.equal(result.error.code, "network_error");
    assert.equal(result.error.status, 0);
    assert.match(result.error.message, /ECONNREFUSED/);
  });

  it("posts cancel and logout endpoints", async () => {
    const { calls, fetchImpl } = recordingFetch((url) =>
      jsonResponse({ status: url.endsWith("/logout") ? "disconnected" : "cancelled" })
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const cancelResult = await client.cancelTelegramAuth();
    const logoutResult = await client.logoutTelegram();

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/telegram/auth/cancel");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/telegram/logout");
    assert.deepEqual(cancelResult, { ok: true, data: { status: "cancelled" } });
    assert.deepEqual(logoutResult, { ok: true, data: { status: "disconnected" } });
  });

  it("does not treat malformed success payloads as valid", async () => {
    const { fetchImpl } = recordingFetch(() => jsonResponse({ connected: "yes" }));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.getTelegramStatus();

    assert.equal(result.ok, false);
    assert.equal(result.error.code, "network_error");
  });
});

const QUEUE_ITEM_BODY = {
  id: 7,
  queue_id: 1,
  position: 1,
  link_type: "private_invite",
  display: "t.me/+••••3456",
  public_username: null,
  normalized_url: null,
  community_id: null,
  community_username: null,
  community_title: null,
  status: "pending",
  error_code: null,
  error_message: null,
  retry_at: null,
  attempt_count: 0,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  processed_at: null,
};

const QUEUE_STATE_BODY = {
  queue: {
    id: 1,
    name: "Join queue",
    status: "idle",
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    started_at: null,
    paused_at: null,
    stopped_at: null,
    completed_at: null,
  },
  items: [QUEUE_ITEM_BODY],
  counts: {
    pending: 1,
    processing: 0,
    joined: 0,
    already_joined: 0,
    approval_required: 0,
    invalid: 0,
    expired: 0,
    failed: 0,
    rate_limited: 0,
  },
  total: 1,
};

const REVIEW_ENTRY_BODY = {
  index: 1,
  raw_display: "t.me/+••••3456",
  status: "ready",
  kind: "private_invite",
  display: "t.me/+••••3456",
  public_username: null,
  normalized_url: null,
  error_code: null,
  error_message: null,
};

describe("BackendClient queue methods", () => {
  it("gets the queue with authentication and parses camelCase fields", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(QUEUE_STATE_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.getQueue();

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/queue");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.equal(result.ok, true);
    assert.equal(result.data.queue.id, 1);
    assert.equal(result.data.queue.status, "idle");
    assert.equal(result.data.queue.startedAt, null);
    assert.equal(result.data.total, 1);
    assert.equal(result.data.counts.pending, 1);
    assert.equal(result.data.counts.already_joined, 0);
    assert.equal(result.data.counts.rate_limited, 0);
    assert.deepEqual(result.data.items[0], {
      id: 7,
      queueId: 1,
      position: 1,
      linkType: "private_invite",
      display: "t.me/+••••3456",
      publicUsername: null,
      normalizedUrl: null,
      communityId: null,
      communityUsername: null,
      communityTitle: null,
      status: "pending",
      errorCode: null,
      errorMessage: null,
      retryAt: null,
      attemptCount: 0,
      createdAt: "2026-01-01T00:00:00Z",
      updatedAt: "2026-01-01T00:00:00Z",
      processedAt: null,
    });
  });

  it("previews and adds links by posting raw text as JSON", async () => {
    const { calls, fetchImpl } = recordingFetch((url) =>
      jsonResponse(
        url.endsWith("/links/preview")
          ? {
              entries: [REVIEW_ENTRY_BODY],
              summary: {
                total: 1,
                ready: 1,
                duplicate_batch: 0,
                duplicate_queue: 0,
                invalid: 0,
              },
            }
          : {
              entries: [{ ...REVIEW_ENTRY_BODY, status: "added" }],
              summary: {
                total: 1,
                added: 1,
                duplicate_batch: 0,
                duplicate_queue: 0,
                invalid: 0,
              },
              queue: QUEUE_STATE_BODY,
            }
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const text = "https://t.me/+AbCdEf123456";

    const preview = await client.previewLinks(text);
    const added = await client.addLinks(text);

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/queue/links/preview");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.deepEqual(JSON.parse(calls[0].init.body), { text });
    assert.equal(preview.ok, true);
    assert.equal(preview.data.summary.ready, 1);
    assert.equal(preview.data.summary.duplicateQueue, 0);
    assert.equal(preview.data.entries[0].rawDisplay, "t.me/+••••3456");
    assert.equal(preview.data.entries[0].errorCode, null);

    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/queue/links");
    assert.equal(calls[1].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[1].init.body), { text });
    assert.equal(added.ok, true);
    assert.equal(added.data.summary.added, 1);
    assert.equal(added.data.entries[0].status, "added");
    assert.equal(added.data.queue.items[0].linkType, "private_invite");
  });

  it("uses the lifecycle, retry, remove, and clear endpoints", async () => {
    const { calls, fetchImpl } = recordingFetch((url) =>
      jsonResponse(
        url.endsWith("/clear-completed")
          ? { removed: 2, state: QUEUE_STATE_BODY }
          : QUEUE_STATE_BODY
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const started = await client.startQueue(true);
    const declined = await client.startQueue(false);
    const paused = await client.pauseQueue();
    const resumed = await client.resumeQueue();
    const stopped = await client.stopQueue();
    const retried = await client.retryQueueItem(7);
    const removed = await client.removeQueueItem(7);
    const cleared = await client.clearCompleted();

    assert.deepEqual(
      calls.map((call) => [call.init.method, call.url]),
      [
        ["POST", "http://127.0.0.1:7777/api/v1/queue/start"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/start"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/pause"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/resume"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/stop"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/items/7/retry"],
        ["DELETE", "http://127.0.0.1:7777/api/v1/queue/items/7"],
        ["POST", "http://127.0.0.1:7777/api/v1/queue/clear-completed"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[0].init.body), { confirmed: true });
    assert.deepEqual(JSON.parse(calls[1].init.body), { confirmed: false });
    for (const call of calls) {
      assert.equal(call.init.headers["X-TeleJoin-Token"], TOKEN);
    }
    for (const result of [started, declined, paused, resumed, stopped, retried, removed]) {
      assert.equal(result.ok, true);
      assert.equal(result.data.queue.id, 1);
    }
    assert.equal(cleared.ok, true);
    assert.equal(cleared.data.removed, 2);
    assert.equal(cleared.data.state.total, 1);
  });

  it("returns structured errors from queue endpoints", async () => {
    const { fetchImpl } = recordingFetch(() =>
      jsonResponse(
        {
          detail: {
            code: "too_many_links",
            message: "Paste up to 50 links at a time. Found 51 entries.",
            hint: "Split the list into batches of 50 or fewer links.",
            retry_after: null,
          },
        },
        400
      )
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.previewLinks("links");

    assert.deepEqual(result, {
      ok: false,
      error: {
        code: "too_many_links",
        message: "Paste up to 50 links at a time. Found 51 entries.",
        hint: "Split the list into batches of 50 or fewer links.",
        retryAfter: null,
        status: 400,
      },
    });
  });

  it("rejects invalid item ids without calling fetch", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({}));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    for (const badId of [0, -1, 1.5, Number.NaN]) {
      const retry = await client.retryQueueItem(badId);
      const remove = await client.removeQueueItem(badId);
      assert.equal(retry.ok, false);
      assert.equal(retry.error.code, "network_error");
      assert.equal(remove.ok, false);
    }
    assert.equal(calls.length, 0);
  });

  it("rejects malformed queue payloads", async () => {
    const bodies = [
      { queue: null, items: "nope", counts: {}, total: 0 },
      { ...QUEUE_STATE_BODY, counts: { pending: 1 } },
      { ...QUEUE_STATE_BODY, items: [{ ...QUEUE_ITEM_BODY, status: "unknown" }] },
      { ...QUEUE_STATE_BODY, queue: { ...QUEUE_STATE_BODY.queue, status: "paused?" } },
    ];
    for (const body of bodies) {
      const { fetchImpl } = recordingFetch(() => jsonResponse(body));
      const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
      const result = await client.getQueue();
      assert.equal(result.ok, false, JSON.stringify(body));
      assert.equal(result.error.code, "network_error");
    }
  });
});

describe("BackendClient history methods", () => {
  const HISTORY_BODY = {
    events: [
      {
        id: 5,
        event_type: "links_added",
        queue_id: 1,
        queue_item_id: null,
        message: "Added 1 link(s) to the queue (0 duplicate(s), 0 invalid skipped).",
        details: { added: 1, invalid: 0 },
        created_at: "2026-01-01T00:00:00Z",
      },
    ],
    total: 1,
    limit: 25,
    offset: 0,
  };

  it("requests a page and parses history events", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(HISTORY_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.listHistory({ limit: 25, offset: 0 });

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/history?limit=25&offset=0");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.equal(result.ok, true);
    assert.equal(result.data.total, 1);
    assert.equal(result.data.limit, 25);
    assert.equal(result.data.offset, 0);
    assert.deepEqual(result.data.events[0], {
      id: 5,
      eventType: "links_added",
      queueId: 1,
      queueItemId: null,
      message: "Added 1 link(s) to the queue (0 duplicate(s), 0 invalid skipped).",
      details: { added: 1, invalid: 0 },
      createdAt: "2026-01-01T00:00:00Z",
    });
  });

  it("uses default paging and rejects invalid queries", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(HISTORY_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    await client.listHistory();
    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/history?limit=50&offset=0");

    for (const query of [{ limit: 0 }, { limit: 201 }, { offset: -1 }, { limit: 1.5 }]) {
      const result = await client.listHistory(query);
      assert.equal(result.ok, false);
      assert.equal(result.error.code, "network_error");
    }
    assert.equal(calls.length, 1);
  });

  it("passes search filters as query parameters", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(HISTORY_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.listHistory({
      limit: 25,
      offset: 0,
      query: "alpha group",
      eventType: "item_joined",
    });

    assert.equal(result.ok, true);
    assert.equal(
      calls[0].url,
      "http://127.0.0.1:7777/api/v1/history?limit=25&offset=0&query=alpha+group&event_type=item_joined"
    );
  });
});

describe("BackendClient settings and dashboard methods", () => {
  const SETTINGS_BODY = {
    theme: "light",
    notifications_enabled: false,
    notify_on_complete: true,
    notify_on_attention: false,
  };

  const DASHBOARD_BODY = {
    queue: QUEUE_STATE_BODY.queue,
    counts: QUEUE_STATE_BODY.counts,
    total: 1,
    finished: 0,
    successful: 0,
    success_rate: null,
    needs_attention: 0,
    pending: 1,
    processed_last_7_days: 0,
    joined_last_7_days: 0,
    history_total: 3,
    events_last_7_days: 2,
    last_activity_at: "2026-01-01T00:00:00Z",
    recent_events: [
      {
        id: 3,
        event_type: "links_added",
        queue_id: 1,
        queue_item_id: null,
        message: "Added 1 link.",
        details: { added: 1 },
        created_at: "2026-01-01T00:00:00Z",
      },
    ],
  };

  it("gets and updates settings with snake_case conversion", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(SETTINGS_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const fetched = await client.getSettings();
    const updated = await client.updateSettings({
      theme: "light",
      notificationsEnabled: false,
      notifyOnComplete: true,
      notifyOnAttention: false,
    });

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/settings");
    assert.equal(calls[0].init.method, "GET");
    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/settings");
    assert.equal(calls[1].init.method, "PUT");
    assert.deepEqual(JSON.parse(calls[1].init.body), SETTINGS_BODY);
    for (const call of calls) {
      assert.equal(call.init.headers["X-TeleJoin-Token"], TOKEN);
    }
    assert.deepEqual(fetched, {
      ok: true,
      data: {
        theme: "light",
        notificationsEnabled: false,
        notifyOnComplete: true,
        notifyOnAttention: false,
      },
    });
    assert.deepEqual(updated, fetched);
  });

  it("parses dashboard analytics and rejects malformed payloads", async () => {
    const { fetchImpl } = recordingFetch(() => jsonResponse(DASHBOARD_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.getDashboard();

    assert.equal(result.ok, true);
    assert.equal(result.data.total, 1);
    assert.equal(result.data.successRate, null);
    assert.equal(result.data.pending, 1);
    assert.equal(result.data.eventsLast7Days, 2);
    assert.equal(result.data.recentEvents[0].eventType, "links_added");

    const malformed = recordingFetch(() => jsonResponse({ ...DASHBOARD_BODY, counts: {} }));
    const badClient = new BackendClient({
      port: 7777,
      token: TOKEN,
      fetchImpl: malformed.fetchImpl,
    });
    const bad = await badClient.getDashboard();
    assert.equal(bad.ok, false);
    assert.equal(bad.error.code, "network_error");
  });

  it("rejects invalid settings payloads before making a request", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(SETTINGS_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const badTheme = await client.updateSettings({ ...SETTINGS_BODY, theme: "neon" });
    const badFlag = await client.updateSettings({
      theme: "light",
      notificationsEnabled: "no",
      notifyOnComplete: true,
      notifyOnAttention: false,
    });

    assert.equal(badTheme.ok, false);
    assert.equal(badFlag.ok, false);
    assert.equal(calls.length, 0);
  });
});

describe("BackendClient export methods", () => {
  const EXPORT_BODY = {
    filename: "telejoin-queue-20260101-120000.csv",
    content: "position,status\r\n1,joined\r\n",
    row_count: 1,
    truncated: false,
    includes_plaintext_invites: false,
  };

  it("posts confirmed history and queue exports", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(EXPORT_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const history = await client.exportHistory({
      query: "alpha",
      eventType: "item_joined",
    });
    const queue = await client.exportQueue(true);

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/history/export");
    assert.equal(calls[0].init.method, "POST");
    assert.equal(calls[0].init.headers["X-TeleJoin-Token"], TOKEN);
    assert.deepEqual(JSON.parse(calls[0].init.body), {
      confirmed: true,
      query: "alpha",
      event_type: "item_joined",
    });
    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/queue/export");
    assert.deepEqual(JSON.parse(calls[1].init.body), { confirmed: true });
    for (const result of [history, queue]) {
      assert.equal(result.ok, true);
      assert.equal(result.data.filename, EXPORT_BODY.filename);
      assert.equal(result.data.rowCount, 1);
      assert.equal(result.data.content, EXPORT_BODY.content);
    }
  });

  it("rejects unknown fields and filters before calling fetch", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse(EXPORT_BODY));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const badQuery = await client.exportHistory({ query: "x".repeat(121) });
    assert.equal(badQuery.ok, false);
    assert.equal(calls.length, 0);
  });

  it("rejects unsafe export filenames from the backend", async () => {
    for (const filename of ["../evil.csv", "C:\\evil.csv", "evil.txt", "sub/dir.csv", ""]) {
      const { fetchImpl } = recordingFetch(() =>
        jsonResponse({ ...EXPORT_BODY, filename })
      );
      const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
      const result = await client.exportQueue(true);
      assert.equal(result.ok, false, filename);
      assert.equal(result.error.code, "network_error");
    }
  });
});
