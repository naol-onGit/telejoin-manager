import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  Clock,
  FileDown,
  History,
  LoaderCircle,
  Plus,
  RefreshCw,
  Search,
  TriangleAlert,
  X,
} from "lucide-react";

import type {
  BackendActionError,
  HistoryExportInput,
  HistoryEvent,
  SavedExport,
} from "./types/telejoin";
import {
  ErrorAlert,
  HISTORY_EVENT_LABELS,
  NoticeAlert,
  ScreenHeader,
  describeError,
  formatTimestamp,
  historyEventLabel,
} from "./ui";

const PAGE_SIZE = 50;
const MAX_REFRESH_LIMIT = 200;
const MAX_SEARCH_LENGTH = 120;
const MAX_EXPORT_ROWS = 10_000;

const FILTER_EVENT_TYPES = Object.keys(HISTORY_EVENT_LABELS).sort((a, b) =>
  HISTORY_EVENT_LABELS[a].localeCompare(HISTORY_EVENT_LABELS[b])
);

type LoadMode = "initial" | "refresh" | "more" | "search";

interface HistoryFilters {
  query: string;
  eventType: string;
}

const EMPTY_FILTERS: HistoryFilters = { query: "", eventType: "" };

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

function detailChips(details: Record<string, unknown> | null): string[] {
  if (!details) {
    return [];
  }
  const chips: string[] = [];
  for (const [key, value] of Object.entries(details)) {
    if (key === "item_ids" || value === null || value === undefined) {
      continue;
    }
    if (typeof value === "object") {
      continue;
    }
    chips.push(`${key.replace(/_/g, " ")}: ${String(value)}`);
    if (chips.length >= 4) {
      break;
    }
  }
  return chips;
}

function EventRow({ event }: { event: HistoryEvent }) {
  const chips = detailChips(event.details);
  return (
    <li className="flex gap-4 px-4 py-4 sm:px-5">
      <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-slate-950/60 text-sky-400">
        <Clock className="h-4 w-4" aria-hidden="true" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2.5 py-0.5 text-[11px] font-medium text-sky-200">
              {historyEventLabel(event.eventType)}
            </span>
            {event.queueId !== null && (
              <span className="text-[11px] text-slate-500">Queue #{event.queueId}</span>
            )}
            {event.queueItemId !== null && (
              <span className="text-[11px] text-slate-500">Item #{event.queueItemId}</span>
            )}
          </div>
          <time className="shrink-0 text-xs text-slate-500" dateTime={event.createdAt}>
            {formatTimestamp(event.createdAt)}
          </time>
        </div>
        <p className="mt-1.5 text-sm leading-relaxed text-slate-200">{event.message}</p>
        {chips.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {chips.map((chip) => (
              <span
                key={chip}
                className="rounded-md border border-slate-800 bg-slate-950/50 px-2 py-0.5 font-mono text-[11px] text-slate-400"
              >
                {chip}
              </span>
            ))}
          </div>
        )}
      </div>
    </li>
  );
}

export default function HistoryScreen({
  onOpenAddLinks,
  accountId = null,
}: {
  onOpenAddLinks: () => void;
  accountId?: number | null;
}) {
  const [events, setEvents] = useState<HistoryEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState<LoadMode | null>("initial");
  const [error, setError] = useState<string | null>(null);
  const [searchDraft, setSearchDraft] = useState("");
  const [eventTypeDraft, setEventTypeDraft] = useState("");
  const [applied, setApplied] = useState<HistoryFilters>(EMPTY_FILTERS);
  const [confirmExportOpen, setConfirmExportOpen] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<BackendActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const requestIdRef = useRef(0);

  const fetchPage = useCallback(
    async (
      offset: number,
      limit: number,
      mode: LoadMode,
      filters: HistoryFilters
    ): Promise<void> => {
      const history = window.telejoin?.history;
      if (!history) {
        setError("The desktop bridge is unavailable. Restart TeleJoin Manager and try again.");
        setLoaded(true);
        setLoading(null);
        return;
      }
      const requestId = requestIdRef.current + 1;
      requestIdRef.current = requestId;
      setLoading(mode);
      try {
        const query = {
          limit,
          offset,
          query: filters.query || undefined,
          eventType: filters.eventType || undefined,
        };
        const result =
          typeof accountId === "number"
            ? await history.listAccount(accountId, query)
            : await history.list(query);
        if (requestIdRef.current !== requestId) {
          return;
        }
        if (result.ok) {
          setEvents((previous) =>
            mode === "more" ? [...previous, ...result.data.events] : result.data.events
          );
          setTotal(result.data.total);
          setError(null);
        } else {
          setError(result.error.message);
        }
      } catch (cause) {
        if (requestIdRef.current === requestId) {
          setError(describeError(cause));
        }
      } finally {
        if (requestIdRef.current === requestId) {
          setLoaded(true);
          setLoading(null);
        }
      }
    },
    [accountId]
  );

  useEffect(() => {
    setEvents([]);
    setTotal(0);
    setLoaded(false);
    setSearchDraft("");
    setEventTypeDraft("");
    setApplied(EMPTY_FILTERS);
    setNotice(null);
    void fetchPage(0, PAGE_SIZE, "initial", EMPTY_FILTERS);
  }, [fetchPage]);

  const handleRefresh = (): void => {
    const limit = Math.min(MAX_REFRESH_LIMIT, Math.max(PAGE_SIZE, events.length));
    void fetchPage(0, limit, "refresh", applied);
  };

  const handleSearch = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const next: HistoryFilters = {
      query: searchDraft.trim().slice(0, MAX_SEARCH_LENGTH),
      eventType: eventTypeDraft,
    };
    setApplied(next);
    setNotice(null);
    void fetchPage(0, PAGE_SIZE, "search", next);
  };

  const handleClearFilters = (): void => {
    setSearchDraft("");
    setEventTypeDraft("");
    setApplied(EMPTY_FILTERS);
    setNotice(null);
    void fetchPage(0, PAGE_SIZE, "search", EMPTY_FILTERS);
  };

  const handleLoadMore = (): void => {
    if (loading !== null || events.length >= total) {
      return;
    }
    void fetchPage(events.length, PAGE_SIZE, "more", applied);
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
    const history = window.telejoin?.history;
    if (!history) {
      setExportError(BRIDGE_ERROR);
      return;
    }
    setExporting(true);
    setExportError(null);
    setNotice(null);
    try {
      const input: HistoryExportInput = {
        confirmed: true,
        query: applied.query || null,
        eventType: applied.eventType || null,
      };
      const result =
        typeof accountId === "number"
          ? await history.exportAccountCsv(accountId, input)
          : await history.exportCsv(input);
      if (!result.ok) {
        setExportError(result.error);
        return;
      }
      const saved: SavedExport = result.data;
      setConfirmExportOpen(false);
      if (saved.saved) {
        const truncated = saved.truncated
          ? ` Only the first ${MAX_EXPORT_ROWS.toLocaleString()} matching events were included.`
          : "";
        setNotice(
          `Saved ${saved.rowCount.toLocaleString()} history row${
            saved.rowCount === 1 ? "" : "s"
          } to ${saved.filePath ?? "the selected folder"}.${truncated}`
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

  const working = loading !== null;
  const hasDraftFilters = searchDraft.trim().length > 0 || eventTypeDraft.length > 0;
  const hasAppliedFilters = applied.query.length > 0 || applied.eventType.length > 0;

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
            aria-labelledby="history-export-title"
            aria-describedby="history-export-description"
            className="w-full max-w-lg rounded-2xl border border-amber-500/40 bg-slate-900 p-6 shadow-2xl"
          >
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30">
                <FileDown className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 id="history-export-title" className="text-lg font-semibold text-white">
                  Export history to CSV?
                </h2>
                <p
                  id="history-export-description"
                  className="mt-1 text-sm leading-relaxed text-slate-400"
                >
                  TeleJoin Manager will ask where to save a plaintext CSV file on this computer,
                  outside the application data folder.
                </p>
              </div>
            </div>

            <div className="mt-4 space-y-2 rounded-xl border border-amber-500/25 bg-amber-500/10 p-3.5 text-xs leading-relaxed text-amber-100">
              <p>
                Anyone with access to the saved file can read your activity history. Private invite
                codes are never recorded in activity history, so they are not included in this
                export.
              </p>
              <p>
                {hasAppliedFilters ? (
                  <>
                    Only events matching the current filters are exported
                    {applied.query ? ` (search: “${applied.query}”)` : ""}
                    {applied.eventType
                      ? ` (event: ${historyEventLabel(applied.eventType)})`
                      : ""}
                    .
                  </>
                ) : (
                  "All recorded activity events are included."
                )}{" "}
                Up to {MAX_EXPORT_ROWS.toLocaleString()} rows are exported, newest first.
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

      <ScreenHeader
        title="History"
        subtitle="Search, filter, export, and review local queue activity"
        right={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={openExportDialog}
              disabled={working || exporting}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
            >
              <FileDown className="h-4 w-4" aria-hidden="true" />
              Export CSV
            </button>
            <button
              type="button"
              onClick={handleRefresh}
              disabled={working}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
            >
              <RefreshCw
                className={`h-4 w-4 ${loading === "refresh" ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </button>
          </div>
        }
      />

      <div className="mx-auto w-full max-w-4xl space-y-5 p-6 sm:p-8">
        {notice && <NoticeAlert message={notice} />}
        {error && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-200">
            <span className="flex items-start gap-2">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              {error}
            </span>
            <button
              type="button"
              onClick={handleRefresh}
              disabled={working}
              className="rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10 disabled:opacity-60"
            >
              Retry
            </button>
          </div>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 shadow-lg sm:p-5">
          <form onSubmit={handleSearch} className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="min-w-0 flex-1">
              <label
                htmlFor="history-search"
                className="mb-1.5 block text-xs font-medium uppercase tracking-wide text-slate-500"
              >
                Search activity
              </label>
              <div className="relative">
                <Search
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                  aria-hidden="true"
                />
                <input
                  id="history-search"
                  type="search"
                  value={searchDraft}
                  onChange={(event) => setSearchDraft(event.target.value)}
                  maxLength={MAX_SEARCH_LENGTH}
                  placeholder="Message, event type, details…"
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500/60 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                />
              </div>
            </div>
            <div className="w-full sm:w-56">
              <label
                htmlFor="history-event-type"
                className="mb-1.5 block text-xs font-medium uppercase tracking-wide text-slate-500"
              >
                Event type
              </label>
              <select
                id="history-event-type"
                value={eventTypeDraft}
                onChange={(event) => setEventTypeDraft(event.target.value)}
                className="w-full rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2.5 text-sm text-slate-100 focus:border-sky-500/60 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
              >
                <option value="">All event types</option>
                {FILTER_EVENT_TYPES.map((eventType) => (
                  <option key={eventType} value={eventType}>
                    {HISTORY_EVENT_LABELS[eventType]}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="submit"
                disabled={working}
                className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
              >
                {loading === "search" ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Search className="h-4 w-4" aria-hidden="true" />
                )}
                Search
              </button>
              {(hasDraftFilters || hasAppliedFilters) && (
                <button
                  type="button"
                  onClick={handleClearFilters}
                  disabled={working}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                  Clear
                </button>
              )}
            </div>
          </form>
          {hasAppliedFilters && (
            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-800/70 pt-3 text-xs text-slate-500">
              <span>Active filters:</span>
              {applied.query && (
                <span className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2.5 py-0.5 text-sky-200">
                  Search: {applied.query}
                </span>
              )}
              {applied.eventType && (
                <span className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2.5 py-0.5 text-sky-200">
                  Event: {historyEventLabel(applied.eventType)}
                </span>
              )}
            </div>
          )}
        </section>

        {!loaded && (
          <div className="flex items-center gap-2 rounded-2xl border border-slate-800 bg-slate-900/60 p-6 text-sm text-slate-400">
            <LoaderCircle className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
            Loading history…
          </div>
        )}

        {loaded && events.length === 0 && !error && (
          <section className="flex flex-col items-center gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-10 text-center shadow-lg">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
              <History className="h-6 w-6" aria-hidden="true" />
            </div>
            {hasAppliedFilters ? (
              <>
                <div className="space-y-1">
                  <h2 className="text-lg font-semibold text-white">No matching activity</h2>
                  <p className="max-w-md text-sm text-slate-400">
                    No history events match the current search and event type filters. Try a
                    different search or clear the filters.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={handleClearFilters}
                  disabled={working}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                  Clear filters
                </button>
              </>
            ) : (
              <>
                <div className="space-y-1">
                  <h2 className="text-lg font-semibold text-white">No activity yet</h2>
                  <p className="max-w-md text-sm text-slate-400">
                    Adding links, starting or pausing the queue, retrying or removing items, and
                    recovering after a restart are all recorded here on this computer.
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
              </>
            )}
          </section>
        )}

        {events.length > 0 && (
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/60 shadow-lg">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 px-5 py-4">
              <div>
                <h2 className="text-sm font-semibold text-white">Activity</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Newest first · private invite codes are never recorded
                </p>
              </div>
              <span className="text-xs text-slate-500">
                Showing {events.length} of {total} {hasAppliedFilters ? "matching " : ""}event
                {total === 1 ? "" : "s"}
              </span>
            </div>
            <ul className="divide-y divide-slate-800/70">
              {events.map((event) => (
                <EventRow key={event.id} event={event} />
              ))}
            </ul>
            {events.length < total && (
              <div className="flex justify-center border-t border-slate-800/80 px-5 py-4">
                <button
                  type="button"
                  onClick={handleLoadMore}
                  disabled={working}
                  className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                >
                  {loading === "more" && (
                    <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                  )}
                  {loading === "more" ? "Loading…" : "Load more"}
                </button>
              </div>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
