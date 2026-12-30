import type { ReactNode } from "react";
import { ShieldCheck, TriangleAlert } from "lucide-react";

import type { BackendActionError } from "./types/telejoin";

export const HISTORY_EVENT_LABELS: Record<string, string> = {
  links_added: "Links added",
  queue_started: "Queue started",
  queue_paused: "Queue paused",
  queue_resumed: "Queue resumed",
  queue_stopped: "Queue stopped",
  item_retried: "Item retried",
  item_removed: "Item removed",
  completed_cleared: "Finished items cleared",
  item_recovered: "Item recovered",
  queue_recovered: "Queue recovered",
  queue_paused_on_shutdown: "Paused on exit",
  item_joined: "Joined",
  item_already_joined: "Already joined",
  item_approval_required: "Approval required",
  item_invalid: "Invalid link",
  item_expired: "Expired invite",
  item_failed: "Join failed",
  item_rate_limited: "Rate limited",
  queue_completed: "Queue completed",
  link_validated: "Link validated",
  link_override: "Link status override",
  link_removed: "Link removed",
  account_connected: "Account connected",
  account_disconnected: "Account disconnected",
  account_removed: "Account removed",
  account_verified: "Account verified",
  credentials_saved: "API credentials saved",
  credentials_deleted: "API credentials deleted",
  queue_batch_added: "Batch added to queue",
};

export function historyEventLabel(eventType: string): string {
  return HISTORY_EVENT_LABELS[eventType] ?? eventType.replace(/_/g, " ");
}

export function describeError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function formatTimestamp(value: string | null): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString();
}

export function localError(
  message: string,
  hint = "Check the form and try again."
): BackendActionError {
  return {
    code: "invalid_request",
    message,
    hint,
    retryAfter: null,
    status: 0,
  };
}

export function ErrorAlert({ error }: { error: BackendActionError }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-100"
    >
      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-medium text-rose-200">{error.message}</p>
        <p className="mt-1 text-xs leading-relaxed text-rose-200/75">{error.hint}</p>
        <p className="mt-1.5 font-mono text-[11px] text-rose-300/70">{error.code}</p>
      </div>
    </div>
  );
}

export function NoticeAlert({
  message,
  children,
}: {
  message: string;
  children?: ReactNode;
}) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-500/30 bg-sky-500/10 p-3.5 text-sm text-sky-100"
    >
      <span className="flex min-w-0 items-start gap-2.5 break-words">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-sky-300" aria-hidden="true" />
        <span className="min-w-0 break-words">{message}</span>
      </span>
      {children}
    </div>
  );
}

export function ScreenHeader({
  title,
  subtitle,
  right,
}: {
  title: string;
  subtitle: string;
  right?: ReactNode;
}) {
  return (
    <header className="flex items-center justify-between gap-4 border-b border-slate-800/80 px-6 py-4 sm:px-8">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-white">{title}</h1>
        <p className="text-xs text-slate-500">{subtitle}</p>
      </div>
      {right}
    </header>
  );
}

export function StatPill({
  label,
  value,
  tone = "slate",
}: {
  label: string;
  value: number;
  tone?: "slate" | "sky" | "emerald" | "amber" | "rose";
}) {
  const toneClass = {
    slate: "border-slate-700/80 bg-slate-900/70 text-slate-300",
    sky: "border-sky-500/30 bg-sky-500/10 text-sky-200",
    emerald: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
    amber: "border-amber-500/30 bg-amber-500/10 text-amber-200",
    rose: "border-rose-500/30 bg-rose-500/10 text-rose-200",
  }[tone];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${toneClass}`}
    >
      {label}
      <span className="font-mono font-semibold">{value}</span>
    </span>
  );
}
