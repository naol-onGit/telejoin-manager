import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft,
  CircleCheck,
  KeyRound,
  LoaderCircle,
  Lock,
  Phone,
  RefreshCw,
  Send,
  ShieldCheck,
  TriangleAlert,
  Unplug,
  UserRound,
} from "lucide-react";

import type {
  TelegramAccount,
  TelegramAccountStatus,
  TelegramActionError,
  TelegramResult,
  TeleJoinTelegramApi,
} from "./types/telejoin";

type WizardStep = "credentials" | "code" | "password";

interface TelegramScreenProps {
  status: TelegramAccountStatus | null;
  statusError: string | null;
  onStatusChange: (status: TelegramAccountStatus) => void;
  onRefreshStatus: () => Promise<void>;
  onBack: () => void;
}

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

function localError(message: string): TelegramActionError {
  return {
    code: "invalid_request",
    message,
    hint: "Check the form and try again.",
    retryAfter: null,
    status: 0,
  };
}

function ErrorAlert({ error }: { error: TelegramActionError }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-100"
    >
      <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-rose-300" aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-medium text-rose-200">{error.message}</p>
        <p className="mt-1 text-xs leading-relaxed text-rose-200/75">{error.hint}</p>
        {error.retryAfter !== null && error.retryAfter > 0 && (
          <p className="mt-1.5 text-xs font-medium text-rose-100">
            Telegram asked to wait {error.retryAfter} seconds before retrying. TeleJoin will not
            bypass that limit.
          </p>
        )}
        <p className="mt-1.5 font-mono text-[11px] text-rose-300/70">{error.code}</p>
      </div>
    </div>
  );
}

function NoticeAlert({ message }: { message: string }) {
  return (
    <div
      role="status"
      className="flex items-start gap-2.5 rounded-xl border border-sky-500/30 bg-sky-500/10 p-3.5 text-sm text-sky-100"
    >
      <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-sky-300" aria-hidden="true" />
      <span>{message}</span>
    </div>
  );
}

function AccountRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2.5">
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="break-all text-right font-mono text-sm text-slate-200">{value}</dd>
    </div>
  );
}

function StepIndicator({ step }: { step: WizardStep }) {
  const steps: Array<{ id: WizardStep; label: string }> = [
    { id: "credentials", label: "Account" },
    { id: "code", label: "Code" },
    { id: "password", label: "2-Step" },
  ];
  const activeIndex = steps.findIndex((item) => item.id === step);
  return (
    <ol className="flex items-center gap-2 text-xs" aria-label="Sign-in steps">
      {steps.map((item, index) => {
        const done = index < activeIndex;
        const active = index === activeIndex;
        return (
          <li key={item.id} className="flex items-center gap-2">
            {index > 0 && <span className="h-px w-5 bg-slate-700" aria-hidden="true" />}
            <span
              className={`flex h-6 w-6 items-center justify-center rounded-full border text-[11px] font-semibold ${
                done
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : active
                    ? "border-sky-500/40 bg-sky-500/15 text-sky-300"
                    : "border-slate-700 bg-slate-900 text-slate-500"
              }`}
            >
              {done ? <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" /> : index + 1}
            </span>
            <span className={active ? "font-medium text-slate-200" : "text-slate-500"}>
              {item.label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function ConnectedAccount({
  status,
  account,
  busy,
  error,
  notice,
  confirmLogout,
  onVerify,
  onAskLogout,
  onCancelLogout,
  onLogout,
}: {
  status: TelegramAccountStatus;
  account: TelegramAccount | null;
  busy: boolean;
  error: TelegramActionError | null;
  notice: string | null;
  confirmLogout: boolean;
  onVerify: () => void;
  onAskLogout: () => void;
  onCancelLogout: () => void;
  onLogout: () => void;
}) {
  const displayName = account?.displayName ?? "Telegram account";
  const username = account?.username ? `@${account.username}` : "No public username";

  return (
    <div className="space-y-6">
      {notice && <NoticeAlert message={notice} />}
      {error && <ErrorAlert error={error} />}

      <section className="overflow-hidden rounded-2xl border border-slate-800 bg-gradient-to-br from-slate-900 via-slate-900 to-emerald-950/30 p-6 shadow-xl">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-4">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30">
              <UserRound className="h-6 w-6" aria-hidden="true" />
            </div>
            <div>
              <div className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-emerald-300">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                Connected
              </div>
              <h2 className="mt-2 text-2xl font-semibold tracking-tight text-white">{displayName}</h2>
              <p className="mt-0.5 text-sm text-slate-400">{username}</p>
            </div>
          </div>
        </div>

        <dl className="mt-6 divide-y divide-slate-800/70 rounded-xl border border-slate-800 bg-slate-950/50 px-4 py-1">
          <AccountRow label="Masked phone" value={account?.phoneMasked ?? "—"} />
          <AccountRow label="Telegram user ID" value={account ? String(account.telegramUserId) : "—"} />
          <AccountRow label="Connected" value={formatTimestamp(account?.connectedAt ?? null)} />
          <AccountRow label="Last verified" value={formatTimestamp(account?.lastVerifiedAt ?? null)} />
          <AccountRow
            label="API credentials"
            value={status.credentialsSaved ? "Saved (encrypted)" : "Not saved"}
          />
        </dl>

        <div className="mt-5 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onVerify}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
          >
            {busy ? (
              <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
            )}
            {busy ? "Checking with Telegram…" : "Verify connection"}
          </button>
          {!confirmLogout && (
            <button
              type="button"
              onClick={onAskLogout}
              disabled={busy}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-sm font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:cursor-wait disabled:opacity-60"
            >
              <Unplug className="h-4 w-4" aria-hidden="true" />
              Disconnect
            </button>
          )}
        </div>

        {confirmLogout && (
          <div className="mt-4 rounded-xl border border-rose-500/30 bg-rose-500/5 p-4">
            <p className="text-sm font-medium text-rose-200">Disconnect this Telegram account?</p>
            <p className="mt-1 text-xs leading-relaxed text-slate-400">
              This asks Telegram to revoke the session and deletes the encrypted session file from
              this computer. Your saved API credentials stay encrypted for the next sign-in.
            </p>
            <div className="mt-4 flex flex-wrap gap-3">
              <button
                type="button"
                onClick={onLogout}
                disabled={busy}
                className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-rose-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-300 disabled:cursor-wait disabled:opacity-60"
              >
                {busy ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Unplug className="h-4 w-4" aria-hidden="true" />
                )}
                {busy ? "Disconnecting…" : "Disconnect account"}
              </button>
              <button
                type="button"
                onClick={onCancelLogout}
                disabled={busy}
                className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60"
              >
                Cancel
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
        <div className="flex items-center gap-2.5">
          <ShieldCheck className="h-4 w-4 text-sky-400" aria-hidden="true" />
          <h3 className="text-sm font-semibold text-white">How this account is protected</h3>
        </div>
        <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-400">
          <li>
            The Telegram session is encrypted with AES-256-GCM. Its key is wrapped with Windows
            DPAPI, so only this Windows user profile can unlock it.
          </li>
          <li>
            Your API hash, login codes, and two-step password are sent only to Telegram and the
            local backend on this computer. They are never logged or shown again.
          </li>
          <li>
            TeleJoin Manager signs in as a regular personal account. It does not use bots, collect
            credentials remotely, or bypass Telegram rate limits.
          </li>
        </ul>
      </section>
    </div>
  );
}

export default function TelegramScreen({
  status,
  statusError,
  onStatusChange,
  onRefreshStatus,
  onBack,
}: TelegramScreenProps) {
  const [step, setStep] = useState<WizardStep>("credentials");
  const [apiIdInput, setApiIdInput] = useState("");
  const [apiHashInput, setApiHashInput] = useState("");
  const [useSaved, setUseSaved] = useState(true);
  const [phoneInput, setPhoneInput] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<TelegramActionError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmLogout, setConfirmLogout] = useState(false);

  useEffect(() => {
    if (status === null) {
      void onRefreshStatus();
    }
  }, [status, onRefreshStatus]);

  const run = useCallback(
    async <T,>(
      operation: (telegram: TeleJoinTelegramApi) => Promise<TelegramResult<T>>,
      onSuccess: (data: T) => void,
      onFailure?: (failure: TelegramActionError) => void
    ): Promise<void> => {
      const telegram = window.telejoin?.telegram;
      if (!telegram) {
        setError({
          code: "bridge_unavailable",
          message: "The desktop bridge is unavailable.",
          hint: "Restart TeleJoin Manager and try again.",
          retryAfter: null,
          status: 0,
        });
        return;
      }
      setBusy(true);
      setError(null);
      try {
        const result = await operation(telegram);
        if (result.ok) {
          onSuccess(result.data);
        } else {
          setError(result.error);
          onFailure?.(result.error);
        }
      } catch (cause) {
        const failure: TelegramActionError = {
          code: "bridge_error",
          message: describeError(cause),
          hint: "Restart TeleJoin Manager and try again.",
          retryAfter: null,
          status: 0,
        };
        setError(failure);
        onFailure?.(failure);
      } finally {
        setBusy(false);
      }
    },
    []
  );

  const resetWizard = useCallback(() => {
    setStep("credentials");
    setCode("");
    setPassword("");
    setNotice(null);
    setError(null);
    setConfirmLogout(false);
  }, []);

  const handleStart = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setNotice(null);
    const savedCredentials = Boolean(status?.credentialsSaved);
    const effectiveUseSaved = savedCredentials && useSaved;
    let apiId: number | null = null;
    let apiHash: string | null = null;
    if (!effectiveUseSaved) {
      const rawId = apiIdInput.trim();
      const parsed = Number(rawId);
      if (!/^\d+$/.test(rawId) || !Number.isSafeInteger(parsed) || parsed <= 0) {
        setError(localError("Enter the numeric API ID from my.telegram.org."));
        return;
      }
      if (!apiHashInput.trim()) {
        setError(localError("Enter the API hash from my.telegram.org."));
        return;
      }
      apiId = parsed;
      apiHash = apiHashInput.trim();
    }
    if (!phoneInput.trim()) {
      setError(localError("Enter your phone number in international format, for example +14155550123."));
      return;
    }
    void run(
      (telegram) => telegram.startAuth({ apiId, apiHash, phone: phoneInput.trim() }),
      (data) => {
        setStep("code");
        setCode("");
        setPassword("");
        setSentTo(data.phoneMasked);
        setNotice(`Telegram sent a login code to ${data.phoneMasked}.`);
      }
    );
  };

  const handleCode = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!code.trim()) {
      setError(localError("Enter the login code Telegram sent you."));
      return;
    }
    void run(
      (telegram) => telegram.submitCode(code.trim()),
      (data) => {
        if (data.status === "password_required") {
          setStep("password");
          setPassword("");
          setNotice("Two-step verification is enabled. Enter your Telegram password.");
          return;
        }
        setStep("credentials");
        setCode("");
        setPassword("");
        if (data.account) {
          onStatusChange({ connected: true, account: data.account, credentialsSaved: true });
        }
        setNotice("Telegram account connected.");
      }
    );
  };

  const handlePassword = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!password) {
      setError(localError("Enter your Telegram two-step verification password."));
      return;
    }
    void run(
      (telegram) => telegram.submitPassword(password),
      (data) => {
        setStep("credentials");
        setCode("");
        setPassword("");
        if (data.account) {
          onStatusChange({ connected: true, account: data.account, credentialsSaved: true });
        }
        setNotice("Telegram account connected.");
      }
    );
  };

  const handleStartOver = () => {
    setStep("credentials");
    setCode("");
    setPassword("");
    setNotice(null);
    setError(null);
    const telegram = window.telejoin?.telegram;
    if (telegram) {
      void telegram.cancelAuth().catch(() => undefined);
    }
  };

  const handleVerify = () => {
    void run(
      (telegram) => telegram.verifyAccount(),
      (data) => {
        onStatusChange(data);
        if (data.connected) {
          setNotice("Connection verified with Telegram.");
        } else {
          setNotice("The Telegram session is no longer active. Sign in again.");
          setStep("credentials");
        }
      },
      (failure) => {
        if (
          failure.code === "session_revoked" ||
          failure.code === "not_connected" ||
          failure.code === "credentials_missing"
        ) {
          void onRefreshStatus();
        }
      }
    );
  };

  const handleLogout = () => {
    void run(
      (telegram) => telegram.logout(),
      () => {
        onStatusChange({
          connected: false,
          account: null,
          credentialsSaved: Boolean(status?.credentialsSaved),
        });
        setConfirmLogout(false);
        setStep("credentials");
        setCode("");
        setPassword("");
        setNotice("Telegram account disconnected. The encrypted session file was removed.");
      }
    );
  };

  const credentialsSaved = Boolean(status?.credentialsSaved);
  const effectiveUseSaved = credentialsSaved && useSaved;

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      <header className="flex items-center justify-between gap-4 border-b border-slate-800/80 px-6 py-4 sm:px-8">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/70 text-slate-400 transition hover:bg-slate-800 hover:text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            aria-label="Back to dashboard"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          </button>
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-white">Telegram account</h1>
            <p className="text-xs text-slate-500">Personal account sign-in with phone code and 2FA</p>
          </div>
        </div>
        {status?.connected ? (
          <div className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-300">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
            Telegram connected
          </div>
        ) : (
          <div className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-400">
            <span className="h-1.5 w-1.5 rounded-full bg-slate-500" aria-hidden="true" />
            Not connected
          </div>
        )}
      </header>

      <div className="mx-auto w-full max-w-3xl space-y-5 p-6 sm:p-8">
        {statusError && !status && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-200">
            <span>{statusError}</span>
            <button
              type="button"
              onClick={() => void onRefreshStatus()}
              className="rounded-lg border border-amber-500/30 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:bg-amber-500/10"
            >
              Refresh status
            </button>
          </div>
        )}

        {status?.connected ? (
          <ConnectedAccount
            status={status}
            account={status.account}
            busy={busy}
            error={error}
            notice={notice}
            confirmLogout={confirmLogout}
            onVerify={handleVerify}
            onAskLogout={() => setConfirmLogout(true)}
            onCancelLogout={() => setConfirmLogout(false)}
            onLogout={handleLogout}
          />
        ) : (
          <>
            {notice && <NoticeAlert message={notice} />}
            {error && <ErrorAlert error={error} />}

            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-6 shadow-xl">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold text-white">Connect your Telegram account</h2>
                  <p className="mt-1 text-sm text-slate-400">
                    Sign in directly with Telegram. TeleJoin Manager only manages invitations you add
                    to its own queue.
                  </p>
                </div>
                <StepIndicator step={step} />
              </div>

              {step === "credentials" && (
                <form onSubmit={handleStart} className="mt-6 space-y-4">
                  {credentialsSaved && (
                    <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-300">
                      <input
                        type="checkbox"
                        checked={useSaved}
                        onChange={(event) => setUseSaved(event.target.checked)}
                        className="mt-0.5 h-4 w-4 rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-400"
                      />
                      <span>
                        <span className="font-medium text-slate-200">Use saved API credentials</span>
                        <span className="mt-0.5 block text-xs text-slate-500">
                          The API ID and API hash from your previous sign-in are stored encrypted on
                          this computer.
                        </span>
                      </span>
                    </label>
                  )}

                  {credentialsSaved && !useSaved && (
                    <p className="text-xs leading-relaxed text-amber-200/80">
                      Entering new credentials replaces the saved ones after the next successful
                      sign-in.
                    </p>
                  )}

                  {!effectiveUseSaved && (
                    <div className="grid gap-4 sm:grid-cols-2">
                      <div>
                        <label htmlFor="tg-api-id" className="mb-1.5 block text-sm font-medium text-slate-300">
                          API ID
                        </label>
                        <div className="relative">
                          <KeyRound
                            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                            aria-hidden="true"
                          />
                          <input
                            id="tg-api-id"
                            name="api_id"
                            type="text"
                            inputMode="numeric"
                            autoComplete="off"
                            spellCheck={false}
                            value={apiIdInput}
                            onChange={(event) => setApiIdInput(event.target.value)}
                            disabled={busy}
                            placeholder="1234567"
                            className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                          />
                        </div>
                      </div>
                      <div>
                        <label htmlFor="tg-api-hash" className="mb-1.5 block text-sm font-medium text-slate-300">
                          API hash
                        </label>
                        <div className="relative">
                          <Lock
                            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                            aria-hidden="true"
                          />
                          <input
                            id="tg-api-hash"
                            name="api_hash"
                            type="password"
                            autoComplete="off"
                            spellCheck={false}
                            value={apiHashInput}
                            onChange={(event) => setApiHashInput(event.target.value)}
                            disabled={busy}
                            placeholder="32-character API hash"
                            className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                          />
                        </div>
                      </div>
                    </div>
                  )}

                  <div>
                    <label htmlFor="tg-phone" className="mb-1.5 block text-sm font-medium text-slate-300">
                      Phone number
                    </label>
                    <div className="relative">
                      <Phone
                        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                        aria-hidden="true"
                      />
                      <input
                        id="tg-phone"
                        name="phone"
                        type="tel"
                        autoComplete="tel"
                        value={phoneInput}
                        onChange={(event) => setPhoneInput(event.target.value)}
                        disabled={busy}
                        placeholder="+1 415 555 0123"
                        className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                      />
                    </div>
                    <p className="mt-1.5 text-xs text-slate-500">
                      Use the international format with country code. The full number is never stored
                      or logged; only a masked version is shown.
                    </p>
                  </div>

                  <button
                    type="submit"
                    disabled={busy}
                    className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
                  >
                    {busy ? (
                      <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <Send className="h-4 w-4" aria-hidden="true" />
                    )}
                    {busy ? "Requesting code…" : "Send login code"}
                  </button>

                  <details className="rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-400">
                    <summary className="cursor-pointer font-medium text-slate-300">
                      Where do I get API credentials?
                    </summary>
                    <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs leading-relaxed text-slate-400">
                      <li>
                        Open{" "}
                        <span className="font-mono text-slate-300">my.telegram.org</span> in your
                        browser and sign in with your phone number.
                      </li>
                      <li>Open &quot;API development tools&quot; and create an application if needed.</li>
                      <li>
                        Copy the <span className="font-mono text-slate-300">api_id</span> and{" "}
                        <span className="font-mono text-slate-300">api_hash</span> shown on that page.
                      </li>
                    </ol>
                    <p className="mt-2 text-xs leading-relaxed text-slate-500">
                      TeleJoin stores these values encrypted on this computer and sends them only to
                      Telegram. They never go to any other server.
                    </p>
                  </details>
                </form>
              )}

              {step === "code" && (
                <form onSubmit={handleCode} className="mt-6 space-y-4">
                  <div className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-300">
                    <Send className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
                    <span>
                      Enter the login code Telegram sent to{" "}
                      <span className="font-mono text-slate-100">{sentTo ?? "your phone"}</span>. It
                      usually arrives in the Telegram app.
                    </span>
                  </div>
                  <div>
                    <label htmlFor="tg-code" className="mb-1.5 block text-sm font-medium text-slate-300">
                      Login code
                    </label>
                    <input
                      id="tg-code"
                      name="code"
                      type="text"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      maxLength={16}
                      value={code}
                      onChange={(event) => setCode(event.target.value)}
                      disabled={busy}
                      autoFocus
                      placeholder="12345"
                      className="w-full max-w-xs rounded-xl border border-slate-700 bg-slate-950/70 px-4 py-2.5 text-center font-mono text-lg tracking-[0.3em] text-slate-100 placeholder:tracking-normal placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="submit"
                      disabled={busy}
                      className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
                    >
                      {busy ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <CircleCheck className="h-4 w-4" aria-hidden="true" />
                      )}
                      {busy ? "Verifying…" : "Verify code"}
                    </button>
                    <button
                      type="button"
                      onClick={handleStartOver}
                      disabled={busy}
                      className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60"
                    >
                      Start over
                    </button>
                  </div>
                  <p className="text-xs leading-relaxed text-slate-500">
                    Starting over discards this pending login. Requesting another code may be subject
                    to Telegram&apos;s own resend limits.
                  </p>
                </form>
              )}

              {step === "password" && (
                <form onSubmit={handlePassword} className="mt-6 space-y-4">
                  <div className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-300">
                    <Lock className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
                    <span>
                      Two-step verification is enabled on this account. Enter the password you set in
                      Telegram.
                    </span>
                  </div>
                  <div>
                    <label htmlFor="tg-password" className="mb-1.5 block text-sm font-medium text-slate-300">
                      Two-step verification password
                    </label>
                    <input
                      id="tg-password"
                      name="password"
                      type="password"
                      autoComplete="current-password"
                      maxLength={256}
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      disabled={busy}
                      autoFocus
                      className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-950/70 px-4 py-2.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="submit"
                      disabled={busy}
                      className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 focus-visible:ring-offset-2 focus-visible:ring-offset-slate-900 disabled:cursor-wait disabled:opacity-60"
                    >
                      {busy ? (
                        <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Lock className="h-4 w-4" aria-hidden="true" />
                      )}
                      {busy ? "Verifying…" : "Verify password"}
                    </button>
                    <button
                      type="button"
                      onClick={handleStartOver}
                      disabled={busy}
                      className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60"
                    >
                      Start over
                    </button>
                  </div>
                </form>
              )}
            </section>

            <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
              <div className="flex items-center gap-2.5">
                <ShieldCheck className="h-4 w-4 text-sky-400" aria-hidden="true" />
                <h3 className="text-sm font-semibold text-white">What happens on this screen</h3>
              </div>
              <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-400">
                <li>
                  TeleJoin Manager asks Telegram to send a login code, then verifies the code (and
                  your two-step password, if enabled) directly with Telegram.
                </li>
                <li>
                  The resulting session is encrypted with AES-256-GCM under a key wrapped by Windows
                  DPAPI and stored in your local TeleJoin data folder.
                </li>
                <li>
                  Login codes, passwords, and the API hash are never written to logs or shown in the
                  interface after you submit them.
                </li>
              </ul>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
