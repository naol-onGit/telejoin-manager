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
      collectedLinkId: null,
      batchNumber: null,
      batchPosition: null,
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
      accountId: null,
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

describe("BackendClient V2 credentials and accounts", () => {
  const ACCOUNT_BODY = {
    id: 4,
    account_kind: "telegram",
    connection_status: "connected",
    connected: true,
    read_only: false,
    telegram_user_id: 999,
    username: "alice",
    display_name: "Alice Example",
    phone_masked: "+14***23",
    connected_at: "2026-01-01T00:00:00Z",
    last_verified_at: null,
    removed_at: null,
  };
  const LEGACY_ACCOUNT_BODY = {
    ...ACCOUNT_BODY,
    id: 1,
    account_kind: "legacy_v1",
    connection_status: "disconnected",
    connected: false,
    read_only: true,
    username: null,
    display_name: "Legacy V1 data",
  };

  it("gets, saves, and deletes app-level credentials", async () => {
    const { calls, fetchImpl } = recordingFetch(() =>
      jsonResponse({ configured: true })
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const read = await client.getTelegramCredentials();
    const saved = await client.saveTelegramCredentials({ apiId: 12345, apiHash: "hash-value" });
    const deleted = await client.deleteTelegramCredentials();

    assert.deepEqual(
      calls.map((call) => [call.init.method, call.url]),
      [
        ["GET", "http://127.0.0.1:7777/api/v1/telegram/credentials"],
        ["PUT", "http://127.0.0.1:7777/api/v1/telegram/credentials"],
        ["DELETE", "http://127.0.0.1:7777/api/v1/telegram/credentials"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[1].init.body), {
      api_id: 12345,
      api_hash: "hash-value",
    });
    for (const result of [read, saved, deleted]) {
      assert.deepEqual(result, { ok: true, data: { configured: true } });
    }
  });

  it("rejects invalid credentials before making a request", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({ configured: true }));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    for (const input of [
      { apiId: 0, apiHash: "hash" },
      { apiId: 2_147_483_648, apiHash: "hash" },
      { apiId: 1.5, apiHash: "hash" },
      { apiId: 10, apiHash: "" },
      { apiId: 10, apiHash: "x".repeat(257) },
    ]) {
      const result = await client.saveTelegramCredentials(input);
      assert.equal(result.ok, false, JSON.stringify(input));
    }
    assert.equal(calls.length, 0);
  });

  it("lists accounts including the read-only legacy account", async () => {
    const { calls, fetchImpl } = recordingFetch(() =>
      jsonResponse({ accounts: [LEGACY_ACCOUNT_BODY, ACCOUNT_BODY] })
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const result = await client.listAccounts();

    assert.equal(calls[0].url, "http://127.0.0.1:7777/api/v1/accounts");
    assert.equal(result.ok, true);
    assert.equal(result.data.accounts.length, 2);
    assert.equal(result.data.accounts[0].accountKind, "legacy_v1");
    assert.equal(result.data.accounts[0].readOnly, true);
    assert.equal(result.data.accounts[1].id, 4);
    assert.equal(result.data.accounts[1].displayName, "Alice Example");
    assert.equal(result.data.accounts[1].connected, true);
  });

  it("runs account sign-in and account management calls", async () => {
    const responses = [
      jsonResponse({
        status: "code_sent",
        phone_masked: "+14***23",
        code_type: "app",
        timeout_seconds: 60,
        next_code_type: null,
        target_account_id: null,
      }),
      jsonResponse({ status: "password_required", account: null }),
      jsonResponse({ status: "connected", account: ACCOUNT_BODY }),
      jsonResponse({ status: "cancelled" }),
      jsonResponse({ account: ACCOUNT_BODY }),
      jsonResponse({ account: { ...ACCOUNT_BODY, connected: false, connection_status: "disconnected" } }),
      jsonResponse({ account: { ...ACCOUNT_BODY, removed_at: "2026-01-03T00:00:00Z" } }),
    ];
    let index = 0;
    const { calls, fetchImpl } = recordingFetch(() => responses[index++]);
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const started = await client.startAccountAuth({ phone: "+14155550123" });
    const password = await client.submitAccountCode("12345");
    const connected = await client.submitAccountPassword("two-step");
    const cancelled = await client.cancelAccountAuth();
    const verified = await client.verifyAccount(4);
    const disconnected = await client.disconnectAccount(4);
    const removed = await client.removeAccount(4);

    assert.deepEqual(
      calls.map((call) => [call.init.method, new URL(call.url).pathname]),
      [
        ["POST", "/api/v1/accounts/auth/start"],
        ["POST", "/api/v1/accounts/auth/verify-code"],
        ["POST", "/api/v1/accounts/auth/verify-password"],
        ["POST", "/api/v1/accounts/auth/cancel"],
        ["POST", "/api/v1/accounts/4/verify"],
        ["POST", "/api/v1/accounts/4/disconnect"],
        ["DELETE", "/api/v1/accounts/4"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[0].init.body), {
      phone: "+14155550123",
      account_id: null,
    });
    assert.deepEqual(JSON.parse(calls[1].init.body), { code: "12345" });
    assert.deepEqual(JSON.parse(calls[2].init.body), { password: "two-step" });
    assert.equal(started.ok && started.data.status, "code_sent");
    assert.equal(started.ok && started.data.phoneMasked, "+14***23");
    assert.equal(password.ok && password.data.status, "password_required");
    assert.equal(connected.ok && connected.data.status, "connected");
    assert.equal(connected.ok && connected.data.account.id, 4);
    assert.equal(cancelled.ok && cancelled.data.status, "cancelled");
    assert.equal(verified.ok && verified.data.connected, true);
    assert.equal(disconnected.ok && disconnected.data.connected, false);
    assert.equal(removed.ok && removed.data.removedAt, "2026-01-03T00:00:00Z");
  });

  it("validates account inputs before making a request", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({}));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const results = [
      await client.startAccountAuth({ phone: "" }),
      await client.startAccountAuth({ phone: "+14155550123", accountId: 0 }),
      await client.submitAccountCode(""),
      await client.submitAccountPassword("x".repeat(257)),
      await client.verifyAccount(0),
      await client.disconnectAccount(-1),
      await client.removeAccount(4.5),
    ];
    for (const result of results) {
      assert.equal(result.ok, false);
    }
    assert.equal(calls.length, 0);
  });
});

describe("BackendClient V2 collected links", () => {
  const LINK_BODY = {
    id: 11,
    account_id: 4,
    link_type: "private_invite",
    display: "https://t.me/+••••••••",
    public_username: null,
    normalized_url: "https://t.me/+secret",
    original_url: "https://t.me/+secret",
    community_id: null,
    community_name: null,
    community_username: null,
    access_requirement: "approval_required",
    status: "pending_validation",
    effective_status: "pending_validation",
    manual_override_status: null,
    manual_override_note: null,
    manual_override_at: null,
    last_validated_at: null,
    validation_evidence_code: null,
    validation_evidence_message: null,
    added_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    removed_at: null,
  };
  const REVIEW_ENTRY = {
    index: 1,
    status: "ready",
    link_id: null,
    link_type: "public_username",
    display: "t.me/community",
    raw_display: "https://t.me/community",
    public_username: "community",
    normalized_url: "https://t.me/community",
    error_code: null,
    error_message: null,
  };
  const EXTRACT_SUMMARY = {
    total: 1,
    ready: 1,
    duplicate_library: 0,
    duplicate_batch: 0,
    invalid: 0,
  };
  const ADD_SUMMARY = {
    total: 1,
    added: 1,
    duplicate_library: 0,
    duplicate_batch: 0,
    invalid: 0,
  };

  it("lists, extracts, adds, gets, validates, overrides, removes, and copies links", async () => {
    const responses = [
      jsonResponse({
        links: [LINK_BODY],
        total: 1,
        limit: 25,
        offset: 5,
        counts: { pending_validation: 1, invalid: 0 },
      }),
      jsonResponse({ entries: [REVIEW_ENTRY], summary: EXTRACT_SUMMARY }),
      jsonResponse({ entries: [{ ...REVIEW_ENTRY, status: "added", link_id: 11 }], summary: ADD_SUMMARY }),
      jsonResponse({ link: LINK_BODY }),
      jsonResponse({ link: { ...LINK_BODY, status: "active", effective_status: "active" } }),
      jsonResponse({ link: { ...LINK_BODY, manual_override_status: "joined" } }),
      jsonResponse({ link: { ...LINK_BODY, removed_at: "2026-01-04T00:00:00Z" } }),
      jsonResponse({ link_id: 11, link_type: "private_invite", url: "https://t.me/+secret" }),
    ];
    let index = 0;
    const { calls, fetchImpl } = recordingFetch(() => responses[index++]);
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const list = await client.listAccountLinks(4, {
      status: "pending_validation",
      accessRequirement: "approval_required",
      search: "community",
      includeRemoved: false,
      limit: 25,
      offset: 5,
    });
    const extracted = await client.extractAccountLinks(4, "https://t.me/community");
    const added = await client.addAccountLinks(4, "https://t.me/community");
    const got = await client.getAccountLink(4, 11);
    const validated = await client.validateAccountLink(4, 11);
    const overridden = await client.overrideAccountLink(4, 11, {
      status: "joined",
      note: "manual",
    });
    const removed = await client.removeAccountLink(4, 11);
    const copy = await client.resolveAccountLinkCopy(4, 11);

    assert.equal(
      calls[0].url,
      "http://127.0.0.1:7777/api/v1/accounts/4/links?include_removed=false&limit=25&offset=5&status=pending_validation&access_requirement=approval_required&search=community"
    );
    assert.equal(calls[0].init.method, "GET");
    assert.deepEqual(
      calls.slice(1).map((call) => [call.init.method, new URL(call.url).pathname]),
      [
        ["POST", "/api/v1/accounts/4/links/extract"],
        ["POST", "/api/v1/accounts/4/links"],
        ["GET", "/api/v1/accounts/4/links/11"],
        ["POST", "/api/v1/accounts/4/links/11/validate"],
        ["PUT", "/api/v1/accounts/4/links/11/override"],
        ["DELETE", "/api/v1/accounts/4/links/11"],
        ["POST", "/api/v1/accounts/4/links/11/copy"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[1].init.body), {
      text: "https://t.me/community",
    });
    assert.deepEqual(JSON.parse(calls[2].init.body), {
      text: "https://t.me/community",
    });
    assert.deepEqual(JSON.parse(calls[5].init.body), {
      status: "joined",
      note: "manual",
    });
    assert.equal(list.ok && list.data.total, 1);
    assert.equal(list.ok && list.data.links[0].effectiveStatus, "pending_validation");
    assert.equal(extracted.ok && extracted.data.summary.ready, 1);
    assert.equal(added.ok && added.data.summary.added, 1);
    assert.equal(got.ok && got.data.accountId, 4);
    assert.equal(validated.ok && validated.data.effectiveStatus, "active");
    assert.equal(overridden.ok && overridden.data.manualOverrideStatus, "joined");
    assert.equal(removed.ok && removed.data.removedAt, "2026-01-04T00:00:00Z");
    assert.deepEqual(copy, {
      ok: true,
      data: { linkId: 11, linkType: "private_invite", url: "https://t.me/+secret" },
    });
  });

  it("accepts a null override to clear manual status", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({ link: LINK_BODY }));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const result = await client.overrideAccountLink(4, 11, { status: null, note: null });
    assert.equal(result.ok, true);
    assert.deepEqual(JSON.parse(calls[0].init.body), { status: null, note: null });
  });

  it("rejects invalid link ids, queries, text, and overrides before fetching", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({}));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const results = [
      await client.listAccountLinks(0),
      await client.listAccountLinks(4, { limit: 0 }),
      await client.listAccountLinks(4, { limit: 501 }),
      await client.listAccountLinks(4, { offset: -1 }),
      await client.listAccountLinks(4, { accessRequirement: "maybe" }),
      await client.listAccountLinks(4, { search: "x".repeat(121) }),
      await client.extractAccountLinks(4, ""),
      await client.addAccountLinks(4, "x".repeat(120_001)),
      await client.getAccountLink(4, 0),
      await client.validateAccountLink(0, 11),
      await client.overrideAccountLink(4, 11, { status: "bogus" }),
      await client.overrideAccountLink(4, 11, { status: null, note: "x".repeat(501) }),
      await client.removeAccountLink(4, -1),
      await client.resolveAccountLinkCopy(4, 1.5),
    ];
    for (const result of results) {
      assert.equal(result.ok, false);
    }
    assert.equal(calls.length, 0);
  });

  it("rejects malformed link copy and list payloads", async () => {
    for (const body of [
      { link_id: 11, link_type: "private_invite" },
      { link_id: 11, link_type: "private_invite", url: 7 },
      { link_id: 11, link_type: "bogus", url: "https://t.me/+x" },
    ]) {
      const { fetchImpl } = recordingFetch(() => jsonResponse(body));
      const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
      const result = await client.resolveAccountLinkCopy(4, 11);
      assert.equal(result.ok, false, JSON.stringify(body));
      assert.equal(result.error.code, "network_error");
    }
    const malformedList = recordingFetch(() => jsonResponse({ links: [], total: 0, limit: 10, offset: 0, counts: { active: "1" } }));
    const client = new BackendClient({
      port: 7777,
      token: TOKEN,
      fetchImpl: malformedList.fetchImpl,
    });
    const result = await client.listAccountLinks(4);
    assert.equal(result.ok, false);
  });
});

describe("BackendClient V2 account queue, batch, history, and dashboard", () => {
  const ACCOUNT_QUEUE_ITEM = {
    id: 7,
    queue_id: 3,
    position: 1,
    link_type: "public_username",
    display: "t.me/community",
    public_username: "community",
    normalized_url: "https://t.me/community",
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
    collected_link_id: 11,
    batch_number: 2,
    batch_position: 1,
  };
  const COUNTS = {
    pending: 1,
    processing: 0,
    joined: 0,
    already_joined: 0,
    approval_required: 0,
    invalid: 0,
    expired: 0,
    failed: 0,
    rate_limited: 0,
  };
  const ACCOUNT_QUEUE_STATE = {
    queue: {
      id: 3,
      name: "Account queue",
      status: "idle",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
      started_at: null,
      paused_at: null,
      stopped_at: null,
      completed_at: null,
      account_id: 4,
    },
    items: [ACCOUNT_QUEUE_ITEM],
    counts: COUNTS,
    total: 1,
  };
  const BATCH_SUMMARY = {
    total: 2,
    eligible: 1,
    added: 1,
    approval_required: 1,
    already_member: 0,
    invalid: 0,
    expired: 0,
    unavailable: 0,
    needs_validation: 0,
    duplicate_batch: 0,
    duplicate_queue: 0,
    missing: 0,
    already_queued: 0,
  };
  const BATCH_ENTRIES = [
    {
      link_id: 11,
      display: "t.me/community",
      link_type: "public_username",
      status: "active",
      effective_status: "active",
      access_requirement: "direct",
      outcome: "eligible",
      eligible: true,
      requires_approval: false,
      needs_validation: false,
      added: false,
    },
    {
      link_id: 12,
      display: "https://t.me/+••••••••",
      link_type: "private_invite",
      status: "active",
      effective_status: "active",
      access_requirement: "approval_required",
      outcome: "approval_required",
      eligible: true,
      requires_approval: true,
      needs_validation: false,
      added: false,
    },
  ];

  it("previews and adds queue batches with link ids", async () => {
    const { calls, fetchImpl } = recordingFetch((url) =>
      url.endsWith("/batch")
        ? jsonResponse({
            entries: BATCH_ENTRIES.map((entry) => ({ ...entry, added: true })),
            summary: BATCH_SUMMARY,
            queue: ACCOUNT_QUEUE_STATE,
          })
        : jsonResponse({ entries: BATCH_ENTRIES, summary: BATCH_SUMMARY })
    );
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const preview = await client.previewAccountQueueBatch(4, [11, 12]);
    const added = await client.addAccountQueueBatch(4, [11, 12]);

    assert.deepEqual(
      calls.map((call) => [call.init.method, new URL(call.url).pathname]),
      [
        ["POST", "/api/v1/accounts/4/queue/batch/preview"],
        ["POST", "/api/v1/accounts/4/queue/batch"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[0].init.body), { link_ids: [11, 12] });
    assert.deepEqual(JSON.parse(calls[1].init.body), { link_ids: [11, 12] });
    assert.equal(preview.ok && preview.data.summary.eligible, 1);
    assert.equal(preview.ok && preview.data.entries[1].outcome, "approval_required");
    assert.equal(added.ok && added.data.queue.queue.accountId, 4);
    assert.equal(added.ok && added.data.queue.items[0].collectedLinkId, 11);
    assert.equal(added.ok && added.data.queue.items[0].batchNumber, 2);
    assert.equal(added.ok && added.data.queue.queue.status, "idle");
  });

  it("runs account-scoped queue lifecycle and export calls", async () => {
    const responses = [
      jsonResponse(ACCOUNT_QUEUE_STATE),
      jsonResponse({ ...ACCOUNT_QUEUE_STATE, queue: { ...ACCOUNT_QUEUE_STATE.queue, status: "running" } }),
      jsonResponse({ ...ACCOUNT_QUEUE_STATE, queue: { ...ACCOUNT_QUEUE_STATE.queue, status: "paused" } }),
      jsonResponse({ ...ACCOUNT_QUEUE_STATE, queue: { ...ACCOUNT_QUEUE_STATE.queue, status: "running" } }),
      jsonResponse({ ...ACCOUNT_QUEUE_STATE, queue: { ...ACCOUNT_QUEUE_STATE.queue, status: "stopped" } }),
      jsonResponse(ACCOUNT_QUEUE_STATE),
      jsonResponse(ACCOUNT_QUEUE_STATE),
      jsonResponse({ removed: 1, state: ACCOUNT_QUEUE_STATE }),
      jsonResponse({
        filename: "telejoin-account-4-queue-20260101-120000.csv",
        content: "position,status\r\n1,joined\r\n",
        row_count: 1,
        truncated: false,
        includes_plaintext_invites: true,
      }),
    ];
    let index = 0;
    const { calls, fetchImpl } = recordingFetch(() => responses[index++]);
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const state = await client.getAccountQueue(4);
    const started = await client.startAccountQueue(4, true);
    const paused = await client.pauseAccountQueue(4);
    const resumed = await client.resumeAccountQueue(4);
    const stopped = await client.stopAccountQueue(4);
    const retried = await client.retryAccountQueueItem(4, 7);
    const removed = await client.removeAccountQueueItem(4, 7);
    const cleared = await client.clearAccountCompleted(4);
    const exported = await client.exportAccountQueue(4, true);

    assert.deepEqual(
      calls.map((call) => [call.init.method, new URL(call.url).pathname]),
      [
        ["GET", "/api/v1/accounts/4/queue"],
        ["POST", "/api/v1/accounts/4/queue/start"],
        ["POST", "/api/v1/accounts/4/queue/pause"],
        ["POST", "/api/v1/accounts/4/queue/resume"],
        ["POST", "/api/v1/accounts/4/queue/stop"],
        ["POST", "/api/v1/accounts/4/queue/items/7/retry"],
        ["DELETE", "/api/v1/accounts/4/queue/items/7"],
        ["POST", "/api/v1/accounts/4/queue/clear-completed"],
        ["POST", "/api/v1/accounts/4/queue/export"],
      ]
    );
    assert.deepEqual(JSON.parse(calls[1].init.body), { confirmed: true });
    assert.deepEqual(JSON.parse(calls[8].init.body), { confirmed: true });
    assert.equal(state.ok && state.data.queue.accountId, 4);
    assert.equal(started.ok && started.data.queue.status, "running");
    assert.equal(paused.ok && paused.data.queue.status, "paused");
    assert.equal(resumed.ok && resumed.data.queue.status, "running");
    assert.equal(stopped.ok && stopped.data.queue.status, "stopped");
    assert.equal(retried.ok && retried.data.items[0].status, "pending");
    assert.equal(removed.ok && removed.data.items[0].id, 7);
    assert.equal(cleared.ok && cleared.data.removed, 1);
    assert.equal(exported.ok && exported.data.rowCount, 1);
  });

  it("rejects invalid batch selections and account ids before fetching", async () => {
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({}));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const results = [
      await client.previewAccountQueueBatch(4, []),
      await client.addAccountQueueBatch(4, [0]),
      await client.addAccountQueueBatch(4, Array.from({ length: 5001 }, (_, index) => index + 1)),
      await client.previewAccountQueueBatch(4, ["11"]),
      await client.getAccountQueue(0),
      await client.startAccountQueue(0, true),
      await client.pauseAccountQueue(-1),
      await client.resumeAccountQueue(1.5),
      await client.stopAccountQueue(0),
      await client.retryAccountQueueItem(4, 0),
      await client.removeAccountQueueItem(0, 7),
      await client.clearAccountCompleted(0),
      await client.exportAccountQueue(0, true),
    ];
    for (const result of results) {
      assert.equal(result.ok, false);
    }
    assert.equal(calls.length, 0);
  });

  it("lists and exports account history and gets account dashboard", async () => {
    const EVENT = {
      id: 21,
      event_type: "queue_batch_added",
      queue_id: 3,
      queue_item_id: null,
      account_id: 4,
      message: "Added 1 link from collected links.",
      details: { added: 1 },
      created_at: "2026-01-01T00:00:00Z",
    };
    const responses = [
      jsonResponse({ events: [EVENT], total: 1, limit: 10, offset: 0 }),
      jsonResponse({
        queue: ACCOUNT_QUEUE_STATE.queue,
        counts: COUNTS,
        total: 1,
        finished: 0,
        successful: 0,
        success_rate: null,
        needs_attention: 0,
        pending: 1,
        processed_last_7_days: 0,
        joined_last_7_days: 0,
        history_total: 1,
        events_last_7_days: 1,
        last_activity_at: "2026-01-01T00:00:00Z",
        recent_events: [EVENT],
      }),
      jsonResponse({
        filename: "telejoin-account-4-history-20260101-120000.csv",
        content: "id,event_type\r\n21,queue_batch_added\r\n",
        row_count: 1,
        truncated: false,
        includes_plaintext_invites: false,
      }),
    ];
    let index = 0;
    const { calls, fetchImpl } = recordingFetch(() => responses[index++]);
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });

    const history = await client.listAccountHistory(4, {
      limit: 10,
      offset: 2,
      query: "alpha",
      eventType: "queue_batch_added",
    });
    const dashboard = await client.getAccountDashboard(4);
    const exported = await client.exportAccountHistory(4, {
      query: "alpha",
      eventType: "queue_batch_added",
    });

    assert.equal(
      calls[0].url,
      "http://127.0.0.1:7777/api/v1/accounts/4/history?limit=10&offset=2&query=alpha&event_type=queue_batch_added"
    );
    assert.equal(calls[1].url, "http://127.0.0.1:7777/api/v1/accounts/4/dashboard");
    assert.equal(calls[2].url, "http://127.0.0.1:7777/api/v1/accounts/4/history/export");
    assert.equal(calls[2].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[2].init.body), {
      confirmed: true,
      query: "alpha",
      event_type: "queue_batch_added",
    });
    assert.equal(history.ok && history.data.events[0].accountId, 4);
    assert.equal(dashboard.ok && dashboard.data.recentEvents[0].accountId, 4);
    assert.equal(dashboard.ok && dashboard.data.queue.accountId, 4);
    assert.equal(exported.ok && exported.data.rowCount, 1);
  });

  it("rejects malformed batch payloads and invalid account history inputs", async () => {
    for (const body of [
      { entries: [{ ...BATCH_ENTRIES[0], outcome: "maybe" }], summary: BATCH_SUMMARY },
      { entries: BATCH_ENTRIES, summary: { ...BATCH_SUMMARY, eligible: "1" } },
      { entries: "nope", summary: BATCH_SUMMARY },
    ]) {
      const { fetchImpl } = recordingFetch(() => jsonResponse(body));
      const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
      const result = await client.previewAccountQueueBatch(4, [11]);
      assert.equal(result.ok, false, JSON.stringify(body));
    }
    const { calls, fetchImpl } = recordingFetch(() => jsonResponse({}));
    const client = new BackendClient({ port: 7777, token: TOKEN, fetchImpl });
    const results = [
      await client.listAccountHistory(4, { limit: 0 }),
      await client.listAccountHistory(4, { limit: 201 }),
      await client.listAccountHistory(4, { offset: -1 }),
      await client.listAccountHistory(4, { query: "x".repeat(121) }),
      await client.listAccountHistory(4, { eventType: "x".repeat(65) }),
      await client.getAccountDashboard(0),
      await client.exportAccountHistory(4, { query: "x".repeat(121) }),
      await client.exportAccountHistory(4, { eventType: "x".repeat(65) }),
    ];
    for (const result of results) {
      assert.equal(result.ok, false);
    }
    assert.equal(calls.length, 0);
  });
});
