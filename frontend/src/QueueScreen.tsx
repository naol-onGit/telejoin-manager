import { useState } from "react";
import {
  CircleCheck,
  FileDown,
  ListOrdered,
  LoaderCircle,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Square,
  Trash2,
  TriangleAlert,
  UserRound,
} from "lucide-react";

import type {
  BackendActionError,
  BackendResult,
  ClearCompletedResult,
  QueueItem,
  QueueItemStatus,
  QueueState,
  QueueStatus,
  SavedExport,
  TeleJoinQueueApi,
} from "./types/telejoin";
import {
  ErrorAlert,
  NoticeAlert,
  ScreenHeader,
  describeError,
  formatTimestamp,
} from "./ui";

const QUEUE_STATUS_META: Record<
  QueueStatus,
  { label: string; className: string; dot: string }
> = {
  idle: {
    label: "Idle",
    className: "border-slate-700 bg-slate-900/70 text-slate-300",
    dot: "bg-slate-400",
  },
  running: {
    label: "Running",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  paused: {
    label: "Paused",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-300",
    dot: "bg-amber-400",
  },
  stopped: {
    label: "Stopped",
    className: "border-slate-700 bg-slate-900/70 text-slate-300",
    dot: "bg-slate-500",
  },
  completed: {
    label: "Completed",
    className: "border-sky-500/30 bg-sky-500/10 text-sky-300",
    dot: "bg-sky-400",
  },
};

const ITEM_STATUS_META: Record<QueueItemStatus, { label: string; className: string }> = {
  pending: {
    label: "Pending",
    className: "border-slate-700 bg-slate-900/70 text-slate-300",
  },
  processing: {
    label: "Processing",
    className: "border-sky-500/30 bg-sky-500/10 text-sky-200",
  },
  joined: {
    label: "Joined",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
  },
  already_joined: {
    label: "Already joined",
    className: "border-teal-500/30 bg-teal-500/10 text-teal-200",
  },
  approval_required: {
    label: "Approval required",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
  invalid: {
    label: "Invalid",
    className: "border-rose-500/30 bg-rose-500/10 text-rose-200",
  },
  expired: {
    label: "Expired",
    className: "border-orange-500/30 bg-orange-500/10 text-orange-200",
  },
  failed: {
    label: "Failed",
    className: "border-rose-500/30 bg-rose-500/10 text-rose-200",
  },
  rate_limited: {
    label: "Rate limited",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
};

const COUNT_TILES: Array<{ status: QueueItemStatus; tileClass: string }> = [
  { status: "pending", tileClass: "text-slate-200" },
  { status: "processing", tileClass: "text-sky-200" },
  { status: "joined", tileClass: "text-emerald-200" },
  { status: "already_joined", tileClass: "text-teal-200" },
  { status: "approval_required", tileClass: "text-amber-200" },
  { status: "rate_limited", tileClass: "text-amber-200" },
  { status: "failed", tileClass: "text-rose-200" },
  { status: "invalid", tileClass: "text-rose-200" },
  { status: "expired", tileClass: "text-orange-200" },
];

const RETRYABLE_STATUSES = new Set<QueueItemStatus>([
  "failed",
  "rate_limited",
  "invalid",
  "expired",
]);

const TERMINAL_STATUSES: QueueItemStatus[] = [
  "joined",
  "already_joined",
  "approval_required",
  "invalid",
  "expired",
  "failed",
];

const BRIDGE_ERROR: BackendActionError = {
  code: "bridge_unavailable",
  message: "The desktop bridge is unavailable.",
  hint: "Restart TeleJoin Manager and try again.",
  retryAfter: null,
  status: 0,
};

function bridgeFailure(cause: unknown): BackendActionError {
  return {
    code: "bridge_error",
    message: describeError(cause),
    hint: "Restart TeleJoin Manager and try again.",
    retryAfter: null,
    status: 0,
  };
}

function QueueItemRow({
  item,
  busyKey,
  disabled,
  onRetry,
  onRemove,
}: {
  item: QueueItem;
  busyKey: string | null;
  disabled: boolean;
  onRetry: (itemId: number) => void;
  onRemove: (itemId: number) => void;
}) {
  const meta = ITEM_STATUS_META[item.status];
  const retryKey = `retry:${item.id}`;
  const removeKey = `remove:${item.id}`;
  const community = [item.communityTitle, item.communityUsername ? `@${item.communityUsername}` : null]
    .filter(Boolean)
    .join(" · ");

  return (
    <li className="flex flex-wrap items-start justify-between gap-3 px-4 py-3.5 sm:px-5">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-slate-800 bg-slate-950/60 font-mono text-[11px] text-slate-400">
          {item.position}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="break-all font-mono text-sm text-slate-100">{item.display}</span>
            <span className="rounded-md border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">
              {item.linkType === "public_username" ? "Public" : "Private"}
            </span>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${meta.className}`}
            >
              {meta.label}
            </span>
          </div>

          {community && <p className="mt-1 text-xs text-slate-400">{community}</p>}

          {item.errorMessage && (
            <p className="mt-1.5 text-xs leading-relaxed text-rose-200/85">
              {item.errorMessage}
              {item.errorCode ? (
                <span className="ml-1.5 font-mono text-[11px] text-rose-300/70">
                  {item.errorCode}
                </span>
              ) : null}
            </p>
          )}

          {item.retryAt && (
            <p className="mt-1 text-xs text-amber-200/85">
              Retry after {formatTimestamp(item.retryAt)}. TeleJoin never bypasses Telegram rate
              limits.
            </p>
          )}

          <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
            {item.attemptCount > 0 && <span>Attempts: {item.attemptCount}</span>}
            {item.processedAt && <span>Processed: {formatTimestamp(item.processedAt)}</span>}
            <span>Added: {formatTimestamp(item.createdAt)}</span>
          </div>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        {RETRYABLE_STATUSES.has(item.status) && (
          <button
            type="button"
            onClick={() => onRetry(item.id)}
            disabled={disabled}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/70 px-2.5 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-50"
            aria-label={`Retry ${item.display}`}
          >
            {busyKey === retryKey ? (
              <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            Retry
          </button>
        )}
        <button
          type="button"
          onClick={() => onRemove(item.id)}
          disabled={disabled || item.status === "processing"}
          title={
            item.status === "processing"
              ? "Wait for the current Telegram action to finish before removing this link."
              : undefined
          }
          className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:cursor-not-allowed disabled:opacity-40"
          aria-label={`Remove ${item.display}`}
        >
          {busyKey === removeKey ? (
            <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
          ) : (
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          Remove
        </button>
      </div>
    </li>
  );
}

export default function QueueScreen({
  state,
  loadError,
  telegramConnected,
  onQueueChange,
  onRefresh,
  onOpenAddLinks,
  onOpenTelegram,
}: {
  state: QueueState | null;
  loadError: string | null;
  telegramConnected: boolean;
  onQueueChange: (state: QueueState) => void;
  onRefresh: () => Promise<void>;
  onOpenAddLinks: () => void;
  onOpenTelegram: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<BackendActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmStartOpen, setConfirmStartOpen] = useState(false);
  const [confirmExportOpen, setConfirmExportOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<BackendActionError | null>(null);

  const runStateAction = async (
    key: string,
    operation: (queue: TeleJoinQueueApi) => Promise<BackendResult<QueueState>>,
    successMessage: string
  ): Promise<void> => {
    const queue = window.telejoin?.queue;
    if (!queue) {
      setActionError(BRIDGE_ERROR);
      return;
    }
    setBusy(key);
    setActionError(null);
    setNotice(null);
    try {
      const result = await operation(queue);
      if (result.ok) {
        onQueueChange(result.data);
        setNotice(successMessage);
      } else {
        setActionError(result.error);
      }
    } catch (cause) {
      setActionError(bridgeFailure(cause));
    } finally {
      setBusy(null);
    }
  };

  const handleConfirmStart = async (): Promise<void> => {
    setConfirmStartOpen(false);
    await runStateAction(
      "start",
      (queue) => queue.start(true),
      "Queue started. Pending links will be processed one at a time in order."
    );
  };

  const handleRefresh = async (): Promise<void> => {
    setBusy("refresh");
    setActionError(null);
    try {
      await onRefresh();
    } finally {
      setBusy(null);
    }
  };

  const handleClearCompleted = async (): Promise<void> => {
    const queue = window.telejoin?.queue;
    if (!queue) {
      setActionError(BRIDGE_ERROR);
      return;
    }
    setBusy("clear");
    setActionError(null);
    setNotice(null);
    try {
      const result: BackendResult<ClearCompletedResult> = await queue.clearCompleted();
      if (result.ok) {
        onQueueChange(result.data.state);
        setNotice(
          result.data.removed > 0
            ? `Cleared ${result.data.removed} finished link${result.data.removed === 1 ? "" : "s"} from the queue.`
            : "No finished links to clear."
        );
      } else {
        setActionError(result.error);
      }
    } catch (cause) {
      setActionError(bridgeFailure(cause));
    } finally {
      setBusy(null);
    }
  };

  const openExportDialog = (): void => {
    setExportError(null);
    setConfirmExportOpen(true);
  };

  const closeExportDialog = (): void => {
    if (exporting) {
      return;
    }
    setConfirmExportOpen(false);
    setExportError(null);
  };

  const handleConfirmExport = async (): Promise<void> => {
    const queue = window.telejoin?.queue;
    if (!queue) {
      setExportError(BRIDGE_ERROR);
      return;
    }
    setExporting(true);
    setExportError(null);
    setActionError(null);
    setNotice(null);
    try {
      const result = await queue.exportCsv(true);
      if (!result.ok) {
        setExportError(result.error);
        return;
      }
      const saved: SavedExport = result.data;
      setConfirmExportOpen(false);
      if (saved.saved) {
        const inviteNote = saved.includesPlaintextInvites
          ? " The file contains plaintext invitation links, including private invites."
          : "";
        const truncated = saved.truncated
          ? " Only the first 10,000 rows were included."
          : "";
        setNotice(
          `Saved ${saved.rowCount.toLocaleString()} queue row${
            saved.rowCount === 1 ? "" : "s"
          } to ${saved.filePath ?? "the selected folder"}.${inviteNote}${truncated}`
        );
      } else {
        setNotice("Export canceled. No CSV file was saved.");
      }
    } catch (cause) {
      setExportError(bridgeFailure(cause));
    } finally {
      setExporting(false);
    }
  };

  const queueInfo = state?.queue ?? null;
  const counts = state?.counts;
  const items = state?.items ?? [];
  const working = busy !== null || exporting;
  const finishedCount = counts
    ? TERMINAL_STATUSES.reduce((sum, status) => sum + counts[status], 0)
    : 0;
  const pendingCount = counts?.pending ?? 0;
  const startableCount = pendingCount + (counts?.rate_limited ?? 0);
  const canStart =
    queueInfo !== null &&
    (queueInfo.status === "idle" ||
      queueInfo.status === "stopped" ||
      queueInfo.status === "completed") &&
    startableCount > 0;
  const needsConnection =
    !telegramConnected && (queueInfo?.status === "paused" || canStart);

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      {confirmExportOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          role="presentation"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="queue-export-title"
            aria-describedby="queue-export-description"
            className="w-full max-w-lg rounded-2xl border border-amber-500/40 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30">
                <FileDown className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 id="queue-export-title" className="text-lg font-semibold text-white">
                  Export queue to CSV?
                </h2>
                <p
                  id="queue-export-description"
                  className="mt-1 text-sm leading-relaxed text-slate-400"
                >
                  TeleJoin Manager will ask where to save a plaintext CSV file on this computer,
                  outside the application data folder.
                </p>
              </div>
            </div>

            <div className="mt-4 space-y-2 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3.5 text-xs leading-relaxed text-amber-100">
              <p>
                This export contains plaintext invitation links by design, including private invite
                links that are normally encrypted at rest and masked in the app. Anyone with access
                to the saved file can read and use those links.
              </p>
              <p>
                Up to 10,000 queue items are included. Store the CSV file somewhere private, or
                delete it when you no longer need it.
              </p>
            </div>

            {exportError && (
              <div className="mt-4">
                <ErrorAlert error={exportError} />
              </div>
            )}

            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={closeExportDialog}
                disabled={exporting}
                className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmExport()}
                disabled={exporting}
                autoFocus
                className="inline-flex items-center gap-2 rounded-xl bg-amber-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-amber-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
              >
                {exporting ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <FileDown className="h-4 w-4" aria-hidden="true" />
                )}
                {exporting ? "Exporting…" : "Continue to save dialog"}
              </button>
            </div>
          </div>
        </div>
      )}

      {confirmStartOpen && queueInfo && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          role="presentation"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="start-queue-title"
            className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30">
                <UserRound className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 id="start-queue-title" className="text-lg font-semibold text-white">
                  Start the join queue?
                </h2>
                <p className="mt-1 text-sm leading-relaxed text-slate-400">
                  Your Telegram account will join the selected communities in queue order, one at a
                  time. Telegram rate limits and account restrictions apply.
                </p>
              </div>
            </div>
            <div className="mt-4 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-xs leading-relaxed text-amber-100">
              {startableCount} link{startableCount === 1 ? "" : "s"} queued or waiting to retry
              will be processed. Pause or stop lets the current Telegram action finish before the
              queue stops.
            </div>
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmStartOpen(false)}
                className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmStart()}
                autoFocus
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
              >
                <Play className="h-4 w-4" aria-hidden="true" />
                Start queue
              </button>
            </div>
          </div>
        </div>
      )}

      <ScreenHeader
        title="Queue"
        subtitle="Persistent join queue with statuses and manual controls"
        right={
          <button
            type="button"
            onClick={() => void handleRefresh()}
            disabled={working}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${busy === "refresh" ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh
          </button>
        }
      />

      <div className="mx-auto w-full max-w-5xl space-y-5 p-6 sm:p-8">
        {actionError && <ErrorAlert error={actionError} />}
        {notice && <NoticeAlert message={notice} />}

        {loadError && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-200">
            <span className="flex items-start gap-2">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              {loadError}
            </span>
            <button
              type="button"
              onClick={() => void handleRefresh()}
              disabled={working}
              className="rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10 disabled:opacity-60"
            >
              Retry
            </button>
          </div>
        )}

        {!state && !loadError && (
          <div className="flex items-center gap-2 rounded-2xl border border-slate-800 bg-slate-900/60 p-6 text-sm text-slate-400">
            <LoaderCircle className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
            Loading the queue…
          </div>
        )}

        {state && queueInfo === null && (
          <section className="flex flex-col items-center gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-10 text-center shadow-lg">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
              <ListOrdered className="h-6 w-6" aria-hidden="true" />
            </div>
            <div className="space-y-1">
              <h2 className="text-lg font-semibold text-white">No queue yet</h2>
              <p className="max-w-md text-sm text-slate-400">
                Paste Telegram links to validate them, spot duplicates, and build your first
                persistent queue.
              </p>
            </div>
            <button
              type="button"
              onClick={onOpenAddLinks}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              Add links
            </button>
          </section>
        )}

        {state && queueInfo !== null && counts && (
          <>
            <section className="rounded-2xl border border-slate-800 bg-gradient-to-br from-slate-900 via-slate-900 to-sky-950/30 p-5 shadow-xl">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div>
                  <div
                    className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[11px] font-medium uppercase tracking-wide ${QUEUE_STATUS_META[queueInfo.status].className}`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${QUEUE_STATUS_META[queueInfo.status].dot}`}
                      aria-hidden="true"
                    />
                    {QUEUE_STATUS_META[queueInfo.status].label}
                  </div>
                  <h2 className="mt-2 text-xl font-semibold tracking-tight text-white">
                    {queueInfo.name}
                  </h2>
                  <p className="mt-0.5 text-sm text-slate-400">
                    {state.total} link{state.total === 1 ? "" : "s"} in the queue · {pendingCount}{" "}
                    pending
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {canStart && (
                    <button
                      type="button"
                      onClick={() => setConfirmStartOpen(true)}
                      disabled={working || !telegramConnected}
                      title={
                        telegramConnected
                          ? undefined
                          : "Connect your Telegram account before starting the queue."
                      }
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busy === "start" ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Play className="h-4 w-4" aria-hidden="true" />
                      )}
                      Start
                    </button>
                  )}
                  {queueInfo.status === "running" && (
                    <button
                      type="button"
                      onClick={() =>
                        void runStateAction(
                          "pause",
                          (queue) => queue.pause(),
                          "Queue paused. The current Telegram action will finish before it stops."
                        )
                      }
                      disabled={working}
                      className="inline-flex items-center gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-sm font-medium text-amber-200 transition hover:bg-amber-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-300 disabled:cursor-wait disabled:opacity-60"
                    >
                      {busy === "pause" ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Pause className="h-4 w-4" aria-hidden="true" />
                      )}
                      Pause
                    </button>
                  )}
                  {queueInfo.status === "paused" && (
                    <button
                      type="button"
                      onClick={() =>
                        void runStateAction(
                          "resume",
                          (queue) => queue.resume(),
                          "Queue resumed."
                        )
                      }
                      disabled={working || !telegramConnected}
                      title={
                        telegramConnected
                          ? undefined
                          : "Connect your Telegram account before resuming the queue."
                      }
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {busy === "resume" ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Play className="h-4 w-4" aria-hidden="true" />
                      )}
                      Resume
                    </button>
                  )}
                  {(queueInfo.status === "running" || queueInfo.status === "paused") && (
                    <button
                      type="button"
                      onClick={() =>
                        void runStateAction(
                          "stop",
                          (queue) => queue.stop(),
                          "Queue stopped. Pending links stay in the queue for the next run."
                        )
                      }
                      disabled={working}
                      className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                    >
                      {busy === "stop" ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Square className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      Stop
                    </button>
                  )}
                  {finishedCount > 0 && (
                    <button
                      type="button"
                      onClick={() => void handleClearCompleted()}
                      disabled={working}
                      className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                    >
                      {busy === "clear" ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Trash2 className="h-4 w-4" aria-hidden="true" />
                      )}
                      Clear finished ({finishedCount})
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={openExportDialog}
                    disabled={working || !state}
                    title="Export queue results as a plaintext CSV file."
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                  >
                    <FileDown className="h-4 w-4" aria-hidden="true" />
                    Export CSV
                  </button>
                  <button
                    type="button"
                    onClick={onOpenAddLinks}
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                  >
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    Add links
                  </button>
                </div>
              </div>

              {needsConnection && (
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-200">
                  <span className="flex items-start gap-2">
                    <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                    Connect your Telegram account before starting or resuming the queue.
                  </span>
                  <button
                    type="button"
                    onClick={onOpenTelegram}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-300"
                  >
                    <UserRound className="h-3.5 w-3.5" aria-hidden="true" />
                    Connect account
                  </button>
                </div>
              )}

              <dl className="mt-5 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-5">
                {[
                  ["Created", queueInfo.createdAt],
                  ["Started", queueInfo.startedAt],
                  ["Paused", queueInfo.pausedAt],
                  ["Stopped", queueInfo.stoppedAt],
                  ["Completed", queueInfo.completedAt],
                ].map(([label, value]) => (
                  <div
                    key={label}
                    className="rounded-xl border border-slate-800 bg-slate-950/50 p-3"
                  >
                    <dt className="text-[10px] uppercase tracking-wide text-slate-500">{label}</dt>
                    <dd className="mt-1 break-words text-slate-300">
                      {formatTimestamp(value)}
                    </dd>
                  </div>
                ))}
              </dl>

              {queueInfo.status === "paused" && (
                <p className="mt-4 text-xs leading-relaxed text-amber-200/80">
                  The queue was paused. Nothing is being sent to Telegram while it is paused.
                </p>
              )}
              {queueInfo.status === "stopped" && (
                <p className="mt-4 text-xs leading-relaxed text-slate-400">
                  The queue is stopped. Pending links are kept and will continue from the front of
                  the queue on the next run.
                </p>
              )}
              {queueInfo.status === "completed" && (
                <p className="mt-4 text-xs leading-relaxed text-slate-400">
                  Every link in this queue has finished. Add more links or retry an item to reopen
                  it.
                </p>
              )}
            </section>

            <section className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              {COUNT_TILES.map(({ status, tileClass }) => (
                <div
                  key={status}
                  className="rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-3 shadow-sm"
                >
                  <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">
                    {ITEM_STATUS_META[status].label}
                  </div>
                  <div className={`mt-1 font-mono text-2xl font-semibold ${tileClass}`}>
                    {counts[status]}
                  </div>
                </div>
              ))}
            </section>

            <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/60 shadow-lg">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 px-5 py-4">
                <div>
                  <h3 className="text-sm font-semibold text-white">Queue items</h3>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Links are processed one at a time, in the order shown.
                  </p>
                </div>
                <span className="text-xs text-slate-500">
                  {state.total} item{state.total === 1 ? "" : "s"}
                </span>
              </div>

              {items.length === 0 ? (
                <div className="flex flex-col items-center gap-3 px-5 py-10 text-center">
                  <CircleCheck className="h-6 w-6 text-slate-600" aria-hidden="true" />
                  <p className="text-sm text-slate-400">
                    The queue is empty. Add links or retry a finished item to keep going.
                  </p>
                  <button
                    type="button"
                    onClick={onOpenAddLinks}
                    className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
                  >
                    <Plus className="h-4 w-4" aria-hidden="true" />
                    Add links
                  </button>
                </div>
              ) : (
                <ul className="divide-y divide-slate-800/70">
                  {items.map((item) => (
                    <QueueItemRow
                      key={item.id}
                      item={item}
                      busyKey={busy}
                      disabled={working}
                      onRetry={(itemId) =>
                        void runStateAction(
                          `retry:${itemId}`,
                          (queue) => queue.retryItem(itemId),
                          "Item returned to pending."
                        )
                      }
                      onRemove={(itemId) =>
                        void runStateAction(
                          `remove:${itemId}`,
                          (queue) => queue.removeItem(itemId),
                          "Item removed from the queue."
                        )
                      }
                    />
                  ))}
                </ul>
              )}
            </section>

            <p className="text-xs leading-relaxed text-slate-500">
              Statuses update only from confirmed results stored by the local backend. TeleJoin
              never marks a link as joined without a confirmation, and it never bypasses Telegram
              rate limits.
            </p>
          </>
        )}
      </div>
    </main>
  );
}
