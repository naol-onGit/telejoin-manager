import { useEffect, useState } from "react";
import {
  Bell,
  BellRing,
  Check,
  LoaderCircle,
  Monitor,
  Moon,
  Palette,
  RefreshCw,
  ShieldAlert,
  Sun,
  Trash2,
  TriangleAlert,
} from "lucide-react";

import type {
  AppSettings,
  AppTheme,
  BackendActionError,
  DeleteAllLocalDataOutcome,
} from "./types/telejoin";
import { ErrorAlert, NoticeAlert, ScreenHeader, describeError } from "./ui";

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

const THEME_OPTIONS: Array<{
  value: AppTheme;
  label: string;
  description: string;
  icon: typeof Monitor;
}> = [
  {
    value: "system",
    label: "System",
    description: "Follow the Windows app theme.",
    icon: Monitor,
  },
  {
    value: "dark",
    label: "Dark",
    description: "Dark surfaces with light text.",
    icon: Moon,
  },
  {
    value: "light",
    label: "Light",
    description: "Light surfaces with dark text.",
    icon: Sun,
  },
];

function InitialsSpinner({ label }: { label: string }) {
  return (
    <div className="flex items-center gap-2 rounded-2xl border border-slate-800 bg-slate-900/60 p-6 text-sm text-slate-400">
      <LoaderCircle className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
      {label}
    </div>
  );
}

export default function SettingsScreen({
  settings,
  loadError,
  onSettingsChange,
  onReload,
}: {
  settings: AppSettings | null;
  loadError: string | null;
  onSettingsChange: (settings: AppSettings) => void;
  onReload: () => Promise<void>;
}) {
  const [draft, setDraft] = useState<AppSettings | null>(settings);
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [actionError, setActionError] = useState<BackendActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleteAcknowledged, setDeleteAcknowledged] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<BackendActionError | null>(null);

  useEffect(() => {
    setDraft(settings);
  }, [settings]);

  const handleRefresh = async (): Promise<void> => {
    setRefreshing(true);
    setActionError(null);
    try {
      await onReload();
    } finally {
      setRefreshing(false);
    }
  };

  const updateDraft = (update: Partial<AppSettings>): void => {
    if (!draft) {
      return;
    }
    setDraft({ ...draft, ...update });
    setNotice(null);
    setActionError(null);
  };

  const handleSave = async (): Promise<void> => {
    const bridge = window.telejoin?.settings;
    if (!bridge) {
      setActionError(BRIDGE_ERROR);
      return;
    }
    if (!draft) {
      return;
    }
    setSaving(true);
    setActionError(null);
    setNotice(null);
    try {
      const result = await bridge.update(draft);
      if (result.ok) {
        setDraft(result.data);
        onSettingsChange(result.data);
        setNotice("Settings saved on this computer.");
      } else {
        setActionError(result.error);
      }
    } catch (cause) {
      setActionError(bridgeFailure(cause));
    } finally {
      setSaving(false);
    }
  };

  const openDeleteDialog = (): void => {
    setDeleteAcknowledged(false);
    setDeleteError(null);
    setConfirmDeleteOpen(true);
  };

  const closeDeleteDialog = (): void => {
    if (deleting) {
      return;
    }
    setConfirmDeleteOpen(false);
    setDeleteAcknowledged(false);
    setDeleteError(null);
  };

  const handleDeleteAll = async (): Promise<void> => {
    const bridge = window.telejoin?.settings;
    if (!bridge) {
      setDeleteError(BRIDGE_ERROR);
      return;
    }
    if (!deleteAcknowledged) {
      return;
    }
    setDeleting(true);
    setDeleteError(null);
    try {
      const result = await bridge.deleteAllLocalData(true);
      if (result.ok) {
        const outcome: DeleteAllLocalDataOutcome = result.data;
        const failedPart =
          outcome.failed > 0
            ? ` ${outcome.failed} item${outcome.failed === 1 ? "" : "s"} could not be removed; check the logs folder.`
            : "";
        setNotice(
          `Removed ${outcome.removed} local item${outcome.removed === 1 ? "" : "s"}. TeleJoin Manager is closing.${failedPart}`
        );
        setConfirmDeleteOpen(false);
        setDeleteAcknowledged(false);
      } else {
        setDeleteError(result.error);
      }
    } catch (cause) {
      setDeleteError(bridgeFailure(cause));
    } finally {
      setDeleting(false);
    }
  };

  const dirty =
    draft !== null &&
    settings !== null &&
    (draft.theme !== settings.theme ||
      draft.notificationsEnabled !== settings.notificationsEnabled ||
      draft.notifyOnComplete !== settings.notifyOnComplete ||
      draft.notifyOnAttention !== settings.notifyOnAttention);

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      {confirmDeleteOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          role="presentation"
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-local-data-title"
            aria-describedby="delete-local-data-description"
            className="w-full max-w-lg rounded-2xl border border-rose-500/40 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30">
                <ShieldAlert className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 id="delete-local-data-title" className="text-lg font-semibold text-white">
                  Delete all local data?
                </h2>
                <p
                  id="delete-local-data-description"
                  className="mt-1 text-sm leading-relaxed text-slate-400"
                >
                  This permanently removes TeleJoin Manager data from this computer and then closes
                  the application. It cannot be undone.
                </p>
              </div>
            </div>

            <ul className="mt-4 space-y-1.5 rounded-xl border border-rose-500/25 bg-rose-500/10 p-3.5 text-xs leading-relaxed text-rose-100">
              <li>• Local database, queue, and activity history</li>
              <li>• Encrypted Telegram session, API credentials, and encryption key</li>
              <li>• Saved app settings, logs, timestamped backups, and Electron cache</li>
              <li>• CSV exports you saved to other folders are not deleted</li>
            </ul>

            <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/50 p-3 text-sm text-slate-200">
              <input
                type="checkbox"
                checked={deleteAcknowledged}
                onChange={(event) => setDeleteAcknowledged(event.target.checked)}
                disabled={deleting}
                className="mt-0.5 h-4 w-4 accent-rose-500"
              />
              <span>
                I understand that all local TeleJoin Manager data will be permanently deleted and
                that I will need to reconnect my Telegram account.
              </span>
            </label>

            {deleteError && (
              <div className="mt-4">
                <ErrorAlert error={deleteError} />
              </div>
            )}

            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={closeDeleteDialog}
                disabled={deleting}
                className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleDeleteAll()}
                disabled={!deleteAcknowledged || deleting}
                className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-rose-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {deleting ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                )}
                {deleting ? "Deleting…" : "Delete all local data"}
              </button>
            </div>
          </div>
        </div>
      )}

      <ScreenHeader
        title="Settings"
        subtitle="Local appearance, notification preferences, and data controls"
        right={
          <button
            type="button"
            onClick={() => void handleRefresh()}
            disabled={refreshing || saving}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
          >
            <RefreshCw
              className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`}
              aria-hidden="true"
            />
            Refresh
          </button>
        }
      />

      <div className="mx-auto w-full max-w-4xl space-y-5 p-6 sm:p-8">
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
              disabled={refreshing}
              className="rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10 disabled:opacity-60"
            >
              Retry
            </button>
          </div>
        )}

        {!draft && !loadError && <InitialsSpinner label="Loading settings…" />}

        {draft && (
          <>
            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
                  <Palette className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h2 className="text-sm font-semibold text-white">Appearance</h2>
                  <p className="mt-0.5 text-sm text-slate-400">
                    Choose how TeleJoin Manager looks on this computer.
                  </p>
                </div>
              </div>

              <fieldset className="mt-4">
                <legend className="sr-only">Theme</legend>
                <div className="grid gap-3 sm:grid-cols-3">
                  {THEME_OPTIONS.map((option) => {
                    const Icon = option.icon;
                    const selected = draft.theme === option.value;
                    return (
                      <label
                        key={option.value}
                        className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3.5 text-sm transition focus-within:ring-2 focus-within:ring-sky-400 ${
                          selected
                            ? "border-sky-500/60 bg-sky-500/10"
                            : "border-slate-800 bg-slate-950/40 hover:border-slate-700"
                        }`}
                      >
                        <input
                          type="radio"
                          name="theme"
                          value={option.value}
                          checked={selected}
                          onChange={() => updateDraft({ theme: option.value })}
                          disabled={saving}
                          className="sr-only"
                        />
                        <Icon
                          className={`mt-0.5 h-4 w-4 shrink-0 ${
                            selected ? "text-sky-300" : "text-slate-500"
                          }`}
                          aria-hidden="true"
                        />
                        <span className="min-w-0">
                          <span className="flex items-center gap-1.5 font-medium text-slate-100">
                            {option.label}
                            {selected && (
                              <Check className="h-3.5 w-3.5 text-sky-300" aria-hidden="true" />
                            )}
                          </span>
                          <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">
                            {option.description}
                          </span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </fieldset>
            </section>

            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
                  <Bell className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h2 className="text-sm font-semibold text-white">Notifications</h2>
                  <p className="mt-0.5 text-sm text-slate-400">
                    Native Windows notifications while TeleJoin Manager is running. Private invite
                    codes are never included in notification text.
                  </p>
                </div>
              </div>

              <div className="mt-4 space-y-3">
                <label className="flex cursor-pointer items-start justify-between gap-4 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5">
                  <span>
                    <span className="block text-sm font-medium text-slate-100">
                      Enable notifications
                    </span>
                    <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">
                      Show queue updates through Windows notifications.
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    checked={draft.notificationsEnabled}
                    onChange={(event) =>
                      updateDraft({ notificationsEnabled: event.target.checked })
                    }
                    disabled={saving}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-sky-500"
                  />
                </label>

                <label
                  className={`flex items-start justify-between gap-4 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 ${
                    draft.notificationsEnabled ? "cursor-pointer" : "opacity-60"
                  }`}
                >
                  <span className="flex items-start gap-2.5">
                    <BellRing className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
                    <span>
                      <span className="block text-sm font-medium text-slate-100">
                        Notify when the queue completes
                      </span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">
                        A summary of joined, already joined, and attention-needed links.
                      </span>
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    checked={draft.notifyOnComplete}
                    onChange={(event) => updateDraft({ notifyOnComplete: event.target.checked })}
                    disabled={saving || !draft.notificationsEnabled}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-sky-500"
                  />
                </label>

                <label
                  className={`flex items-start justify-between gap-4 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 ${
                    draft.notificationsEnabled ? "cursor-pointer" : "opacity-60"
                  }`}
                >
                  <span className="flex items-start gap-2.5">
                    <TriangleAlert
                      className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
                      aria-hidden="true"
                    />
                    <span>
                      <span className="block text-sm font-medium text-slate-100">
                        Notify when a link needs attention
                      </span>
                      <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">
                        Failed joins, invalid or expired invites, approval requests, rate limits,
                        and paused queues.
                      </span>
                    </span>
                  </span>
                  <input
                    type="checkbox"
                    checked={draft.notifyOnAttention}
                    onChange={(event) => updateDraft({ notifyOnAttention: event.target.checked })}
                    disabled={saving || !draft.notificationsEnabled}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-sky-500"
                  />
                </label>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                <p className="text-xs text-slate-500">
                  {dirty
                    ? "You have unsaved changes. Theme changes apply after saving."
                    : "All changes are saved on this computer."}
                </p>
                <button
                  type="button"
                  onClick={() => void handleSave()}
                  disabled={saving}
                  className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
                >
                  {saving ? (
                    <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <Check className="h-4 w-4" aria-hidden="true" />
                  )}
                  {saving ? "Saving…" : "Save settings"}
                </button>
              </div>
            </section>

            <section className="rounded-2xl border border-rose-500/30 bg-rose-500/[0.04] p-5 shadow-lg">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30">
                    <ShieldAlert className="h-5 w-5" aria-hidden="true" />
                  </div>
                  <div>
                    <h2 className="text-sm font-semibold text-white">Danger zone</h2>
                    <p className="mt-0.5 max-w-2xl text-sm leading-relaxed text-slate-400">
                      Permanently delete the local database, encrypted Telegram session, saved API
                      credentials, settings, queue history, logs, backups, and Electron cache. The
                      application stops the backend and closes after deleting the files.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={openDeleteDialog}
                  disabled={deleting || saving}
                  className="inline-flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:cursor-wait disabled:opacity-60"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                  Delete all local data
                </button>
              </div>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
