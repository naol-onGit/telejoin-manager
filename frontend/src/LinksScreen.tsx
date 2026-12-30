import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Copy,
  Link2,
  LoaderCircle,
  Pencil,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";

import type {
  BackendActionError,
  CollectedLinkAddResult,
  CollectedLinkExtractResult,
  CollectedLinkListPage,
  CollectedLinkRecord,
  CollectedLinkReviewEntry,
  CollectedLinkReviewStatus,
  CollectedLinkStatus,
  LinkAccessRequirement,
} from "./types/telejoin";
import {
  ErrorAlert,
  NoticeAlert,
  ScreenHeader,
  StatPill,
  describeError,
  formatTimestamp,
  localError,
} from "./ui";

const PAGE_SIZE = 50;

const COLLECTED_STATUSES: Array<{ value: CollectedLinkStatus; label: string }> = [
  { value: "pending_validation", label: "Needs validation" },
  { value: "active", label: "Active" },
  { value: "approval_pending", label: "Approval pending" },
  { value: "joined", label: "Joined" },
  { value: "already_member", label: "Already member" },
  { value: "expired", label: "Expired" },
  { value: "invalid", label: "Invalid" },
  { value: "failed", label: "Failed" },
  { value: "rate_limited", label: "Rate limited" },
];

const STATUS_LABELS: Record<string, string> = Object.fromEntries(
  COLLECTED_STATUSES.map((item) => [item.value, item.label])
);

function statusLabel(value: string): string {
  return STATUS_LABELS[value] ?? value.replace(/_/g, " ");
}

function statusClass(value: string): string {
  switch (value) {
    case "active":
    case "joined":
      return "border-emerald-500/30 bg-emerald-500/10 text-emerald-200";
    case "approval_pending":
    case "pending_validation":
      return "border-sky-500/30 bg-sky-500/10 text-sky-200";
    case "already_member":
      return "border-indigo-500/30 bg-indigo-500/10 text-indigo-200";
    case "rate_limited":
    case "failed":
    case "expired":
      return "border-amber-500/30 bg-amber-500/10 text-amber-200";
    case "invalid":
      return "border-rose-500/30 bg-rose-500/10 text-rose-200";
    default:
      return "border-slate-700 bg-slate-900/70 text-slate-300";
  }
}

const ACCESS_LABELS: Record<LinkAccessRequirement, string> = {
  direct: "Direct join",
  approval_required: "Approval required",
  unknown: "Unknown access",
};

const REVIEW_META: Record<
  CollectedLinkReviewStatus,
  { label: string; className: string }
> = {
  ready: {
    label: "Ready",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
  },
  added: {
    label: "Added",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
  },
  duplicate_library: {
    label: "Already in library",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
  duplicate_batch: {
    label: "Duplicate in batch",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
  invalid: {
    label: "Invalid",
    className: "border-rose-500/30 bg-rose-500/10 text-rose-200",
  },
};

interface AppliedFilters {
  status: string;
  access: "" | LinkAccessRequirement;
  search: string;
  includeRemoved: boolean;
}

const EMPTY_FILTERS: AppliedFilters = {
  status: "",
  access: "",
  search: "",
  includeRemoved: false,
};

function bridgeError(cause: unknown): BackendActionError {
  return {
    code: "bridge_error",
    message: describeError(cause),
    hint: "Restart TeleJoin Manager and try again.",
    retryAfter: null,
    status: 0,
  };
}

function ReviewEntries({ entries }: { entries: CollectedLinkReviewEntry[] }) {
  return (
    <ul className="mt-3 divide-y divide-slate-800/70 overflow-hidden rounded-xl border border-slate-800 bg-slate-950/40">
      {entries.map((entry) => {
        const meta = REVIEW_META[entry.status];
        return (
          <li
            key={`${entry.index}-${entry.status}`}
            className="flex flex-wrap items-start justify-between gap-3 px-4 py-3"
          >
            <div className="flex min-w-0 items-start gap-3">
              <span className="mt-0.5 w-6 shrink-0 text-right font-mono text-xs text-slate-500">
                {entry.index}
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="break-all font-mono text-sm text-slate-100">{entry.display}</span>
                  {entry.linkType && (
                    <span className="rounded-md border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">
                      {entry.linkType === "public_username" ? "Public" : "Private"}
                    </span>
                  )}
                </div>
                {entry.errorMessage && (
                  <p className="mt-1 text-xs leading-relaxed text-rose-200/80">{entry.errorMessage}</p>
                )}
              </div>
            </div>
            <span
              className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${meta.className}`}
            >
              {meta.label}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function ExtractSummaryView({ result }: { result: CollectedLinkExtractResult }) {
  const { summary } = result;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatPill label="Ready to add" value={summary.ready} tone="emerald" />
      <StatPill label="In library" value={summary.duplicateLibrary} tone="amber" />
      <StatPill label="Duplicate in batch" value={summary.duplicateBatch} tone="amber" />
      <StatPill label="Invalid" value={summary.invalid} tone="rose" />
    </div>
  );
}

function AddSummaryView({ result }: { result: CollectedLinkAddResult }) {
  const { summary } = result;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatPill label="Added" value={summary.added} tone="emerald" />
      <StatPill label="Already in library" value={summary.duplicateLibrary} tone="amber" />
      <StatPill label="Duplicate in batch" value={summary.duplicateBatch} tone="amber" />
      <StatPill label="Invalid" value={summary.invalid} tone="rose" />
    </div>
  );
}

export default function LinksScreen({
  accountId,
  readOnly = false,
}: {
  accountId: number;
  readOnly?: boolean;
}) {
  const [text, setText] = useState("");
  const [extracted, setExtracted] = useState<CollectedLinkExtractResult | null>(null);
  const [added, setAdded] = useState<CollectedLinkAddResult | null>(null);
  const [extractBusy, setExtractBusy] = useState<"extract" | "add" | null>(null);
  const [extractError, setExtractError] = useState<BackendActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [page, setPage] = useState<CollectedLinkListPage | null>(null);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState<BackendActionError | null>(null);
  const [searchDraft, setSearchDraft] = useState("");
  const [statusDraft, setStatusDraft] = useState("");
  const [accessDraft, setAccessDraft] = useState<"" | LinkAccessRequirement>("");
  const [removedDraft, setRemovedDraft] = useState(false);
  const [applied, setApplied] = useState<AppliedFilters>(EMPTY_FILTERS);
  const [offset, setOffset] = useState(0);
  const [reloadToken, setReloadToken] = useState(0);

  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [actionError, setActionError] = useState<BackendActionError | null>(null);
  const [removeConfirmId, setRemoveConfirmId] = useState<number | null>(null);
  const [overrideLinkId, setOverrideLinkId] = useState<number | null>(null);
  const [overrideStatus, setOverrideStatus] = useState<CollectedLinkStatus | "">("");
  const [overrideNote, setOverrideNote] = useState("");

  useEffect(() => {
    let active = true;
    const links = window.telejoin?.links;
    if (!links) {
      setListError(localError("The desktop bridge is unavailable."));
      setListLoading(false);
      return;
    }
    setListLoading(true);
    links
      .list(accountId, {
        status: applied.status || undefined,
        accessRequirement: applied.access || undefined,
        search: applied.search || undefined,
        includeRemoved: applied.includeRemoved,
        limit: PAGE_SIZE,
        offset,
      })
      .then((result) => {
        if (!active) {
          return;
        }
        if (result.ok) {
          setPage(result.data);
          setListError(null);
        } else {
          setListError(result.error);
        }
      })
      .catch((cause: unknown) => {
        if (active) {
          setListError(bridgeError(cause));
        }
      })
      .finally(() => {
        if (active) {
          setListLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [accountId, applied, offset, reloadToken]);

  const refreshList = useCallback(() => {
    setReloadToken((value) => value + 1);
  }, []);

  const handleExtract = async (mode: "extract" | "add") => {
    const links = window.telejoin?.links;
    if (!links) {
      setExtractError(localError("The desktop bridge is unavailable."));
      return;
    }
    if (!text.trim()) {
      setExtractError(localError("Paste at least one Telegram link first."));
      return;
    }
    setExtractBusy(mode);
    setExtractError(null);
    setNotice(null);
    try {
      if (mode === "extract") {
        const result = await links.extract(accountId, text);
        if (!result.ok) {
          setExtractError(result.error);
          return;
        }
        setExtracted(result.data);
        setAdded(null);
      } else {
        const result = await links.add(accountId, text);
        if (!result.ok) {
          setExtractError(result.error);
          return;
        }
        setAdded(result.data);
        setExtracted(null);
        setNotice(
          `Added ${result.data.summary.added} link${
            result.data.summary.added === 1 ? "" : "s"
          } to the link library.`
        );
        setOffset(0);
        refreshList();
      }
    } catch (cause) {
      setExtractError(bridgeError(cause));
    } finally {
      setExtractBusy(null);
    }
  };

  const applyFilters = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setApplied({
      status: statusDraft,
      access: accessDraft,
      search: searchDraft.trim().slice(0, 120),
      includeRemoved: removedDraft,
    });
    setOffset(0);
  };

  const resetFilters = () => {
    setSearchDraft("");
    setStatusDraft("");
    setAccessDraft("");
    setRemovedDraft(false);
    setApplied(EMPTY_FILTERS);
    setOffset(0);
  };

  const runRowAction = async (
    link: CollectedLinkRecord,
    operation: (
      links: NonNullable<Window["telejoin"]>["links"]
    ) => Promise<
      | { ok: true; data: CollectedLinkRecord | { linkId: number; copied: boolean } }
      | { ok: false; error: BackendActionError }
    >,
    onSuccess: (data: CollectedLinkRecord | { linkId: number; copied: boolean }) => void
  ) => {
    const links = window.telejoin?.links;
    if (!links) {
      setActionError(localError("The desktop bridge is unavailable."));
      return;
    }
    setRowBusy(link.id);
    setActionError(null);
    setNotice(null);
    try {
      const result = await operation(links);
      if (!result.ok) {
        setActionError(result.error);
        return;
      }
      onSuccess(result.data);
    } catch (cause) {
      setActionError(bridgeError(cause));
    } finally {
      setRowBusy(null);
    }
  };

  const replaceLink = (updated: CollectedLinkRecord) => {
    setPage((current) =>
      current
        ? {
            ...current,
            links: current.links.map((item) => (item.id === updated.id ? updated : item)),
          }
        : current
    );
  };

  const handleValidate = (link: CollectedLinkRecord) => {
    void runRowAction(
      link,
      (links) => links.validate(accountId, link.id),
      (data) => {
        if ("id" in data) {
          replaceLink(data);
          setNotice(`Validated ${link.display}: ${statusLabel(data.effectiveStatus)}.`);
          refreshList();
        }
      }
    );
  };

  const handleCopy = (link: CollectedLinkRecord) => {
    void runRowAction(
      link,
      (links) => links.copy(accountId, link.id),
      (data) => {
        if ("copied" in data && data.copied) {
          setNotice(`Copied ${link.display} to the clipboard.`);
        }
      }
    );
  };

  const handleRemove = (link: CollectedLinkRecord) => {
    void runRowAction(
      link,
      (links) => links.remove(accountId, link.id),
      () => {
        setRemoveConfirmId(null);
        setNotice(`Removed ${link.display} from the library.`);
        refreshList();
      }
    );
  };

  const openOverride = (link: CollectedLinkRecord) => {
    setOverrideLinkId(link.id);
    setOverrideStatus((link.manualOverrideStatus as CollectedLinkStatus | null) ?? "");
    setOverrideNote(link.manualOverrideNote ?? "");
    setActionError(null);
  };

  const handleSaveOverride = (link: CollectedLinkRecord) => {
    void runRowAction(
      link,
      (links) =>
        links.override(accountId, link.id, {
          status: overrideStatus === "" ? null : overrideStatus,
          note: overrideNote.trim() || null,
        }),
      (data) => {
        if ("id" in data) {
          replaceLink(data);
          setOverrideLinkId(null);
          setNotice(
            data.manualOverrideStatus
              ? `Manual status for ${link.display} set to ${statusLabel(data.manualOverrideStatus)}.`
              : `Manual status cleared for ${link.display}.`
          );
          refreshList();
        }
      }
    );
  };

  const handleClearOverride = (link: CollectedLinkRecord) => {
    void runRowAction(
      link,
      (links) => links.override(accountId, link.id, { status: null, note: null }),
      (data) => {
        if ("id" in data) {
          replaceLink(data);
          setOverrideLinkId(null);
          setNotice(`Manual status cleared for ${link.display}.`);
          refreshList();
        }
      }
    );
  };

  const total = page?.total ?? 0;
  const counts = page?.counts ?? {};
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      <ScreenHeader
        title="Link library"
        subtitle="Extract, store, validate, and review Telegram links for this account"
        right={
          <div className="inline-flex items-center gap-2 rounded-full border border-sky-500/30 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200">
            <Link2 className="h-3.5 w-3.5" aria-hidden="true" />
            {total} collected link{total === 1 ? "" : "s"}
          </div>
        }
      />

      <div className="space-y-6 p-6 sm:p-8">
        {notice && <NoticeAlert message={notice} />}
        {actionError && <ErrorAlert error={actionError} />}
        {readOnly && (
          <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-100">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>
              This is the read-only Legacy V1 data account. You can review and copy its collected
              links, but adding, validating, overriding, or removing links is disabled.
            </span>
          </div>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
              <Link2 className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-white">Add links to the library</h2>
              <p className="mt-0.5 text-sm text-slate-400">
                Paste message text or a list of links. Preview first, then add them to this
                account&apos;s library. Private invite details are masked.
              </p>
            </div>
          </div>

          <label htmlFor="links-text" className="sr-only">
            Telegram links
          </label>
          <textarea
            id="links-text"
            value={text}
            onChange={(event) => {
              setText(event.target.value);
              setExtracted(null);
              setAdded(null);
              setExtractError(null);
            }}
            disabled={extractBusy !== null || readOnly}
            rows={5}
            maxLength={120000}
            placeholder="https://t.me/community_name&#10;https://t.me/+••••••••••••"
            className="mt-4 w-full resize-y rounded-xl border border-slate-700 bg-slate-950/70 p-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
          />

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void handleExtract("extract")}
              disabled={extractBusy !== null || readOnly}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
            >
              {extractBusy === "extract" ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <Search className="h-4 w-4" aria-hidden="true" />
              )}
              {extractBusy === "extract" ? "Extracting…" : "Extract preview"}
            </button>
            <button
              type="button"
              onClick={() => void handleExtract("add")}
              disabled={extractBusy !== null || readOnly}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-wait disabled:opacity-60"
            >
              {extractBusy === "add" ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <CircleCheck className="h-4 w-4" aria-hidden="true" />
              )}
              {extractBusy === "add" ? "Adding…" : "Add to library"}
            </button>
            <button
              type="button"
              onClick={() => {
                setText("");
                setExtracted(null);
                setAdded(null);
                setExtractError(null);
              }}
              disabled={extractBusy !== null || text.length === 0}
              className="inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-200 disabled:opacity-40"
            >
              <X className="h-4 w-4" aria-hidden="true" />
              Clear
            </button>
          </div>

          {extractError && (
            <div className="mt-4">
              <ErrorAlert error={extractError} />
            </div>
          )}

          {extracted && (
            <div className="mt-4">
              <ExtractSummaryView result={extracted} />
              {extracted.entries.length > 0 && <ReviewEntries entries={extracted.entries} />}
            </div>
          )}

          {added && (
            <div className="mt-4">
              <AddSummaryView result={added} />
              {added.entries.length > 0 && <ReviewEntries entries={added.entries} />}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white">Collected links</h2>
              <p className="mt-0.5 text-sm text-slate-400">
                Validate links with Telegram, adjust manual status overrides, copy, or remove them.
              </p>
            </div>
            <button
              type="button"
              onClick={refreshList}
              disabled={listLoading}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-2 text-xs font-medium text-slate-100 transition hover:bg-slate-800 disabled:cursor-wait disabled:opacity-60"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${listLoading ? "animate-spin" : ""}`}
                aria-hidden="true"
              />
              Refresh
            </button>
          </div>

          <div className="mt-4 flex flex-wrap gap-2">
            {COLLECTED_STATUSES.map((item) => (
              <StatPill
                key={item.value}
                label={item.label}
                value={counts[item.value] ?? 0}
                tone={
                  item.value === "active" || item.value === "joined"
                    ? "emerald"
                    : item.value === "invalid"
                      ? "rose"
                      : item.value === "pending_validation"
                        ? "sky"
                        : "slate"
                }
              />
            ))}
          </div>

          <form onSubmit={applyFilters} className="mt-4 flex flex-wrap items-end gap-3">
            <div className="min-w-[200px] flex-1">
              <label htmlFor="links-search" className="mb-1.5 block text-xs font-medium text-slate-400">
                Search
              </label>
              <input
                id="links-search"
                type="search"
                value={searchDraft}
                maxLength={120}
                onChange={(event) => setSearchDraft(event.target.value)}
                placeholder="Username, community, or note"
                className="w-full rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
              />
            </div>
            <div>
              <label htmlFor="links-status" className="mb-1.5 block text-xs font-medium text-slate-400">
                Effective status
              </label>
              <select
                id="links-status"
                value={statusDraft}
                onChange={(event) => setStatusDraft(event.target.value)}
                className="rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
              >
                <option value="">All statuses</option>
                {COLLECTED_STATUSES.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="links-access" className="mb-1.5 block text-xs font-medium text-slate-400">
                Access
              </label>
              <select
                id="links-access"
                value={accessDraft}
                onChange={(event) => setAccessDraft(event.target.value as "" | LinkAccessRequirement)}
                className="rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30"
              >
                <option value="">Any access</option>
                <option value="direct">Direct join</option>
                <option value="approval_required">Approval required</option>
                <option value="unknown">Unknown</option>
              </select>
            </div>
            <label className="flex cursor-pointer items-center gap-2 pb-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={removedDraft}
                onChange={(event) => setRemovedDraft(event.target.checked)}
                className="h-4 w-4 rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-400"
              />
              Include removed
            </label>
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300"
            >
              <Search className="h-4 w-4" aria-hidden="true" />
              Apply
            </button>
            <button
              type="button"
              onClick={resetFilters}
              className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800"
            >
              Reset
            </button>
          </form>

          {listError && (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <ErrorAlert error={listError} />
              <button
                type="button"
                onClick={refreshList}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-800"
              >
                Retry
              </button>
            </div>
          )}

          {listLoading && !page && (
            <div className="mt-4 flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/40 p-4 text-sm text-slate-400">
              <LoaderCircle className="h-4 w-4 animate-spin text-sky-400" aria-hidden="true" />
              Loading collected links…
            </div>
          )}

          {page && page.links.length === 0 && !listError && (
            <div className="mt-4 rounded-xl border border-dashed border-slate-700 bg-slate-950/40 p-6 text-center">
              <Link2 className="mx-auto h-8 w-8 text-slate-600" aria-hidden="true" />
              <p className="mt-2 text-sm font-medium text-slate-300">No collected links match</p>
              <p className="mt-1 text-xs text-slate-500">
                Paste links above and choose &quot;Add to library&quot;, or adjust the filters.
              </p>
            </div>
          )}

          {page && page.links.length > 0 && (
            <ul className="mt-4 space-y-3">
              {page.links.map((link) => {
                const busy = rowBusy === link.id;
                const editingOverride = overrideLinkId === link.id;
                const confirmingRemove = removeConfirmId === link.id;
                return (
                  <li
                    key={link.id}
                    className="rounded-xl border border-slate-800 bg-slate-950/40 p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="break-all font-mono text-sm text-slate-100">
                            {link.display}
                          </span>
                          <span className="rounded-md border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">
                            {link.linkType === "public_username" ? "Public" : "Private"}
                          </span>
                          <span
                            className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${statusClass(
                              link.effectiveStatus
                            )}`}
                          >
                            {statusLabel(link.effectiveStatus)}
                          </span>
                          <span className="rounded-full border border-slate-700 bg-slate-900/70 px-2 py-0.5 text-[11px] text-slate-300">
                            {ACCESS_LABELS[link.accessRequirement] ?? link.accessRequirement}
                          </span>
                          {link.manualOverrideStatus && (
                            <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200">
                              Manual override
                            </span>
                          )}
                          {link.removedAt && (
                            <span className="rounded-full border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-[11px] text-rose-200">
                              Removed
                            </span>
                          )}
                        </div>
                        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                          <span>
                            Recorded status:{" "}
                            <span className="text-slate-300">{statusLabel(link.status)}</span>
                          </span>
                          <span>
                            Last validated:{" "}
                            <span className="text-slate-300">
                              {formatTimestamp(link.lastValidatedAt)}
                            </span>
                          </span>
                          <span>
                            Added: <span className="text-slate-300">{formatTimestamp(link.addedAt)}</span>
                          </span>
                          {link.communityName && (
                            <span>
                              Community:{" "}
                              <span className="text-slate-300">{link.communityName}</span>
                            </span>
                          )}
                        </div>
                        {link.validationEvidenceMessage && (
                          <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                            {link.validationEvidenceMessage}
                          </p>
                        )}
                        {link.manualOverrideStatus && (
                          <p className="mt-1.5 text-xs leading-relaxed text-amber-200/80">
                            Manual override: {statusLabel(link.manualOverrideStatus)} ·{" "}
                            {formatTimestamp(link.manualOverrideAt)}
                            {link.manualOverrideNote ? ` — ${link.manualOverrideNote}` : ""}
                          </p>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleValidate(link)}
                          disabled={busy || readOnly || Boolean(link.removedAt)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-50"
                        >
                          {busy ? (
                            <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                          ) : (
                            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          Validate
                        </button>
                        <button
                          type="button"
                          onClick={() => handleCopy(link)}
                          disabled={busy || Boolean(link.removedAt)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-50"
                        >
                          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                          Copy
                        </button>
                        <button
                          type="button"
                          onClick={() => openOverride(link)}
                          disabled={busy || readOnly || Boolean(link.removedAt)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-50"
                        >
                          <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                          Override
                        </button>
                        <button
                          type="button"
                          onClick={() => setRemoveConfirmId(link.id)}
                          disabled={busy || readOnly || Boolean(link.removedAt)}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Remove
                        </button>
                      </div>
                    </div>

                    {editingOverride && (
                      <div className="mt-3 rounded-xl border border-slate-700 bg-slate-900/70 p-3.5">
                        <div className="grid gap-3 sm:grid-cols-[220px_1fr]">
                          <div>
                            <label
                              htmlFor={`override-status-${link.id}`}
                              className="mb-1.5 block text-xs font-medium text-slate-400"
                            >
                              Manual status
                            </label>
                            <select
                              id={`override-status-${link.id}`}
                              value={overrideStatus}
                              onChange={(event) =>
                                setOverrideStatus(event.target.value as CollectedLinkStatus | "")
                              }
                              disabled={busy}
                              className="w-full rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                            >
                              <option value="">No override (clear)</option>
                              {COLLECTED_STATUSES.map((item) => (
                                <option key={item.value} value={item.value}>
                                  {item.label}
                                </option>
                              ))}
                            </select>
                          </div>
                          <div>
                            <label
                              htmlFor={`override-note-${link.id}`}
                              className="mb-1.5 block text-xs font-medium text-slate-400"
                            >
                              Note (optional, up to 500 characters)
                            </label>
                            <input
                              id={`override-note-${link.id}`}
                              type="text"
                              value={overrideNote}
                              maxLength={500}
                              onChange={(event) => setOverrideNote(event.target.value)}
                              disabled={busy}
                              placeholder="Why are you overriding this link's status?"
                              className="w-full rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                            />
                          </div>
                        </div>
                        <div className="mt-3 flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => handleSaveOverride(link)}
                            disabled={busy}
                            className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-sky-400 disabled:cursor-wait disabled:opacity-60"
                          >
                            {busy && <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                            Save override
                          </button>
                          <button
                            type="button"
                            onClick={() => handleClearOverride(link)}
                            disabled={busy || !link.manualOverrideStatus}
                            className="rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-40"
                          >
                            Clear override
                          </button>
                          <button
                            type="button"
                            onClick={() => setOverrideLinkId(null)}
                            disabled={busy}
                            className="rounded-xl px-3 py-1.5 text-xs font-medium text-slate-400 transition hover:bg-slate-800/60 hover:text-slate-200 disabled:opacity-40"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}

                    {confirmingRemove && (
                      <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/5 p-3.5">
                        <p className="text-sm font-medium text-rose-200">
                          Remove {link.display} from the library?
                        </p>
                        <p className="mt-1 text-xs leading-relaxed text-slate-400">
                          The link is hidden from the library, but its queue and history records are
                          preserved.
                        </p>
                        <div className="mt-3 flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => handleRemove(link)}
                            disabled={busy}
                            className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-rose-400 disabled:cursor-wait disabled:opacity-60"
                          >
                            {busy && <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                            Remove link
                          </button>
                          <button
                            type="button"
                            onClick={() => setRemoveConfirmId(null)}
                            disabled={busy}
                            className="rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-60"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500">
            <span>
              {total === 0 ? "No links" : `Showing ${from}–${to} of ${total}`}
              {listLoading && page && (
                <LoaderCircle
                  className="ml-2 inline h-3.5 w-3.5 animate-spin text-sky-400"
                  aria-hidden="true"
                />
              )}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
                disabled={offset === 0 || listLoading}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                Previous
              </button>
              <button
                type="button"
                onClick={() => setOffset(offset + PAGE_SIZE)}
                disabled={offset + PAGE_SIZE >= total || listLoading}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </div>
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex items-center gap-2.5">
            <TriangleAlert className="h-4 w-4 text-amber-300" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-white">Private invite handling</h3>
          </div>
          <p className="mt-3 text-sm leading-relaxed text-slate-400">
            Private invite links are stored encrypted and shown masked in the library, history, and
            exports. Use Copy to place the real link on the clipboard without displaying it in the
            interface.
          </p>
        </section>
      </div>
    </main>
  );
}
