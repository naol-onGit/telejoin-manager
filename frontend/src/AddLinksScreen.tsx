import { useState, type ChangeEvent } from "react";
import {
  ArrowRight,
  CircleCheck,
  Link2,
  ListOrdered,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";

import type {
  BackendActionError,
  LinkAddResult,
  LinkPreview,
  LinkReviewEntry,
  LinkReviewStatus,
  QueueState,
  TeleJoinQueueApi,
} from "./types/telejoin";
import {
  ErrorAlert,
  NoticeAlert,
  ScreenHeader,
  StatPill,
  describeError,
  localError,
} from "./ui";

const MAX_BATCH = 50;

const REVIEW_STATUS_META: Record<LinkReviewStatus, { label: string; className: string }> = {
  ready: { label: "Ready", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200" },
  added: { label: "Added", className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200" },
  duplicate_batch: {
    label: "Duplicate in batch",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
  duplicate_queue: {
    label: "Already in queue",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
  },
  invalid: { label: "Invalid", className: "border-rose-500/30 bg-rose-500/10 text-rose-200" },
};

type ReviewOutcome =
  | { kind: "preview"; data: LinkPreview }
  | { kind: "added"; data: LinkAddResult };

function countEntries(text: string): number {
  return text.split(/[\s,;]+/).filter(Boolean).length;
}

function ReviewRow({ entry }: { entry: LinkReviewEntry }) {
  const meta = REVIEW_STATUS_META[entry.status];
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
      <div className="flex min-w-0 items-start gap-3">
        <span className="mt-0.5 w-6 shrink-0 text-right font-mono text-xs text-slate-500">
          {entry.index}
        </span>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="break-all font-mono text-sm text-slate-100">{entry.display}</span>
            {entry.kind && (
              <span className="rounded-md border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400">
                {entry.kind === "public_username" ? "Public" : "Private"}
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
}

function PreviewSummary({ preview }: { preview: LinkPreview }) {
  const { summary } = preview;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatPill label="Ready" value={summary.ready} tone="emerald" />
      <StatPill label="Duplicate in batch" value={summary.duplicateBatch} tone="amber" />
      <StatPill label="Already in queue" value={summary.duplicateQueue} tone="amber" />
      <StatPill label="Invalid" value={summary.invalid} tone="rose" />
    </div>
  );
}

function AddedSummary({ result }: { result: LinkAddResult }) {
  const { summary } = result;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatPill label="Added" value={summary.added} tone="emerald" />
      <StatPill label="Duplicate in batch" value={summary.duplicateBatch} tone="amber" />
      <StatPill label="Already in queue" value={summary.duplicateQueue} tone="amber" />
      <StatPill label="Invalid" value={summary.invalid} tone="rose" />
    </div>
  );
}

export default function AddLinksScreen({
  onQueueChange,
  onOpenQueue,
}: {
  onQueueChange: (state: QueueState) => void;
  onOpenQueue: () => void;
}) {
  const [text, setText] = useState("");
  const [outcome, setOutcome] = useState<ReviewOutcome | null>(null);
  const [busy, setBusy] = useState<"preview" | "add" | null>(null);
  const [error, setError] = useState<BackendActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const entries = countEntries(text);
  const overLimit = entries > MAX_BATCH;

  const run = async <T,>(
    operation: (queue: TeleJoinQueueApi) => Promise<
      { ok: true; data: T } | { ok: false; error: BackendActionError }
    >,
    onSuccess: (data: T) => void
  ): Promise<void> => {
    const queue = window.telejoin?.queue;
    if (!queue) {
      setError({
        code: "bridge_unavailable",
        message: "The desktop bridge is unavailable.",
        hint: "Restart TeleJoin Manager and try again.",
        retryAfter: null,
        status: 0,
      });
      return;
    }
    setError(null);
    try {
      const result = await operation(queue);
      if (result.ok) {
        onSuccess(result.data);
      } else {
        setError(result.error);
      }
    } catch (cause) {
      setError({
        code: "bridge_error",
        message: describeError(cause),
        hint: "Restart TeleJoin Manager and try again.",
        retryAfter: null,
        status: 0,
      });
    }
  };

  const handleTextChange = (event: ChangeEvent<HTMLTextAreaElement>) => {
    setText(event.target.value);
    setOutcome(null);
    setNotice(null);
    setError(null);
  };

  const handleClear = () => {
    setText("");
    setOutcome(null);
    setNotice(null);
    setError(null);
  };

  const handlePreview = async () => {
    if (!text.trim()) {
      setError(localError("Paste at least one Telegram link first."));
      return;
    }
    setBusy("preview");
    setNotice(null);
    await run(
      (queue) => queue.previewLinks(text),
      (data) => {
        setOutcome({ kind: "preview", data });
      }
    );
    setBusy(null);
  };

  const handleAdd = async () => {
    if (!text.trim()) {
      setError(localError("Paste at least one Telegram link first."));
      return;
    }
    setBusy("add");
    setNotice(null);
    await run(
      (queue) => queue.addLinks(text),
      (data) => {
        setOutcome({ kind: "added", data });
        setText("");
        onQueueChange(data.queue);
        setNotice(
          data.summary.added > 0
            ? `Added ${data.summary.added} link${data.summary.added === 1 ? "" : "s"} to the queue.`
            : "No new links were added."
        );
      }
    );
    setBusy(null);
  };

  const preview = outcome?.kind === "preview" ? outcome.data : null;
  const added = outcome?.kind === "added" ? outcome.data : null;
  const working = busy !== null;

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      <ScreenHeader
        title="Add links"
        subtitle="Paste Telegram links, review validation and duplicates, then add them to the queue"
        right={
          <button
            type="button"
            onClick={onOpenQueue}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800/70 px-3.5 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
          >
            <ListOrdered className="h-4 w-4" aria-hidden="true" />
            Open queue
          </button>
        }
      />

      <div className="mx-auto w-full max-w-4xl space-y-5 p-6 sm:p-8">
        {error && <ErrorAlert error={error} />}
        {notice && (
          <NoticeAlert message={notice}>
            <button
              type="button"
              onClick={onOpenQueue}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-100 transition hover:bg-sky-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            >
              Go to queue
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </NoticeAlert>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="link-batch" className="flex items-center gap-2 text-sm font-semibold text-white">
              <Link2 className="h-4 w-4 text-sky-400" aria-hidden="true" />
              Telegram links
            </label>
            <span
              className={`text-xs font-medium ${
                overLimit
                  ? "text-rose-300"
                  : entries > 0
                    ? "text-slate-300"
                    : "text-slate-500"
              }`}
            >
              {entries} / {MAX_BATCH} entries
            </span>
          </div>

          <textarea
            id="link-batch"
            value={text}
            onChange={handleTextChange}
            disabled={working}
            rows={9}
            spellCheck={false}
            placeholder={
              "https://t.me/example_channel\nhttps://t.me/+InviteHashExample\nt.me/another_group\nhttps://t.me/example_channel/123"
            }
            className="mt-3 w-full resize-y rounded-xl border border-slate-700 bg-slate-950/70 p-3.5 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500/60 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
          />

          <p className="mt-2 text-xs leading-relaxed text-slate-500">
            One link per line, or separate them with spaces. Supports public channel and group
            usernames, post links, private invites (<span className="font-mono">t.me/+…</span>,{" "}
            <span className="font-mono">t.me/joinchat/…</span>), and{" "}
            <span className="font-mono">tg://</span> links. Paste up to {MAX_BATCH} links per batch.
            Private invite links are encrypted on this computer and always shown masked.
          </p>

          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => void handlePreview()}
              disabled={working || text.trim().length === 0}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy === "preview" ? (
                <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
              ) : (
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              )}
              {busy === "preview" ? "Reviewing…" : "Review links"}
            </button>
            <button
              type="button"
              onClick={handleClear}
              disabled={working || (text.length === 0 && outcome === null && notice === null)}
              className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Clear
            </button>
            <span className="text-xs text-slate-500">
              Reviewing does not send anything to Telegram.
            </span>
          </div>
        </section>

        {preview && (
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/60 shadow-lg">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800/80 p-5">
              <div>
                <h2 className="text-sm font-semibold text-white">
                  Review · {preview.summary.total} entr{preview.summary.total === 1 ? "y" : "ies"}
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Invalid and duplicate entries are skipped when you add links.
                </p>
                <div className="mt-3">
                  <PreviewSummary preview={preview} />
                </div>
              </div>
              <button
                type="button"
                onClick={() => void handleAdd()}
                disabled={working || preview.summary.ready === 0}
                className="inline-flex items-center gap-2 rounded-xl bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy === "add" ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <CircleCheck className="h-4 w-4" aria-hidden="true" />
                )}
                {busy === "add"
                  ? "Adding…"
                  : `Add ${preview.summary.ready} link${preview.summary.ready === 1 ? "" : "s"} to queue`}
              </button>
            </div>
            <ul className="divide-y divide-slate-800/70">
              {preview.entries.map((entry) => (
                <ReviewRow key={`${entry.index}-${entry.status}`} entry={entry} />
              ))}
            </ul>
          </section>
        )}

        {added && (
          <section className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/60 shadow-lg">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800/80 p-5">
              <div>
                <h2 className="text-sm font-semibold text-white">
                  {added.summary.added > 0
                    ? `Added ${added.summary.added} of ${added.summary.total} links`
                    : `No links added (${added.summary.total} reviewed)`}
                </h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Queue total: {added.queue.total} link{added.queue.total === 1 ? "" : "s"}.
                </p>
                <div className="mt-3">
                  <AddedSummary result={added} />
                </div>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={onOpenQueue}
                  className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900"
                >
                  <ListOrdered className="h-4 w-4" aria-hidden="true" />
                  Open queue
                </button>
              </div>
            </div>
            <ul className="divide-y divide-slate-800/70">
              {added.entries.map((entry) => (
                <ReviewRow key={`${entry.index}-${entry.status}`} entry={entry} />
              ))}
            </ul>
          </section>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-4 w-4 text-sky-400" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-white">How links are handled</h3>
          </div>
          <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-400">
            <li>
              Links are validated and stored locally only. Nothing is sent to Telegram from this
              screen.
            </li>
            <li>
              Private invite links are encrypted with AES-256-GCM using the key protected by Windows
              DPAPI. Their codes are never displayed in full, written to logs, or stored as plain
              text in the database.
            </li>
            <li>
              Duplicates are detected within the batch and against links already in the queue,
              including private invites with the same invite code.
            </li>
          </ul>
        </section>
      </div>
    </main>
  );
}
