"use strict";

const assert = require("node:assert/strict");
const { describe, it } = require("node:test");

const { QueueNotificationWatcher } = require("../dist-electron/notifications.js");

const SETTINGS = {
  theme: "system",
  notificationsEnabled: true,
  notifyOnComplete: true,
  notifyOnAttention: true,
};

function item(overrides = {}) {
  return {
    id: 1,
    queueId: 1,
    position: 1,
    linkType: "public_username",
    display: "t.me/alpha_group",
    publicUsername: "alpha_group",
    normalizedUrl: "https://t.me/alpha_group",
    communityId: null,
    communityUsername: null,
    communityTitle: null,
    status: "processing",
    errorCode: null,
    errorMessage: null,
    retryAt: null,
    attemptCount: 1,
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
    processedAt: null,
    ...overrides,
  };
}

function queueState({ status = "running", items = [] } = {}) {
  const counts = {
    pending: 0,
    processing: 0,
    joined: 0,
    already_joined: 0,
    approval_required: 0,
    invalid: 0,
    expired: 0,
    failed: 0,
    rate_limited: 0,
  };
  for (const entry of items) {
    counts[entry.status] = (counts[entry.status] ?? 0) + 1;
  }
  return {
    queue: {
      id: 1,
      name: "Join queue",
      status,
      createdAt: "2026-01-01T00:00:00Z",
      updatedAt: "2026-01-01T00:00:00Z",
      startedAt: null,
      pausedAt: null,
      stoppedAt: null,
      completedAt: null,
    },
    items,
    counts,
    total: items.length,
  };
}

function makeWatcher(states, settings = SETTINGS) {
  let current = states[0];
  const notifications = [];
  const watcher = new QueueNotificationWatcher({
    client: {
      getQueue: async () => ({ ok: true, data: current }),
      getSettings: async () => ({ ok: true, data: settings }),
    },
    notify: (payload) => notifications.push(payload),
  });
  return {
    watcher,
    notifications,
    setState(next) {
      current = next;
    },
  };
}

describe("QueueNotificationWatcher", () => {
  it("does not notify on the initial snapshot and notifies when the queue completes", async () => {
    const harness = makeWatcher([queueState({ status: "running", items: [item()] })]);

    await harness.watcher.poll();
    assert.deepEqual(harness.notifications, []);

    harness.setState(queueState({ status: "completed", items: [item({ status: "joined" })] }));
    await harness.watcher.poll();

    assert.equal(harness.notifications.length, 1);
    assert.equal(harness.notifications[0].title, "Queue completed");
    assert.match(harness.notifications[0].body, /1 joined/);
  });

  it("notifies once for attention statuses and again on a new rate-limit wait", async () => {
    const harness = makeWatcher([queueState({ status: "running", items: [item()] })]);

    await harness.watcher.poll();
    harness.setState(
      queueState({
        status: "running",
        items: [
          item({
            status: "rate_limited",
            retryAt: "2026-01-01T00:05:00Z",
            attemptCount: 1,
          }),
        ],
      })
    );
    await harness.watcher.poll();
    assert.equal(harness.notifications.length, 1);
    assert.equal(harness.notifications[0].title, "Rate limited by Telegram");
    assert.match(harness.notifications[0].body, /wait before retrying/);

    // Same status and retry time does not duplicate the notification.
    await harness.watcher.poll();
    assert.equal(harness.notifications.length, 1);

    harness.setState(
      queueState({
        status: "running",
        items: [
          item({
            status: "rate_limited",
            retryAt: "2026-01-01T00:10:00Z",
            attemptCount: 2,
          }),
        ],
      })
    );
    await harness.watcher.poll();
    assert.equal(harness.notifications.length, 2);
  });

  it("reports failed items using safe display labels and never private invite hashes", async () => {
    const harness = makeWatcher([
      queueState({
        status: "running",
        items: [
          item({
            linkType: "private_invite",
            display: "t.me/+••••3456",
            publicUsername: null,
            normalizedUrl: null,
          }),
        ],
      }),
    ]);
    await harness.watcher.poll();

    harness.setState(
      queueState({
        status: "running",
        items: [
          item({
            linkType: "private_invite",
            display: "t.me/+••••3456",
            publicUsername: null,
            normalizedUrl: null,
            status: "failed",
            errorCode: "join_failed",
            errorMessage: "Telegram could not complete the join.",
          }),
        ],
      })
    );
    await harness.watcher.poll();

    assert.equal(harness.notifications.length, 1);
    assert.equal(harness.notifications[0].title, "Join failed");
    assert.match(harness.notifications[0].body, /t\.me\/\+••••3456/);
    assert.doesNotMatch(JSON.stringify(harness.notifications), /PrivateInvite/);
  });

  it("notifies when a running queue becomes paused", async () => {
    const harness = makeWatcher([queueState({ status: "running", items: [item({ status: "pending" })] })]);
    await harness.watcher.poll();

    harness.setState(queueState({ status: "paused", items: [item({ status: "pending" })] }));
    await harness.watcher.poll();

    assert.equal(harness.notifications.length, 1);
    assert.equal(harness.notifications[0].title, "Queue paused");
  });

  it("respects notification preference toggles", async () => {
    const disabled = makeWatcher(
      [queueState({ status: "running", items: [item()] })],
      { ...SETTINGS, notificationsEnabled: false }
    );
    await disabled.watcher.poll();
    disabled.setState(
      queueState({
        status: "completed",
        items: [item({ status: "failed", errorMessage: "x" })],
      })
    );
    await disabled.watcher.poll();
    assert.deepEqual(disabled.notifications, []);

    const completeOnly = makeWatcher(
      [queueState({ status: "running", items: [item()] })],
      { ...SETTINGS, notifyOnAttention: false }
    );
    await completeOnly.watcher.poll();
    completeOnly.setState(
      queueState({
        status: "completed",
        items: [item({ status: "failed", errorMessage: "x" })],
      })
    );
    await completeOnly.watcher.poll();
    assert.deepEqual(
      completeOnly.notifications.map((payload) => payload.title),
      ["Queue completed"]
    );
  });

  it("watches every active Telegram account queue independently", async () => {
    const states = new Map([
      [1, queueState({ status: "running", items: [item()] })],
      [2, queueState({ status: "running", items: [item({ id: 2, queueId: 2 })] })],
    ]);
    const notifications = [];
    let legacyCalls = 0;
    const watcher = new QueueNotificationWatcher({
      client: {
        getQueue: async () => {
          legacyCalls += 1;
          return { ok: true, data: states.get(1) };
        },
        getSettings: async () => ({ ok: true, data: SETTINGS }),
        listAccounts: async () => ({
          ok: true,
          data: {
            accounts: [
              {
                id: 1,
                accountKind: "telegram",
                connectionStatus: "connected",
                connected: true,
                readOnly: false,
                telegramUserId: 10,
                username: "one",
                displayName: "One",
                phoneMasked: "+1***1",
                connectedAt: null,
                lastVerifiedAt: null,
                removedAt: null,
              },
              {
                id: 2,
                accountKind: "telegram",
                connectionStatus: "connected",
                connected: true,
                readOnly: false,
                telegramUserId: 20,
                username: "two",
                displayName: "Two",
                phoneMasked: "+2***2",
                connectedAt: null,
                lastVerifiedAt: null,
                removedAt: null,
              },
            ],
          },
        }),
        getAccountQueue: async (accountId) => ({ ok: true, data: states.get(accountId) }),
      },
      notify: (payload) => notifications.push(payload),
    });

    await watcher.poll();
    assert.deepEqual(notifications, []);

    states.set(
      2,
      queueState({ status: "completed", items: [item({ id: 2, queueId: 2, status: "joined" })] })
    );
    await watcher.poll();

    assert.equal(legacyCalls, 0);
    assert.equal(notifications.length, 1);
    assert.equal(notifications[0].title, "Queue completed");
    assert.match(notifications[0].body, /1 joined/);
  });

  it("ignores backend errors without throwing", async () => {
    const notifications = [];
    const watcher = new QueueNotificationWatcher({
      client: {
        getQueue: async () => ({
          ok: false,
          error: { code: "network_error", message: "down", hint: "", retryAfter: null, status: 0 },
        }),
        getSettings: async () => ({ ok: true, data: SETTINGS }),
      },
      notify: (payload) => notifications.push(payload),
    });
    await watcher.poll();
    assert.deepEqual(notifications, []);
  });
});
