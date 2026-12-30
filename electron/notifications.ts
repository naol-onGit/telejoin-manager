/**
 * Queue event watcher for native Windows notifications.
 *
 * Electron main polls the authenticated local backend and compares queue
 * snapshots. Notifications are emitted only for transitions observed while the
 * app is running, respect the saved notification settings, and use safe display
 * labels (masked for private invites) so invite secrets never reach the OS
 * notification center.
 */

import type {
  AppSettings,
  QueueItemStatus,
  QueueState,
  QueueStatus,
  TelegramAccountsResponse,
  TelegramResult,
} from "./backend/backend-client";

export interface NotificationPayload {
  title: string;
  body: string;
}

export interface NotificationBackend {
  getQueue(): Promise<TelegramResult<QueueState>>;
  getSettings(): Promise<TelegramResult<AppSettings>>;
  listAccounts?(): Promise<TelegramResult<TelegramAccountsResponse>>;
  getAccountQueue?(accountId: number): Promise<TelegramResult<QueueState>>;
}

export interface QueueNotificationWatcherOptions {
  client: NotificationBackend;
  notify: (payload: NotificationPayload) => void;
  intervalMs?: number;
  log?: (message: string) => void;
}

interface ItemSnapshot {
  status: QueueItemStatus;
  retryAt: string | null;
  display: string;
  communityTitle: string | null;
  errorMessage: string | null;
}

interface QueueSnapshot {
  queueStatus: QueueStatus | null;
  counts: QueueState["counts"];
  items: Map<number, ItemSnapshot>;
}

const ATTENTION_TITLES: Partial<Record<QueueItemStatus, string>> = {
  failed: "Join failed",
  rate_limited: "Rate limited by Telegram",
  invalid: "Invitation invalid",
  expired: "Invitation expired",
  approval_required: "Approval required",
};

function itemLabel(item: ItemSnapshot): string {
  return item.communityTitle?.trim() || item.display;
}

function truncate(text: string, limit = 180): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

function snapshotOf(state: QueueState): QueueSnapshot {
  const items = new Map<number, ItemSnapshot>();
  for (const item of state.items) {
    items.set(item.id, {
      status: item.status,
      retryAt: item.retryAt,
      display: item.display,
      communityTitle: item.communityTitle,
      errorMessage: item.errorMessage,
    });
  }
  return {
    queueStatus: state.queue?.status ?? null,
    counts: state.counts,
    items,
  };
}

function attentionBody(item: ItemSnapshot): string {
  switch (item.status) {
    case "rate_limited":
      return `${truncate(itemLabel(item))}: Telegram asked to wait before retrying.`;
    case "approval_required":
      return `${truncate(itemLabel(item))}: a join request was sent and needs administrator approval.`;
    case "failed":
      return `${truncate(itemLabel(item))}: ${truncate(
        item.errorMessage ?? "Telegram could not complete the join."
      )}`;
    case "invalid":
    case "expired":
      return `${truncate(itemLabel(item))}: ${truncate(
        item.errorMessage ?? "The invitation link is no longer usable."
      )}`;
    default:
      return truncate(itemLabel(item));
  }
}

export class QueueNotificationWatcher {
  private readonly client: NotificationBackend;
  private readonly notifySink: (payload: NotificationPayload) => void;
  private readonly intervalMs: number;
  private readonly log: (message: string) => void;
  private timer: NodeJS.Timeout | null = null;
  private previous: Map<string, QueueSnapshot> | null = null;
  private polling = false;
  private stopped = false;

  constructor(options: QueueNotificationWatcherOptions) {
    this.client = options.client;
    this.notifySink = options.notify;
    this.intervalMs = options.intervalMs ?? 2500;
    this.log = options.log ?? (() => undefined);
  }

  start(): void {
    if (this.timer || this.stopped) {
      return;
    }
    void this.poll();
    this.timer = setInterval(() => {
      void this.poll();
    }, this.intervalMs);
    this.timer.unref?.();
  }

  stop(): void {
    this.stopped = true;
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  async poll(): Promise<void> {
    if (this.polling || this.stopped) {
      return;
    }
    this.polling = true;
    try {
      const snapshotSet = await this.readSnapshots();
      if (snapshotSet === null) {
        return;
      }

      const previousByScope = this.previous;
      this.previous = snapshotSet.snapshots;
      if (previousByScope === null) {
        return;
      }

      const payloads: NotificationPayload[] = [];
      for (const [scope, current] of snapshotSet.snapshots) {
        const previous = previousByScope.get(scope);
        if (!previous) {
          continue;
        }
        payloads.push(...this.evaluate(previous, current, snapshotSet.settings));
      }
      for (const payload of payloads) {
        try {
          this.notifySink(payload);
        } catch {
          this.log("Native notification could not be shown");
        }
      }
    } finally {
      this.polling = false;
    }
  }

  /**
   * Snapshots every active Telegram account's queue when the client exposes
   * account APIs (V2), falling back to the V1-compatible queue endpoint for
   * legacy data or test doubles.
   */
  private async readSnapshots(): Promise<{
    snapshots: Map<string, QueueSnapshot>;
    settings: AppSettings;
  } | null> {
    try {
      const settingsResult = await this.client.getSettings();
      if (!settingsResult.ok) {
        return null;
      }
      const scopes = new Map<string, QueueSnapshot>();
      const supportsAccounts =
        typeof this.client.listAccounts === "function" &&
        typeof this.client.getAccountQueue === "function";
      if (supportsAccounts) {
        const accountsResult = await this.client.listAccounts!();
        if (!accountsResult.ok) {
          return null;
        }
        const accounts = accountsResult.data.accounts.filter(
          (account) => account.accountKind === "telegram" && account.removedAt === null
        );
        if (accounts.length > 0) {
          const queueResults = await Promise.all(
            accounts.map((account) => this.client.getAccountQueue!(account.id))
          );
          accounts.forEach((account, index) => {
            const result = queueResults[index];
            if (result.ok) {
              scopes.set(`account:${account.id}`, snapshotOf(result.data));
            }
          });
        } else {
          const queueResult = await this.client.getQueue();
          if (!queueResult.ok) {
            return null;
          }
          scopes.set("legacy", snapshotOf(queueResult.data));
        }
      } else {
        const queueResult = await this.client.getQueue();
        if (!queueResult.ok) {
          return null;
        }
        scopes.set("default", snapshotOf(queueResult.data));
      }
      return { snapshots: scopes, settings: settingsResult.data };
    } catch {
      return null;
    }
  }

  private evaluate(
    previous: QueueSnapshot,
    current: QueueSnapshot,
    settings: AppSettings
  ): NotificationPayload[] {
    if (!settings.notificationsEnabled) {
      return [];
    }
    const payloads: NotificationPayload[] = [];

    if (settings.notifyOnAttention) {
      if (
        current.queueStatus === "paused" &&
        previous.queueStatus === "running"
      ) {
        payloads.push({
          title: "Queue paused",
          body: "The queue paused before all links were processed. Open TeleJoin Manager to review it.",
        });
      }

      for (const [itemId, item] of current.items) {
        const old = previous.items.get(itemId);
        if (!old) {
          continue;
        }
        const becameRateLimitedAgain =
          item.status === "rate_limited" &&
          old.status === "rate_limited" &&
          old.retryAt !== item.retryAt;
        if (old.status === item.status && !becameRateLimitedAgain) {
          continue;
        }
        const title = ATTENTION_TITLES[item.status];
        if (!title) {
          continue;
        }
        payloads.push({ title, body: attentionBody(item) });
      }
    }

    if (
      settings.notifyOnComplete &&
      current.queueStatus === "completed" &&
      previous.queueStatus !== "completed"
    ) {
      const joined = current.counts.joined;
      const already = current.counts.already_joined;
      const attention = current.counts.failed + current.counts.rate_limited;
      const parts = [
        `${joined} joined`,
        `${already} already joined`,
      ];
      if (attention > 0) {
        parts.push(`${attention} need attention`);
      }
      payloads.push({
        title: "Queue completed",
        body: `TeleJoin Manager finished the queue: ${parts.join(", ")}.`,
      });
    }

    return payloads;
  }
}
