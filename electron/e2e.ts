/**
 * Unpackaged end-to-end scenario used by tests/electron-e2e.cjs.
 *
 * Electron main runs the scenario function below inside the real sandboxed
 * renderer after the renderer has loaded and the backend is ready. It drives
 * the same `window.telejoin` preload bridge and React UI a user would use.
 * The function is serialized with Function.prototype.toString, so it must not
 * reference any module-scope values.
 */

import type { WebContents } from "electron";

export interface E2eCheck {
  name: string;
  ok: boolean;
  detail?: string;
}

interface RendererScenarioResult {
  checks: E2eCheck[];
  error?: string;
}

async function rendererScenario(): Promise<RendererScenarioResult> {
  const checks: E2eCheck[] = [];
  const check = (name: string, ok: boolean, detail?: string): void => {
    checks.push({ name, ok: Boolean(ok), ...(detail ? { detail } : {}) });
  };
  const sleep = (ms: number): Promise<void> =>
    new Promise((resolve) => setTimeout(resolve, ms));
  const waitFor = async (
    predicate: () => boolean,
    timeoutMs = 20_000
  ): Promise<boolean> => {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      try {
        if (predicate()) {
          return true;
        }
      } catch {
        // Keep polling while React replaces nodes.
      }
      await sleep(100);
    }
    return false;
  };
  const text = (): string => document.body.innerText || "";
  const clickButton = (label: string): boolean => {
    const buttons = Array.from(document.querySelectorAll("button"));
    const button = buttons.find((item) => (item.textContent || "").trim() === label)
      ?? buttons.find((item) => (item.textContent || "").includes(label));
    if (!button) {
      return false;
    }
    button.click();
    return true;
  };

  try {
    const telejoin = (window as unknown as { telejoin?: Record<string, any> }).telejoin;
    const expectedNamespaces = [
      "accounts",
      "dashboard",
      "history",
      "links",
      "queue",
      "settings",
      "system",
      "telegram",
    ];
    check(
      "preload exposes only the expected namespaces",
      Boolean(telejoin) &&
        JSON.stringify(Object.keys(telejoin || {}).sort()) ===
          JSON.stringify([...expectedNamespaces].sort()),
      telejoin ? Object.keys(telejoin).sort().join(",") : "missing"
    );

    const scope = window as unknown as Record<string, unknown>;
    check(
      "renderer has no Node.js globals",
      scope.require === undefined &&
        scope.process === undefined &&
        scope.Buffer === undefined &&
        scope.module === undefined
    );
    check(
      "renderer exposes no filesystem or shell bridge",
      Boolean(telejoin) &&
        !("fs" in (telejoin || {})) &&
        !("shell" in (telejoin || {})) &&
        !("ipcRenderer" in (telejoin || {}))
    );

    const cspMeta = document.querySelector('meta[http-equiv="Content-Security-Policy"]');
    const csp = cspMeta ? cspMeta.getAttribute("content") || "" : "";
    check(
      "production CSP disables renderer network access",
      csp.includes("default-src 'self'") &&
        csp.includes("connect-src 'none'") &&
        csp.includes("object-src 'none'"),
      csp
    );

    let networkBlocked = false;
    try {
      await fetch("https://example.com/telejoin-e2e", {
        mode: "no-cors",
        signal: AbortSignal.timeout(1500),
      });
    } catch {
      networkBlocked = true;
    }
    check("renderer network request is blocked", networkBlocked);

    check(
      "dashboard rendered from live backend",
      await waitFor(
        () =>
          text().includes("Dashboard analytics") &&
          text().includes("Local service connected") &&
          !text().includes("Desktop bridge unavailable")
      )
    );

    if (!telejoin) {
      throw new Error("window.telejoin is unavailable");
    }

    const stateResult = await telejoin.system.getState();
    check(
      "system.getState returns a ready payload",
      Boolean(
        stateResult &&
          stateResult.backend &&
          stateResult.backend.phase === "ready" &&
          stateResult.backend.databaseStatus === "ok" &&
          stateResult.backend.schemaRevision === "0002_v2_account_ownership"
      )
    );

    const startUnconfirmed = await telejoin.queue.start(false);
    check(
      "queue start without confirmation is rejected",
      Boolean(startUnconfirmed && !startUnconfirmed.ok && startUnconfirmed.error.code === "confirmation_required")
    );
    const deleteUnconfirmed = await telejoin.settings.deleteAllLocalData(false);
    check(
      "delete-all-local-data without confirmation is rejected",
      Boolean(
        deleteUnconfirmed &&
          !deleteUnconfirmed.ok &&
          deleteUnconfirmed.error.code === "confirmation_required"
      )
    );
    const queueExportUnconfirmed = await telejoin.queue.exportCsv(false);
    check(
      "queue CSV export without confirmation is rejected",
      Boolean(
        queueExportUnconfirmed &&
          !queueExportUnconfirmed.ok &&
          queueExportUnconfirmed.error.code === "confirmation_required"
      )
    );
    const historyExportUnconfirmed = await telejoin.history.exportCsv({ confirmed: false });
    check(
      "history CSV export without confirmation is rejected",
      Boolean(
        historyExportUnconfirmed &&
          !historyExportUnconfirmed.ok &&
          historyExportUnconfirmed.error.code === "confirmation_required"
      )
    );

    const badSettings = await telejoin.settings.update({ theme: "light", extra: true });
    check(
      "settings update rejects unknown fields",
      Boolean(badSettings && !badSettings.ok && badSettings.error.code === "invalid_request")
    );
    const badHistory = await telejoin.history.list({ limit: 0 });
    check(
      "history list rejects invalid paging",
      Boolean(badHistory && !badHistory.ok && badHistory.error.code === "invalid_request")
    );
    const badRetry = await telejoin.queue.retryItem(0);
    check(
      "queue retry rejects invalid item IDs",
      Boolean(badRetry && !badRetry.ok && badRetry.error.code === "invalid_request")
    );
    const accountsList = await telejoin.accounts.list();
    check(
      "accounts.list returns isolated account records",
      Boolean(accountsList && accountsList.ok && Array.isArray(accountsList.data.accounts))
    );
    const accountStartUnconfirmed = await telejoin.queue.startAccount(1, false);
    check(
      "account queue start without confirmation is rejected",
      Boolean(
        accountStartUnconfirmed &&
          !accountStartUnconfirmed.ok &&
          accountStartUnconfirmed.error.code === "confirmation_required"
      )
    );
    const badBatch = await telejoin.queue.previewBatch(1, []);
    check(
      "batch preview rejects empty selections",
      Boolean(badBatch && !badBatch.ok && badBatch.error.code === "invalid_request")
    );
    const badLinkQuery = await telejoin.links.list(0);
    check(
      "link library rejects invalid account IDs",
      Boolean(badLinkQuery && !badLinkQuery.ok && badLinkQuery.error.code === "invalid_request")
    );
    const badCopy = await telejoin.links.copy(1, 0);
    check(
      "link copy rejects invalid link IDs",
      Boolean(badCopy && !badCopy.ok && badCopy.error.code === "invalid_request")
    );

    const settingsResult = await telejoin.settings.get();
    check(
      "settings.get returns complete settings",
      Boolean(
        settingsResult &&
          settingsResult.ok &&
          ["system", "dark", "light"].includes(settingsResult.data.theme) &&
          typeof settingsResult.data.notificationsEnabled === "boolean" &&
          typeof settingsResult.data.notifyOnComplete === "boolean" &&
          typeof settingsResult.data.notifyOnAttention === "boolean"
      )
    );
    const nextSettings = {
      theme: "light",
      notificationsEnabled: false,
      notifyOnComplete: false,
      notifyOnAttention: false,
    };
    const updatedSettings = await telejoin.settings.update(nextSettings);
    const rereadSettings = await telejoin.settings.get();
    check(
      "settings update round-trips through the backend",
      Boolean(
        updatedSettings &&
          updatedSettings.ok &&
          updatedSettings.data.theme === "light" &&
          updatedSettings.data.notificationsEnabled === false &&
          rereadSettings &&
          rereadSettings.ok &&
          rereadSettings.data.theme === "light" &&
          rereadSettings.data.notificationsEnabled === false
      )
    );

    const publicUsername = "telejoin_e2e_public";
    const publicLink = `https://t.me/${publicUsername}`;
    const inviteCode = "AbCdEf123456";
    const inviteLink = `https://t.me/+${inviteCode}`;
    const batch = `${publicLink}\n${inviteLink}`;

    const preview = await telejoin.queue.previewLinks(batch);
    check(
      "link preview validates public and private links",
      Boolean(
        preview &&
          preview.ok &&
          preview.data.summary.ready === 2 &&
          preview.data.entries.length === 2 &&
          preview.data.entries[1].kind === "private_invite"
      )
    );
    check(
      "link preview masks the private invite code",
      Boolean(preview && preview.ok && !JSON.stringify(preview.data).includes(inviteCode))
    );

    const added = await telejoin.queue.addLinks(batch);
    check(
      "queue.addLinks persists both links",
      Boolean(
        added &&
          added.ok &&
          added.data.summary.added === 2 &&
          added.data.queue.total === 2 &&
          added.data.queue.counts.pending === 2
      )
    );
    check(
      "queue add response masks the private invite code",
      Boolean(added && !JSON.stringify(added).includes(inviteCode))
    );

    const duplicate = await telejoin.queue.addLinks(inviteLink);
    check(
      "duplicate private invite is detected without exposing its code",
      Boolean(
        duplicate &&
          duplicate.ok &&
          duplicate.data.summary.added === 0 &&
          duplicate.data.summary.duplicateQueue === 1 &&
          !JSON.stringify(duplicate.data).includes(inviteCode)
      )
    );

    const startConfirmed = await telejoin.queue.start(true);
    check(
      "confirmed queue start without a Telegram account is rejected",
      Boolean(
        startConfirmed &&
          !startConfirmed.ok &&
          startConfirmed.error.code === "telegram_not_connected"
      )
    );

    const filteredHistory = await telejoin.history.list({
      limit: 10,
      eventType: "links_added",
    });
    check(
      "history filters by event type and hides invite codes",
      Boolean(
        filteredHistory &&
          filteredHistory.ok &&
          filteredHistory.data.events.length >= 1 &&
          filteredHistory.data.events.every(
            (event: { eventType: string }) => event.eventType === "links_added"
          ) &&
          !JSON.stringify(filteredHistory.data).includes(inviteCode)
      )
    );
    const searchHistory = await telejoin.history.list({ limit: 10, query: "link" });
    check(
      "history text search returns matching events",
      Boolean(
        searchHistory &&
          searchHistory.ok &&
          searchHistory.data.events.length >= 1 &&
          searchHistory.data.total >= 1
      )
    );

    const dashboard = await telejoin.dashboard.get();
    check(
      "dashboard analytics reflect queue and history state",
      Boolean(
        dashboard &&
          dashboard.ok &&
          dashboard.data.total === 2 &&
          dashboard.data.pending === 2 &&
          dashboard.data.historyTotal >= 1 &&
          Array.isArray(dashboard.data.recentEvents) &&
          dashboard.data.recentEvents.length > 0 &&
          !JSON.stringify(dashboard.data).includes(inviteCode)
      )
    );

    const queueState = await telejoin.queue.get();
    const publicItem =
      queueState &&
      queueState.ok &&
      queueState.data.items.find(
        (item: { publicUsername: string | null }) => item.publicUsername === publicUsername
      );
    const removed = publicItem ? await telejoin.queue.removeItem(publicItem.id) : null;
    check(
      "queue.removeItem removes a pending item",
      Boolean(removed && removed.ok && removed.data.total === 1)
    );
    const dashboardAfterRemove = await telejoin.dashboard.get();
    check(
      "dashboard analytics update after item removal",
      Boolean(
        dashboardAfterRemove &&
          dashboardAfterRemove.ok &&
          dashboardAfterRemove.data.total === 1 &&
          dashboardAfterRemove.data.pending === 1
      )
    );

    // Drive the actual React UI: open Settings, refresh (applies the saved
    // light theme), open History, and return to the dashboard.
    const openedSettings = clickButton("Settings");
    const settingsVisible = await waitFor(
      () => text().includes("Danger zone") && text().includes("Delete all local data")
    );
    check("sidebar navigates to Settings screen", openedSettings && settingsVisible);

    const refreshedSettings = clickButton("Refresh");
    const themeApplied = await waitFor(
      () => document.documentElement.dataset.theme === "light"
    );
    check("saved theme applies to the renderer", refreshedSettings && themeApplied);

    const openedHistory = clickButton("History");
    const historyVisible = await waitFor(() =>
      text().includes("Search, filter, export, and review local queue activity")
    );
    check("sidebar navigates to History screen", openedHistory && historyVisible);

    const openedDashboard = clickButton("Dashboard");
    const dashboardVisible = await waitFor(() => text().includes("Dashboard analytics"));
    check("sidebar navigates back to Dashboard", openedDashboard && dashboardVisible);
    check("no bridge error is shown", !text().includes("Desktop bridge unavailable"));

    return { checks };
  } catch (error) {
    return {
      checks,
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

export async function runRendererE2eScenario(
  contents: WebContents,
  timeoutMs = 90_000
): Promise<E2eCheck[]> {
  const scenarioPromise = contents.executeJavaScript(
    `(${rendererScenario.toString()})()`,
    true
  ) as Promise<unknown>;
  const timeoutPromise = new Promise<E2eCheck[]>((resolve) => {
    const timer = setTimeout(() => {
      resolve([{ name: "renderer scenario timeout", ok: false, detail: `${timeoutMs}ms` }]);
    }, timeoutMs);
    timer.unref?.();
  });

  try {
    const result = (await Promise.race([scenarioPromise, timeoutPromise])) as
      | RendererScenarioResult
      | undefined;
    if (!result || !Array.isArray(result.checks)) {
      return [
        {
          name: "renderer scenario returned a valid result",
          ok: false,
          detail: JSON.stringify(result ?? null).slice(0, 500),
        },
      ];
    }
    const checks = [...result.checks];
    if (result.error) {
      checks.push({
        name: "renderer scenario completed without an exception",
        ok: false,
        detail: result.error,
      });
    }
    return checks;
  } catch (error) {
    return [
      {
        name: "renderer scenario executed",
        ok: false,
        detail: error instanceof Error ? error.message : String(error),
      },
    ];
  }
}
