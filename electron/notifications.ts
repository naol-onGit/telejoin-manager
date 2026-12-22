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
  TelegramResult,
} from "./backend/backend-client";

export interface NotificationPayload {
  title: string;
  body: string;
}

export interface NotificationBackend {
  getQueue(): Promise<TelegramResult<QueueState>>;
  getSettings(): Promise<TelegramResult<AppSettings>>;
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
  private previous: QueueSnapshot | null = null;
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
      let queueResult: TelegramResult<QueueState>;
      let settingsResult: TelegramResult<AppSettings>;
      try {
        [queueResult, settingsResult] = await Promise.all([
          this.client.getQueue(),
          this.client.getSettings(),
        ]);
      } catch {
        return;
      }
      if (!queueResult.ok || !settingsResult.ok) {
        return;
      }

      const current = snapshotOf(queueResult.data);
      const previous = this.previous;
      this.previous = current;
      if (previous === null) {
        return;
      }

      const payloads = this.evaluate(previous, current, settingsResult.data);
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
