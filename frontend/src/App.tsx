import { useCallback, useEffect, useRef, useState } from "react";
import {
  CircleCheck,
  Clock,
  Database,
  FolderOpen,
  HardDrive,
  Link2,
  ListChecks,
  ListOrdered,
  LoaderCircle,
  Power,
  RefreshCw,
  Send,
  Server,
  Settings,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  UserRound,
} from "lucide-react";

import AddLinksScreen from "./AddLinksScreen";
import HistoryScreen from "./HistoryScreen";
import QueueScreen from "./QueueScreen";
import SettingsScreen from "./SettingsScreen";
import TelegramScreen from "./TelegramScreen";
import { historyEventLabel } from "./ui";
import type {
  AppSettings,
  AppStatePayload,
  BackendFailure,
  DashboardStats,
  QueueState,
  QueueStatus,
  TelegramAccountStatus,
} from "./types/telejoin";

type AppView = "dashboard" | "telegram" | "add" | "queue" | "history" | "settings";

const QUEUE_STATUS_LABELS: Record<QueueStatus, string> = {
  idle: "Idle",
  running: "Running",
  paused: "Paused",
  stopped: "Stopped",
  completed: "Completed",
};

function describeError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function formatTimestamp(value: string | null): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString();
}

function BrandMark({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div
        className={`flex items-center justify-center rounded-xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30 ${
          compact ? "h-8 w-8" : "h-12 w-12"
        }`}
      >
        <ShieldCheck className={compact ? "h-4 w-4" : "h-6 w-6"} aria-hidden="true" />
      </div>
      <div className="leading-tight">
        <div className={`font-semibold tracking-tight text-white ${compact ? "text-sm" : "text-lg"}`}>
          TeleJoin Manager
        </div>
        {!compact && <div className="text-xs text-slate-400">Local Telegram invite manager</div>}
      </div>
    </div>
  );
}

function LoadingScreen({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="flex w-full max-w-md flex-col items-center gap-6 text-center">
        <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
          <ShieldCheck className="h-8 w-8" aria-hidden="true" />
        </div>
        <div className="space-y-2">
          <h1 className="text-xl font-semibold text-white">{title}</h1>
          <p className="text-sm text-slate-400">{detail}</p>
        </div>
        <div className="flex items-center gap-2 text-sm text-sky-300" role="status" aria-live="polite">
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
          <span>Checking the local service and database…</span>
        </div>
        <p className="text-xs text-slate-600">This usually takes a few seconds on first launch.</p>
      </div>
    </div>
  );
}

function FailureScreen({
  state,
  failure,
  actionError,
  openingLogs,
  onRetry,
  onOpenLogs,
  onQuit,
}: {
  state: AppStatePayload;
  failure: BackendFailure;
  actionError: string | null;
  openingLogs: boolean;
  onRetry: () => void;
  onOpenLogs: () => void;
  onQuit: () => void;
}) {
  return (
    <div className="h-full overflow-y-auto p-6 sm:p-10">
      <div className="mx-auto w-full max-w-3xl space-y-6">
        <div className="flex items-start gap-4">
          <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-rose-500/15 text-rose-400 ring-1 ring-rose-500/30">
            <ShieldAlert className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="min-w-0 space-y-1">
            <h1 className="text-2xl font-semibold tracking-tight text-white">
              TeleJoin Manager couldn&apos;t start
            </h1>
            <p className="text-sm text-slate-400">
              The local service did not become ready. Your data and backups are safe.
            </p>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-xl">
          <p className="text-sm font-medium text-rose-300">{failure.message}</p>
          <p className="mt-2 text-sm text-slate-400">{failure.hint}</p>

          <dl className="mt-5 grid gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-slate-500">Error code</dt>
              <dd className="mt-1 font-mono text-sm text-slate-200">{failure.code}</dd>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              <dt className="text-xs uppercase tracking-wide text-slate-500">Exit code</dt>
              <dd className="mt-1 font-mono text-sm text-slate-200">
                {failure.exitCode === null ? "—" : failure.exitCode}
              </dd>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
              <dt className="text-xs uppercase tracking-wide text-slate-500">Logs folder</dt>
              <dd className="mt-1 break-all font-mono text-xs text-slate-300">{state.logsDir}</dd>
            </div>
          </dl>

          {failure.stderrTail.length > 0 && (
            <div className="mt-5">
              <div className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">
                Recent backend output
              </div>
              <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words rounded-xl border border-slate-800 bg-slate-950/60 p-3 font-mono text-[11px] leading-relaxed text-slate-300">
                {failure.stderrTail.join("\n")}
              </pre>
            </div>
          )}

          {actionError && (
            <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-200">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{actionError}</span>
            </div>
          )}

          <div className="mt-6 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              Retry
            </button>
            <button
              type="button"
              onClick={onOpenLogs}
              disabled={openingLogs}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
            >
              <FolderOpen className="h-4 w-4" aria-hidden="true" />
              {openingLogs ? "Opening…" : "Open logs folder"}
            </button>
            <button
              type="button"
              onClick={onQuit}
              className="inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            >
              <Power className="h-4 w-4" aria-hidden="true" />
              Exit
            </button>
          </div>
        </div>

        <p className="text-xs text-slate-600">
          Version {state.appVersion} · Logs and database stay on this computer.
        </p>
      </div>
    </div>
  );
}

function Sidebar({
  version,
  activeView,
  onNavigate,
}: {
  version: string;
  activeView: AppView;
  onNavigate: (view: AppView) => void;
}) {
  const navigation: Array<{
    label: string;
    icon: typeof ListChecks;
    view: AppView;
  }> = [
    { label: "Dashboard", icon: ListChecks, view: "dashboard" },
    { label: "Telegram account", icon: Send, view: "telegram" },
    { label: "Add links", icon: Link2, view: "add" },
    { label: "Queue", icon: ListOrdered, view: "queue" },
    { label: "History", icon: Clock, view: "history" },
    { label: "Settings", icon: Settings, view: "settings" },
  ];

  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-800/80 bg-slate-950/80 p-5 md:flex">
      <BrandMark compact />
      <nav className="mt-8 flex-1 space-y-1" aria-label="Main navigation">
        {navigation.map((item) => {
          const Icon = item.icon;
          const active = item.view === activeView;
          return (
            <button
              key={item.label}
              type="button"
              onClick={() => onNavigate(item.view)}
              aria-current={active ? "page" : undefined}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-sm transition focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
                active
                  ? "bg-sky-500/10 font-medium text-sky-300 ring-1 ring-sky-500/20"
                  : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4" aria-hidden="true" />
                {item.label}
              </span>
            </button>
          );
        })}
      </nav>
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-3 text-xs text-slate-500">
        <div className="font-medium text-slate-400">Version {version}</div>
        <div className="mt-1">Local queue and history</div>
      </div>
    </aside>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="break-all text-right font-mono text-sm text-slate-200">{value}</dd>
    </div>
  );
}

function MetricCard({
  label,
  value,
  detail,
  tone = "slate",
}: {
  label: string;
  value: string;
  detail?: string;
  tone?: "slate" | "sky" | "emerald" | "amber" | "rose";
}) {
  const valueClass = {
    slate: "text-slate-100",
    sky: "text-sky-300",
    emerald: "text-emerald-300",
    amber: "text-amber-300",
    rose: "text-rose-300",
  }[tone];
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/50 p-3.5">
      <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className={`mt-1 font-mono text-2xl font-semibold ${valueClass}`}>{value}</div>
      {detail && <div className="mt-1 text-[11px] leading-relaxed text-slate-500">{detail}</div>}
    </div>
  );
}

function Dashboard({
  state,
  telegramStatus,
  telegramError,
  queueState,
  queueError,
  dashboard,
  dashboardError,
  dashboardLoading,
  actionError,
  openingLogs,
  onOpenLogs,
  onQuit,
  onNavigate,
  onRefreshTelegram,
  onRefreshDashboard,
}: {
  state: AppStatePayload;
  telegramStatus: TelegramAccountStatus | null;
  telegramError: string | null;
  queueState: QueueState | null;
  queueError: string | null;
  dashboard: DashboardStats | null;
  dashboardError: string | null;
  dashboardLoading: boolean;
  actionError: string | null;
  openingLogs: boolean;
  onOpenLogs: () => void;
  onQuit: () => void;
  onNavigate: (view: AppView) => void;
  onRefreshTelegram: () => Promise<void>;
  onRefreshDashboard: () => Promise<void>;
}) {
  const backend = state.backend;
  const connected = telegramStatus?.connected === true;
  const account = telegramStatus?.account ?? null;
  const displayName = account?.displayName ?? "Telegram account";
  const queueInfo = queueState?.queue ?? null;
  const queueCounts = queueState?.counts;
  const steps = [
    { title: "Local service ready", detail: "Database, migrations, and backups are running.", done: true },
    {
      title: "Connect your Telegram account",
      detail: connected
        ? `${displayName} is connected with an encrypted session.`
        : "Phone sign-in, login code, two-step password, and encrypted session storage.",
      done: connected,
    },
    {
      title: "Paste and review invitation links",
      detail:
        queueState && queueState.total > 0
          ? `${queueState.total} link${queueState.total === 1 ? "" : "s"} saved in your queue${
              queueCounts && queueCounts.pending > 0 ? ` · ${queueCounts.pending} pending` : ""
            }.`
          : "Bulk validation, duplicate detection, and encrypted private invites.",
      done: Boolean(queueState && queueState.total > 0),
    },
    {
      title: "Run and monitor the queue",
      detail:
        queueInfo && queueInfo.startedAt
          ? `Queue status: ${QUEUE_STATUS_LABELS[queueInfo.status]}. Review item statuses and local activity history.`
          : "Start, pause, resume, and stop the persistent queue, and review local activity history.",
      done: Boolean(queueInfo && queueInfo.startedAt),
    },
  ];

  return (
    <div className="flex min-h-0 flex-1">
      <Sidebar version={state.appVersion} activeView="dashboard" onNavigate={onNavigate} />
      <main className="min-w-0 flex-1 overflow-y-auto">
        <header className="flex items-center justify-between gap-4 border-b border-slate-800/80 px-6 py-4 sm:px-8">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-white">Dashboard</h1>
            <p className="text-xs text-slate-500">Local-first control center for your own Telegram account</p>
          </div>
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
            Local service connected
          </div>
        </header>

        <div className="space-y-6 p-6 sm:p-8">
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-gradient-to-br from-slate-900 via-slate-900 to-sky-950/40 p-6 shadow-xl">
            <div className="max-w-2xl space-y-3">
              <div
                className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-[11px] font-medium uppercase tracking-wide ${
                  connected
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                    : "border-sky-500/30 bg-sky-500/10 text-sky-300"
                }`}
              >
                <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {connected ? "Telegram connected" : "Telegram not connected"}
              </div>
              <h2 className="text-2xl font-semibold tracking-tight text-white">
                {connected ? `Connected as ${displayName}` : "Your local service is ready"}
              </h2>
              <p className="text-sm leading-relaxed text-slate-400">
                {connected
                  ? "The Electron shell started the bundled Python backend, confirmed the SQLite database is healthy, and unlocked your encrypted Telegram session. Paste and review invitation links, manage the persistent queue, and track local activity."
                  : "The Electron shell started the bundled Python backend, authenticated to it privately on this computer, and confirmed the SQLite database is healthy. Connect your own Telegram account to continue."}
              </p>
            </div>
          </section>

          {actionError && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-200">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{actionError}</span>
            </div>
          )}

          <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
                  <ListChecks className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-white">Dashboard analytics</h3>
                  <p className="mt-0.5 text-sm text-slate-400">
                    Queue outcomes and local activity over the last 7 days.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void onRefreshDashboard()}
                  disabled={dashboardLoading}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-2 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                >
                  <RefreshCw
                    className={`h-3.5 w-3.5 ${dashboardLoading ? "animate-spin" : ""}`}
                    aria-hidden="true"
                  />
                  Refresh analytics
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate("history")}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-2 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                >
                  <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  Open history
                </button>
              </div>
            </div>

            {dashboardError && (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm text-amber-200">
                <span className="flex items-start gap-2">
                  <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  {dashboardError}
                </span>
                <button
                  type="button"
                  onClick={() => void onRefreshDashboard()}
                  disabled={dashboardLoading}
                  className="rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10 disabled:opacity-60"
                >
                  Retry
                </button>
              </div>
            )}

            {!dashboard && !dashboardError && (
              <div className="mt-4 flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/40 p-4 text-sm text-slate-400">
                <LoaderCircle className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
                Loading analytics…
              </div>
            )}

            {dashboard && (
              <>
                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                  <MetricCard label="Total links" value={dashboard.total.toLocaleString()} />
                  <MetricCard
                    label="Finished"
                    value={dashboard.finished.toLocaleString()}
                    tone="sky"
                    detail="Reached a final status"
                  />
                  <MetricCard
                    label="Successful"
                    value={dashboard.successful.toLocaleString()}
                    tone="emerald"
                    detail="Joined or already joined"
                  />
                  <MetricCard
                    label="Success rate"
                    value={
                      dashboard.successRate === null ? "—" : `${dashboard.successRate}%`
                    }
                    tone="emerald"
                    detail="Of decided outcomes"
                  />
                  <MetricCard
                    label="Needs attention"
                    value={dashboard.needsAttention.toLocaleString()}
                    tone={dashboard.needsAttention > 0 ? "amber" : "slate"}
                    detail="Failed, limited, invalid, expired"
                  />
                  <MetricCard
                    label="Pending"
                    value={dashboard.pending.toLocaleString()}
                    tone={dashboard.pending > 0 ? "sky" : "slate"}
                    detail="Waiting in the queue"
                  />
                </div>

                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <MetricCard
                    label="Processed · last 7 days"
                    value={dashboard.processedLast7Days.toLocaleString()}
                    detail="Queue items processed recently"
                  />
                  <MetricCard
                    label="Joined · last 7 days"
                    value={dashboard.joinedLast7Days.toLocaleString()}
                    tone="emerald"
                    detail="Joined or already joined recently"
                  />
                  <MetricCard
                    label="Activity events · last 7 days"
                    value={dashboard.eventsLast7Days.toLocaleString()}
                    detail="Recorded in local history"
                  />
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                  <span>
                    History: {dashboard.historyTotal.toLocaleString()} event
                    {dashboard.historyTotal === 1 ? "" : "s"}
                  </span>
                  <span>Last activity: {formatTimestamp(dashboard.lastActivityAt)}</span>
                  {dashboard.queue && (
                    <span>Queue status: {QUEUE_STATUS_LABELS[dashboard.queue.status]}</span>
                  )}
                </div>

                <div className="mt-5 border-t border-slate-800/70 pt-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h4 className="text-sm font-semibold text-white">Recent activity</h4>
                    <button
                      type="button"
                      onClick={() => onNavigate("history")}
                      className="rounded-lg px-2 py-1 text-xs font-medium text-sky-300 transition hover:bg-sky-500/10 hover:text-sky-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                    >
                      View all history
                    </button>
                  </div>
                  {dashboard.recentEvents.length === 0 ? (
                    <p className="mt-3 text-sm text-slate-500">
                      No activity recorded yet. Add links and start a queue to see local history
                      here.
                    </p>
                  ) : (
                    <ul className="mt-3 divide-y divide-slate-800/70 overflow-hidden rounded-xl border border-slate-800 bg-slate-950/40">
                      {dashboard.recentEvents.map((event) => (
                        <li key={event.id} className="flex items-start gap-3 px-3.5 py-2.5">
                          <Clock
                            className="mt-0.5 h-4 w-4 shrink-0 text-sky-400"
                            aria-hidden="true"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="text-xs font-medium text-sky-200">
                                {historyEventLabel(event.eventType)}
                              </span>
                              <time
                                className="shrink-0 text-[11px] text-slate-500"
                                dateTime={event.createdAt}
                              >
                                {formatTimestamp(event.createdAt)}
                              </time>
                            </div>
                            <p className="mt-0.5 break-words text-sm text-slate-300">
                              {event.message}
                            </p>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </>
            )}
          </section>

          <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <div
                  className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ring-1 ${
                    connected
                      ? "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30"
                      : "bg-slate-800 text-slate-400 ring-slate-700"
                  }`}
                >
                  {connected ? (
                    <UserRound className="h-5 w-5" aria-hidden="true" />
                  ) : (
                    <Send className="h-5 w-5" aria-hidden="true" />
                  )}
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-white">Telegram account</h3>
                  {connected ? (
                    <p className="mt-0.5 text-sm text-slate-400">
                      <span className="font-medium text-slate-200">{displayName}</span>
                      {account?.username ? ` · @${account.username}` : ""}
                      {account?.phoneMasked ? ` · ${account.phoneMasked}` : ""}
                    </p>
                  ) : (
                    <p className="mt-0.5 max-w-xl text-sm text-slate-400">
                      Sign in with your own Telegram account using a login code and two-step password
                      if enabled. Your session is stored encrypted on this computer.
                    </p>
                  )}
                  {telegramError && (
                    <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-300">
                      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{telegramError}</span>
                    </p>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {connected && (
                  <button
                    type="button"
                    onClick={() => void onRefreshTelegram()}
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                  >
                    <RefreshCw className="h-4 w-4" aria-hidden="true" />
                    Refresh
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onNavigate("telegram")}
                  className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-3.5 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
                >
                  <Send className="h-4 w-4" aria-hidden="true" />
                  {connected ? "Manage account" : "Connect account"}
                </button>
              </div>
            </div>
          </section>

          <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
                  <ListOrdered className="h-5 w-5" aria-hidden="true" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-white">Invitation queue</h3>
                  {queueState && queueState.queue && queueCounts ? (
                    <p className="mt-0.5 text-sm text-slate-400">
                      <span className="font-medium text-slate-200">
                        {QUEUE_STATUS_LABELS[queueState.queue.status]}
                      </span>
                      {" · "}
                      {queueState.total} link{queueState.total === 1 ? "" : "s"}
                      {" · "}
                      {queueCounts.pending} pending
                      {queueCounts.failed + queueCounts.rate_limited > 0
                        ? ` · ${queueCounts.failed + queueCounts.rate_limited} need attention`
                        : ""}
                    </p>
                  ) : (
                    <p className="mt-0.5 max-w-xl text-sm text-slate-400">
                      No links yet. Paste up to 50 Telegram links at a time to validate them, catch
                      duplicates, and build your queue.
                    </p>
                  )}
                  {queueError && (
                    <p className="mt-2 flex items-start gap-1.5 text-xs text-amber-300">
                      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>{queueError}</span>
                    </p>
                  )}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => onNavigate("queue")}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                >
                  <ListOrdered className="h-4 w-4" aria-hidden="true" />
                  Open queue
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate("add")}
                  className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-3.5 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
                >
                  <Link2 className="h-4 w-4" aria-hidden="true" />
                  Add links
                </button>
              </div>
            </div>
          </section>

          <div className="grid gap-5 lg:grid-cols-2">
            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
              <div className="flex items-center gap-2.5">
                <Server className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-white">Local service</h3>
              </div>
              <dl className="mt-3 divide-y divide-slate-800/70">
                <InfoRow label="Status" value="Connected" />
                <InfoRow label="Backend version" value={backend.version ?? "—"} />
                <InfoRow label="Schema revision" value={backend.schemaRevision ?? "—"} />
                <InfoRow
                  label="Database"
                  value={backend.databaseStatus === "ok" ? "Healthy" : (backend.databaseStatus ?? "—")}
                />
                <InfoRow label="Loopback port" value={backend.port === null ? "—" : String(backend.port)} />
                <InfoRow label="Process ID" value={backend.pid === null ? "—" : String(backend.pid)} />
                <InfoRow label="Started" value={formatTimestamp(backend.startedAt)} />
              </dl>
            </section>

            <section className="flex flex-col rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
              <div className="flex items-center gap-2.5">
                <HardDrive className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-white">Local data</h3>
              </div>
              <dl className="mt-3 flex-1 divide-y divide-slate-800/70">
                <div className="py-2">
                  <dt className="text-sm text-slate-500">Data folder</dt>
                  <dd className="mt-1 break-all font-mono text-xs text-slate-300">{state.dataDir}</dd>
                </div>
                <div className="py-2">
                  <dt className="text-sm text-slate-500">Logs folder</dt>
                  <dd className="mt-1 break-all font-mono text-xs text-slate-300">{state.logsDir}</dd>
                </div>
                <div className="flex items-center gap-2 py-2 text-sm text-slate-500">
                  <Database className="h-4 w-4 shrink-0" aria-hidden="true" />
                  Database, logs, sessions, and backups stay on this computer.
                </div>
              </dl>
              <div className="mt-4 flex flex-wrap gap-3">
                <button
                  type="button"
                  onClick={onOpenLogs}
                  disabled={openingLogs}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                >
                  <FolderOpen className="h-4 w-4" aria-hidden="true" />
                  {openingLogs ? "Opening…" : "Open logs folder"}
                </button>
                <button
                  type="button"
                  onClick={onQuit}
                  className="inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                >
                  <Power className="h-4 w-4" aria-hidden="true" />
                  Exit
                </button>
              </div>
            </section>
          </div>

          <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
            <h3 className="text-sm font-semibold text-white">What happens next</h3>
            <ol className="mt-4 grid gap-3 sm:grid-cols-2">
              {steps.map((step, index) => (
                <li
                  key={step.title}
                  className={`flex gap-3 rounded-xl border p-3.5 ${
                    step.done
                      ? "border-emerald-500/25 bg-emerald-500/5"
                      : "border-slate-800 bg-slate-950/40"
                  }`}
                >
                  <div
                    className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                      step.done
                        ? "bg-emerald-500/20 text-emerald-300"
                        : "bg-slate-800 text-slate-400"
                    }`}
                  >
                    {step.done ? <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" /> : index + 1}
                  </div>
                  <div>
                    <div className={`text-sm font-medium ${step.done ? "text-emerald-200" : "text-slate-200"}`}>
                      {step.title}
                    </div>
                    <div className="mt-0.5 text-xs leading-relaxed text-slate-500">{step.detail}</div>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </div>
      </main>
    </div>
  );
}

function BridgeUnavailable({ message }: { message: string }) {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="w-full max-w-lg space-y-4 rounded-2xl border border-rose-500/30 bg-slate-900/70 p-6 text-center shadow-xl">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-500/15 text-rose-400 ring-1 ring-rose-500/30">
          <TriangleAlert className="h-6 w-6" aria-hidden="true" />
        </div>
        <h1 className="text-lg font-semibold text-white">Desktop bridge unavailable</h1>
        <p className="text-sm text-slate-400">
          TeleJoin Manager could not reach its main process. Close the application and start it again.
        </p>
        <p className="break-words rounded-xl border border-slate-800 bg-slate-950/60 p-3 font-mono text-xs text-slate-400">
          {message}
        </p>
      </div>
    </div>
  );
}

export default function App() {
  const [state, setState] = useState<AppStatePayload | null>(null);
  const [bridgeError, setBridgeError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [openingLogs, setOpeningLogs] = useState(false);
  const [view, setView] = useState<AppView>("dashboard");
  const [telegramStatus, setTelegramStatus] = useState<TelegramAccountStatus | null>(null);
  const [telegramError, setTelegramError] = useState<string | null>(null);
  const [queueState, setQueueState] = useState<QueueState | null>(null);
  const [queueError, setQueueError] = useState<string | null>(null);
  const [dashboard, setDashboard] = useState<DashboardStats | null>(null);
  const [dashboardError, setDashboardError] = useState<string | null>(null);
  const [dashboardLoading, setDashboardLoading] = useState(false);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [settingsError, setSettingsError] = useState<string | null>(null);

  useEffect(() => {
    const api = window.telejoin;
    if (!api) {
      setBridgeError("window.telejoin is not defined");
      return;
    }

    let active = true;
    let receivedPush = false;

    const unsubscribe = api.system.onBackendState((next) => {
      if (!active) {
        return;
      }
      receivedPush = true;
      setState(next);
    });

    api.system
      .getState()
      .then((next) => {
        if (active && !receivedPush) {
          setState(next);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setBridgeError(describeError(error));
        }
      });

    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  const handleRetry = useCallback(() => {
    const api = window.telejoin;
    if (!api) {
      return;
    }
    setActionError(null);
    api.system.retryBackend().catch((error: unknown) => {
      setActionError(describeError(error));
    });
  }, []);

  const handleOpenLogs = useCallback(async () => {
    const api = window.telejoin;
    if (!api) {
      return;
    }
    setActionError(null);
    setOpeningLogs(true);
    try {
      const result = await api.system.openLogsFolder();
      if (!result.ok) {
        setActionError(result.error ?? "The logs folder could not be opened.");
      }
    } catch (error: unknown) {
      setActionError(describeError(error));
    } finally {
      setOpeningLogs(false);
    }
  }, []);

  const handleQuit = useCallback(() => {
    window.telejoin?.system.quit().catch(() => undefined);
  }, []);

  const refreshTelegramStatus = useCallback(async () => {
    const telegram = window.telejoin?.telegram;
    if (!telegram) {
      setTelegramError("The desktop bridge is unavailable.");
      return;
    }
    try {
      const result = await telegram.getStatus();
      if (result.ok) {
        setTelegramStatus(result.data);
        setTelegramError(null);
      } else {
        setTelegramError(result.error.message);
      }
    } catch (error: unknown) {
      setTelegramError(describeError(error));
    }
  }, []);

  const handleTelegramStatusChange = useCallback((next: TelegramAccountStatus) => {
    setTelegramStatus(next);
    setTelegramError(null);
  }, []);

  const refreshSettings = useCallback(async () => {
    const settingsApi = window.telejoin?.settings;
    if (!settingsApi) {
      setSettingsError("The desktop bridge is unavailable.");
      return;
    }
    try {
      const result = await settingsApi.get();
      if (result.ok) {
        setSettings(result.data);
        setSettingsError(null);
      } else {
        setSettingsError(result.error.message);
      }
    } catch (error: unknown) {
      setSettingsError(describeError(error));
    }
  }, []);

  const handleSettingsChange = useCallback((next: AppSettings) => {
    setSettings(next);
    setSettingsError(null);
  }, []);

  const queueRefreshInFlight = useRef(false);
  const refreshQueue = useCallback(async () => {
    const queue = window.telejoin?.queue;
    if (!queue) {
      setQueueError("The desktop bridge is unavailable.");
      return;
    }
    if (queueRefreshInFlight.current) {
      return;
    }
    queueRefreshInFlight.current = true;
    try {
      const result = await queue.get();
      if (result.ok) {
        setQueueState(result.data);
        setQueueError(null);
      } else {
        setQueueError(result.error.message);
      }
    } catch (error: unknown) {
      setQueueError(describeError(error));
    } finally {
      queueRefreshInFlight.current = false;
    }
  }, []);

  const handleQueueChange = useCallback((next: QueueState) => {
    setQueueState(next);
    setQueueError(null);
  }, []);

  const dashboardRefreshInFlight = useRef(false);
  const refreshDashboard = useCallback(async () => {
    const dashboardApi = window.telejoin?.dashboard;
    if (!dashboardApi) {
      setDashboardError("The desktop bridge is unavailable.");
      return;
    }
    if (dashboardRefreshInFlight.current) {
      return;
    }
    dashboardRefreshInFlight.current = true;
    setDashboardLoading(true);
    try {
      const result = await dashboardApi.get();
      if (result.ok) {
        setDashboard(result.data);
        setDashboardError(null);
      } else {
        setDashboardError(result.error.message);
      }
    } catch (error: unknown) {
      setDashboardError(describeError(error));
    } finally {
      dashboardRefreshInFlight.current = false;
      setDashboardLoading(false);
    }
  }, []);

  const backendPhase = state?.backend.phase ?? null;

  useEffect(() => {
    const requestedTheme = settings?.theme ?? "system";
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const applyTheme = (): void => {
      const effective =
        requestedTheme === "system" ? (media.matches ? "light" : "dark") : requestedTheme;
      document.documentElement.dataset.theme = effective;
      document.documentElement.style.colorScheme = effective;
    };
    applyTheme();
    if (requestedTheme !== "system") {
      return;
    }
    media.addEventListener("change", applyTheme);
    return () => media.removeEventListener("change", applyTheme);
  }, [settings?.theme]);

  useEffect(() => {
    if (backendPhase === "ready") {
      void refreshTelegramStatus();
      void refreshQueue();
      void refreshSettings();
      void refreshDashboard();
    } else {
      setTelegramStatus(null);
      setQueueState(null);
      setQueueError(null);
      setSettings(null);
      setSettingsError(null);
      setDashboard(null);
      setDashboardError(null);
      setDashboardLoading(false);
    }
  }, [
    backendPhase,
    refreshTelegramStatus,
    refreshQueue,
    refreshSettings,
    refreshDashboard,
  ]);

  useEffect(() => {
    if (backendPhase === "ready" && (view === "queue" || view === "history")) {
      void refreshQueue();
    }
  }, [backendPhase, view, refreshQueue]);

  useEffect(() => {
    if (backendPhase === "ready" && view === "dashboard") {
      void refreshDashboard();
    }
  }, [backendPhase, view, queueState, refreshDashboard]);

  const queueIsRunning = queueState?.queue?.status === "running";
  useEffect(() => {
    if (backendPhase !== "ready" || !queueIsRunning) {
      return;
    }
    const timer = window.setInterval(() => {
      void refreshQueue();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [backendPhase, queueIsRunning, refreshQueue]);

  if (bridgeError) {
    return <BridgeUnavailable message={bridgeError} />;
  }

  if (!state) {
    return <LoadingScreen title="Starting TeleJoin Manager" detail="Starting the local service…" />;
  }

  const { backend } = state;

  if (backend.phase === "failed") {
    const failure: BackendFailure = backend.failure ?? {
      code: "exited_early",
      message: "The local service stopped unexpectedly.",
      hint: "Check the logs for details, then retry.",
      exitCode: null,
      stderrTail: [],
    };
    return (
      <FailureScreen
        state={state}
        failure={failure}
        actionError={actionError}
        openingLogs={openingLogs}
        onRetry={handleRetry}
        onOpenLogs={handleOpenLogs}
        onQuit={handleQuit}
      />
    );
  }

  if (backend.phase === "ready") {
    const sidebar = (
      <Sidebar version={state.appVersion} activeView={view} onNavigate={setView} />
    );
    if (view === "telegram") {
      return (
        <div className="flex min-h-0 flex-1">
          {sidebar}
          <TelegramScreen
            status={telegramStatus}
            statusError={telegramError}
            onStatusChange={handleTelegramStatusChange}
            onRefreshStatus={refreshTelegramStatus}
            onBack={() => setView("dashboard")}
          />
        </div>
      );
    }
    if (view === "add") {
      return (
        <div className="flex min-h-0 flex-1">
          {sidebar}
          <AddLinksScreen
            onQueueChange={handleQueueChange}
            onOpenQueue={() => setView("queue")}
          />
        </div>
      );
    }
    if (view === "queue") {
      return (
        <div className="flex min-h-0 flex-1">
          {sidebar}
          <QueueScreen
            state={queueState}
            loadError={queueError}
            telegramConnected={telegramStatus?.connected === true}
            onQueueChange={handleQueueChange}
            onRefresh={refreshQueue}
            onOpenAddLinks={() => setView("add")}
            onOpenTelegram={() => setView("telegram")}
          />
        </div>
      );
    }
    if (view === "history") {
      return (
        <div className="flex min-h-0 flex-1">
          {sidebar}
          <HistoryScreen onOpenAddLinks={() => setView("add")} />
        </div>
      );
    }
    if (view === "settings") {
      return (
        <div className="flex min-h-0 flex-1">
          {sidebar}
          <SettingsScreen
            settings={settings}
            loadError={settingsError}
            onSettingsChange={handleSettingsChange}
            onReload={refreshSettings}
          />
        </div>
      );
    }
    return (
      <Dashboard
        state={state}
        telegramStatus={telegramStatus}
        telegramError={telegramError}
        queueState={queueState}
        queueError={queueError}
        dashboard={dashboard}
        dashboardError={dashboardError}
        dashboardLoading={dashboardLoading}
        actionError={actionError}
        openingLogs={openingLogs}
        onOpenLogs={handleOpenLogs}
        onQuit={handleQuit}
        onNavigate={setView}
        onRefreshTelegram={refreshTelegramStatus}
        onRefreshDashboard={refreshDashboard}
      />
    );
  }

  const title = backend.phase === "stopping" ? "Stopping TeleJoin Manager" : "Starting TeleJoin Manager";
  const detail =
    backend.phase === "stopping"
      ? "Shutting down the local service safely…"
      : "Starting the local service on this computer…";

  return <LoadingScreen title={title} detail={detail} />;
}
