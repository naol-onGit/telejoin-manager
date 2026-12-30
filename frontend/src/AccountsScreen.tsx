import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  CircleCheck,
  KeyRound,
  LoaderCircle,
  Lock,
  Phone,
  Plus,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  TriangleAlert,
  Unplug,
  UserRound,
} from "lucide-react";

import type {
  AccountAuthStartResult,
  BackendActionError,
  TelegramAccountRecord,
  TelegramActionError,
} from "./types/telejoin";
import {
  ErrorAlert,
  NoticeAlert,
  ScreenHeader,
  describeError,
  formatTimestamp,
  localError,
} from "./ui";

type WizardStep = "idle" | "phone" | "code" | "password";

const MAX_API_ID = 2_147_483_647;

const CONNECTION_META: Record<
  string,
  { label: string; className: string; dot: string }
> = {
  connected: {
    label: "Connected",
    className: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
    dot: "bg-emerald-400",
  },
  disconnected: {
    label: "Disconnected",
    className: "border-slate-700 bg-slate-900/70 text-slate-300",
    dot: "bg-slate-500",
  },
  attention: {
    label: "Needs attention",
    className: "border-amber-500/30 bg-amber-500/10 text-amber-200",
    dot: "bg-amber-400",
  },
  removed: {
    label: "Removed",
    className: "border-rose-500/30 bg-rose-500/10 text-rose-200",
    dot: "bg-rose-400",
  },
};

function bridgeFailure(cause: unknown): TelegramActionError {
  return {
    code: "bridge_error",
    message: describeError(cause),
    hint: "Restart TeleJoin Manager and try again.",
    retryAfter: null,
    status: 0,
  };
}

function AccountRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2">
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="break-all text-right font-mono text-sm text-slate-200">{value}</dd>
    </div>
  );
}

function StepIndicator({ step }: { step: WizardStep }) {
  const steps: Array<{ id: WizardStep; label: string }> = [
    { id: "phone", label: "Phone" },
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

export default function AccountsScreen({
  accounts,
  accountsError,
  selectedAccountId,
  onSelectAccount,
  onAccountsChanged,
}: {
  accounts: TelegramAccountRecord[];
  accountsError: string | null;
  selectedAccountId: number | null;
  onSelectAccount: (accountId: number) => void;
  onAccountsChanged: (preferAccountId?: number | null) => Promise<void>;
}) {
  const [configured, setConfigured] = useState<boolean | null>(null);
  const [credentialsError, setCredentialsError] = useState<BackendActionError | null>(null);
  const [apiIdInput, setApiIdInput] = useState("");
  const [apiHashInput, setApiHashInput] = useState("");
  const [credBusy, setCredBusy] = useState<"save" | "delete" | null>(null);

  const [step, setStep] = useState<WizardStep>("idle");
  const [targetAccountId, setTargetAccountId] = useState<number | null>(null);
  const [phoneInput, setPhoneInput] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [wizardBusy, setWizardBusy] = useState(false);
  const [wizardError, setWizardError] = useState<BackendActionError | null>(null);

  const [accountBusy, setAccountBusy] = useState<number | null>(null);
  const [accountError, setAccountError] = useState<BackendActionError | null>(null);
  const [confirmAction, setConfirmAction] = useState<{
    kind: "disconnect" | "remove";
    accountId: number;
  } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const visibleAccounts = accounts.filter((account) => account.accountKind !== "legacy_v1");

  const loadCredentials = useCallback(async () => {
    const telegram = window.telejoin?.telegram;
    if (!telegram) {
      setCredentialsError(localError("The desktop bridge is unavailable."));
      return;
    }
    try {
      const result = await telegram.getCredentials();
      if (result.ok) {
        setConfigured(result.data.configured);
        setCredentialsError(null);
      } else {
        setCredentialsError(result.error);
      }
    } catch (cause) {
      setCredentialsError(bridgeFailure(cause));
    }
  }, []);

  useEffect(() => {
    void loadCredentials();
  }, [loadCredentials]);

  const handleSaveCredentials = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const telegram = window.telejoin?.telegram;
    if (!telegram) {
      setCredentialsError(localError("The desktop bridge is unavailable."));
      return;
    }
    const rawId = apiIdInput.trim();
    const parsedId = Number(rawId);
    if (
      !/^\d+$/.test(rawId) ||
      !Number.isSafeInteger(parsedId) ||
      parsedId < 1 ||
      parsedId > MAX_API_ID
    ) {
      setCredentialsError(localError("Enter the numeric API ID from my.telegram.org."));
      return;
    }
    if (!apiHashInput.trim()) {
      setCredentialsError(localError("Enter the API hash from my.telegram.org."));
      return;
    }
    setCredBusy("save");
    setCredentialsError(null);
    setNotice(null);
    try {
      const result = await telegram.saveCredentials({
        apiId: parsedId,
        apiHash: apiHashInput.trim(),
      });
      if (result.ok) {
        setConfigured(result.data.configured);
        setApiIdInput("");
        setApiHashInput("");
        setNotice("Telegram API credentials saved (encrypted on this computer).");
      } else {
        setCredentialsError(result.error);
      }
    } catch (cause) {
      setCredentialsError(bridgeFailure(cause));
    } finally {
      setCredBusy(null);
    }
  };

  const handleDeleteCredentials = async () => {
    const telegram = window.telejoin?.telegram;
    if (!telegram) {
      setCredentialsError(localError("The desktop bridge is unavailable."));
      return;
    }
    setCredBusy("delete");
    setCredentialsError(null);
    setNotice(null);
    try {
      const result = await telegram.deleteCredentials();
      if (result.ok) {
        setConfigured(result.data.configured);
        setNotice("Saved Telegram API credentials were removed.");
      } else {
        setCredentialsError(result.error);
      }
    } catch (cause) {
      setCredentialsError(bridgeFailure(cause));
    } finally {
      setCredBusy(null);
    }
  };

  const resetWizard = useCallback(() => {
    setStep("idle");
    setTargetAccountId(null);
    setPhoneInput("");
    setCode("");
    setPassword("");
    setSentTo(null);
    setWizardError(null);
  }, []);

  const beginWizard = (accountId: number | null) => {
    setNotice(null);
    setAccountError(null);
    if (configured !== true) {
      setWizardError(
        localError(
          "Configure the app-level Telegram API credentials above before signing in.",
          "Save your API ID and API hash first."
        )
      );
      setStep("phone");
      return;
    }
    setTargetAccountId(accountId);
    setPhoneInput("");
    setCode("");
    setPassword("");
    setSentTo(null);
    setWizardError(null);
    setStep("phone");
  };

  const handleStartAuth = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const accountsApi = window.telejoin?.accounts;
    if (!accountsApi) {
      setWizardError(localError("The desktop bridge is unavailable."));
      return;
    }
    if (!phoneInput.trim()) {
      setWizardError(
        localError("Enter your phone number in international format, for example +14155550123.")
      );
      return;
    }
    setWizardBusy(true);
    setWizardError(null);
    try {
      const result = await accountsApi.startAuth({
        phone: phoneInput.trim(),
        accountId: targetAccountId,
      });
      if (result.ok) {
        const data: AccountAuthStartResult = result.data;
        setSentTo(data.phoneMasked);
        if (data.targetAccountId !== null) {
          setTargetAccountId(data.targetAccountId);
        }
        setCode("");
        setPassword("");
        setStep("code");
      } else {
        setWizardError(result.error);
      }
    } catch (cause) {
      setWizardError(bridgeFailure(cause));
    } finally {
      setWizardBusy(false);
    }
  };

  const finishWizard = async (connectedAccount: TelegramAccountRecord | null) => {
    resetWizard();
    setNotice("Telegram account connected.");
    await onAccountsChanged(connectedAccount?.id ?? targetAccountId ?? null);
  };

  const handleSubmitCode = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const accountsApi = window.telejoin?.accounts;
    if (!accountsApi) {
      setWizardError(localError("The desktop bridge is unavailable."));
      return;
    }
    if (!code.trim()) {
      setWizardError(localError("Enter the login code Telegram sent you."));
      return;
    }
    setWizardBusy(true);
    setWizardError(null);
    try {
      const result = await accountsApi.submitCode(code.trim());
      if (!result.ok) {
        setWizardError(result.error);
        return;
      }
      if (result.data.status === "password_required") {
        setStep("password");
        setPassword("");
      } else {
        await finishWizard(result.data.account);
      }
    } catch (cause) {
      setWizardError(bridgeFailure(cause));
    } finally {
      setWizardBusy(false);
    }
  };

  const handleSubmitPassword = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const accountsApi = window.telejoin?.accounts;
    if (!accountsApi) {
      setWizardError(localError("The desktop bridge is unavailable."));
      return;
    }
    if (!password) {
      setWizardError(localError("Enter your Telegram two-step verification password."));
      return;
    }
    setWizardBusy(true);
    setWizardError(null);
    try {
      const result = await accountsApi.submitPassword(password);
      if (!result.ok) {
        setWizardError(result.error);
        return;
      }
      if (result.data.status === "password_required") {
        setWizardError(localError("Two-step verification is still required."));
        return;
      }
      await finishWizard(result.data.account);
    } catch (cause) {
      setWizardError(bridgeFailure(cause));
    } finally {
      setWizardBusy(false);
    }
  };

  const handleCancelWizard = () => {
    const accountsApi = window.telejoin?.accounts;
    if (accountsApi && (step === "code" || step === "password")) {
      void accountsApi.cancelAuth().catch(() => undefined);
    }
    resetWizard();
  };

  const handleAccountAction = async (
    accountId: number,
    action: "verify" | "disconnect" | "remove"
  ) => {
    const accountsApi = window.telejoin?.accounts;
    if (!accountsApi) {
      setAccountError(localError("The desktop bridge is unavailable."));
      return;
    }
    setAccountBusy(accountId);
    setAccountError(null);
    setNotice(null);
    try {
      const result =
        action === "verify"
          ? await accountsApi.verify(accountId)
          : action === "disconnect"
            ? await accountsApi.disconnect(accountId)
            : await accountsApi.remove(accountId);
      if (!result.ok) {
        setAccountError(result.error);
        return;
      }
      setConfirmAction(null);
      if (action === "verify") {
        setNotice(result.data.connected ? "Connection verified with Telegram." : "Account session is no longer active.");
      } else if (action === "disconnect") {
        setNotice("Telegram account disconnected. Its saved data is retained.");
      } else {
        setNotice("Telegram account removed. Its local data remains attributed to it.");
      }
      await onAccountsChanged(action === "remove" ? null : accountId);
    } catch (cause) {
      setAccountError(bridgeFailure(cause));
    } finally {
      setAccountBusy(null);
    }
  };

  return (
    <main className="min-w-0 flex-1 overflow-y-auto">
      <ScreenHeader
        title="Telegram accounts"
        subtitle="App-level API credentials and isolated Telegram account sessions"
        right={
          <div className="inline-flex items-center gap-2 rounded-full border border-sky-500/30 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200">
            <UserRound className="h-3.5 w-3.5" aria-hidden="true" />
            {visibleAccounts.length} account{visibleAccounts.length === 1 ? "" : "s"}
          </div>
        }
      />

      <div className="mx-auto w-full max-w-4xl space-y-5 p-6 sm:p-8">
        {notice && <NoticeAlert message={notice} />}
        {accountsError && (
          <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5 text-sm text-amber-200">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{accountsError}</span>
          </div>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30">
                <KeyRound className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-white">App-level Telegram API credentials</h2>
                <p className="mt-0.5 max-w-xl text-sm text-slate-400">
                  Enter these once from my.telegram.org. Every account added below shares them, and
                  they are stored encrypted on this computer.
                </p>
              </div>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
                configured
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-slate-700 bg-slate-900/70 text-slate-300"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${configured ? "bg-emerald-400" : "bg-slate-500"}`}
                aria-hidden="true"
              />
              {configured === null ? "Checking…" : configured ? "Configured" : "Not configured"}
            </span>
          </div>

          {credentialsError && (
            <div className="mt-4">
              <ErrorAlert error={credentialsError} />
            </div>
          )}

          <form onSubmit={handleSaveCredentials} className="mt-5 grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="creds-api-id" className="mb-1.5 block text-sm font-medium text-slate-300">
                API ID {configured ? "(replace existing)" : ""}
              </label>
              <input
                id="creds-api-id"
                name="api_id"
                type="text"
                inputMode="numeric"
                autoComplete="off"
                spellCheck={false}
                value={apiIdInput}
                onChange={(event) => setApiIdInput(event.target.value)}
                disabled={credBusy !== null}
                placeholder="1234567"
                className="w-full rounded-xl border border-slate-700 bg-slate-950/70 px-3 py-2.5 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
              />
            </div>
            <div>
              <label htmlFor="creds-api-hash" className="mb-1.5 block text-sm font-medium text-slate-300">
                API hash {configured ? "(replace existing)" : ""}
              </label>
              <div className="relative">
                <Lock
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                  aria-hidden="true"
                />
                <input
                  id="creds-api-hash"
                  name="api_hash"
                  type="password"
                  autoComplete="off"
                  spellCheck={false}
                  value={apiHashInput}
                  onChange={(event) => setApiHashInput(event.target.value)}
                  disabled={credBusy !== null}
                  placeholder="32-character API hash"
                  className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                />
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
              <button
                type="submit"
                disabled={credBusy !== null}
                className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-wait disabled:opacity-60"
              >
                {credBusy === "save" ? (
                  <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                )}
                {credBusy === "save" ? "Saving…" : "Save credentials"}
              </button>
              {configured && (
                <button
                  type="button"
                  onClick={() => void handleDeleteCredentials()}
                  disabled={credBusy !== null}
                  className="inline-flex items-center gap-2 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:cursor-wait disabled:opacity-60"
                >
                  {credBusy === "delete" ? (
                    <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                  ) : (
                    <Trash2 className="h-4 w-4" aria-hidden="true" />
                  )}
                  Remove credentials
                </button>
              )}
            </div>
          </form>
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-white">Telegram accounts</h2>
              <p className="mt-0.5 text-sm text-slate-400">
                Each account has its own encrypted session, link library, queue, history, and
                dashboard.
              </p>
            </div>
            <button
              type="button"
              onClick={() => beginWizard(null)}
              disabled={wizardBusy}
              className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:opacity-60"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              Add account
            </button>
          </div>

          {accountError && (
            <div className="mt-4">
              <ErrorAlert error={accountError} />
            </div>
          )}

          {visibleAccounts.length === 0 ? (
            <div className="mt-4 rounded-xl border border-dashed border-slate-700 bg-slate-950/40 p-6 text-center">
              <UserRound className="mx-auto h-8 w-8 text-slate-600" aria-hidden="true" />
              <p className="mt-2 text-sm font-medium text-slate-300">No Telegram accounts yet</p>
              <p className="mt-1 text-xs text-slate-500">
                Save your API credentials above, then add an account with a phone login code.
              </p>
            </div>
          ) : (
            <ul className="mt-4 space-y-3">
              {visibleAccounts.map((account) => {
                const meta = CONNECTION_META[account.connectionStatus] ?? CONNECTION_META.disconnected;
                const selected = selectedAccountId === account.id;
                const busy = accountBusy === account.id;
                const confirming =
                  confirmAction !== null && confirmAction.accountId === account.id
                    ? confirmAction.kind
                    : null;
                const title =
                  account.displayName ??
                  (account.username ? `@${account.username}` : null) ??
                  account.phoneMasked ??
                  `Account ${account.id}`;
                return (
                  <li
                    key={account.id}
                    className={`rounded-xl border p-4 ${
                      selected
                        ? "border-sky-500/40 bg-sky-500/5"
                        : "border-slate-800 bg-slate-950/40"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="flex min-w-0 items-start gap-3">
                        <div
                          className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ring-1 ${
                            account.connected
                              ? "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30"
                              : "bg-slate-800 text-slate-400 ring-slate-700"
                          }`}
                        >
                          <UserRound className="h-5 w-5" aria-hidden="true" />
                        </div>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="break-all text-sm font-semibold text-white">{title}</span>
                            {account.username && (
                              <span className="text-xs text-slate-400">@{account.username}</span>
                            )}
                            {selected && (
                              <span className="rounded-full border border-sky-500/30 bg-sky-500/10 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-sky-200">
                                Selected
                              </span>
                            )}
                            <span
                              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${meta.className}`}
                            >
                              <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} aria-hidden="true" />
                              {meta.label}
                            </span>
                          </div>
                          <dl className="mt-2 grid gap-x-6 sm:grid-cols-2">
                            <AccountRow label="Masked phone" value={account.phoneMasked ?? "—"} />
                            <AccountRow
                              label="Telegram user ID"
                              value={account.telegramUserId === null ? "—" : String(account.telegramUserId)}
                            />
                            <AccountRow label="Connected" value={formatTimestamp(account.connectedAt)} />
                            <AccountRow
                              label="Last verified"
                              value={formatTimestamp(account.lastVerifiedAt)}
                            />
                          </dl>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {!selected && (
                          <button
                            type="button"
                            onClick={() => onSelectAccount(account.id)}
                            className="rounded-xl border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-200 transition hover:bg-sky-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
                          >
                            Use account
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => void handleAccountAction(account.id, "verify")}
                          disabled={busy}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:cursor-wait disabled:opacity-60"
                        >
                          {busy ? (
                            <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                          ) : (
                            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          Verify
                        </button>
                        {account.connected && (
                          <button
                            type="button"
                            onClick={() => setConfirmAction({ kind: "disconnect", accountId: account.id })}
                            disabled={busy}
                            className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:opacity-60"
                          >
                            <Unplug className="h-3.5 w-3.5" aria-hidden="true" />
                            Disconnect
                          </button>
                        )}
                        {!account.connected && (
                          <button
                            type="button"
                            onClick={() => beginWizard(account.id)}
                            disabled={busy}
                            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800/70 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:bg-slate-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60"
                          >
                            <Send className="h-3.5 w-3.5" aria-hidden="true" />
                            Reconnect
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setConfirmAction({ kind: "remove", accountId: account.id })}
                          disabled={busy}
                          className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 disabled:opacity-60"
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Remove
                        </button>
                      </div>
                    </div>

                    {confirming && (
                      <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/5 p-3.5">
                        <p className="text-sm font-medium text-rose-200">
                          {confirming === "disconnect"
                            ? "Disconnect this Telegram account?"
                            : "Remove this Telegram account?"}
                        </p>
                        <p className="mt-1 text-xs leading-relaxed text-slate-400">
                          {confirming === "disconnect"
                            ? "This revokes the Telegram session and deletes its encrypted session file on this computer. The account's saved links, queue, and history are kept."
                            : "This revokes and deletes the local session, hides the account from the app, and keeps its local data attributed to it. Other accounts are not affected."}
                        </p>
                        <div className="mt-3 flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              void handleAccountAction(
                                account.id,
                                confirming === "disconnect" ? "disconnect" : "remove"
                              )
                            }
                            disabled={busy}
                            className="inline-flex items-center gap-2 rounded-xl bg-rose-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-rose-400 disabled:cursor-wait disabled:opacity-60"
                          >
                            {busy && <LoaderCircle className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                            {confirming === "disconnect" ? "Disconnect account" : "Remove account"}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmAction(null)}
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
        </section>

        {step !== "idle" && (
          <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-6 shadow-xl">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">
                  {targetAccountId === null ? "Add a Telegram account" : "Reconnect Telegram account"}
                </h2>
                <p className="mt-1 text-sm text-slate-400">
                  Sign in with a phone login code. Two-step verification is supported.
                </p>
              </div>
              <StepIndicator step={step} />
            </div>

            {wizardError && (
              <div className="mt-4">
                <ErrorAlert error={wizardError} />
              </div>
            )}

            {step === "phone" && (
              <form onSubmit={handleStartAuth} className="mt-5 space-y-4">
                <div>
                  <label htmlFor="acct-phone" className="mb-1.5 block text-sm font-medium text-slate-300">
                    Phone number
                  </label>
                  <div className="relative max-w-md">
                    <Phone
                      className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500"
                      aria-hidden="true"
                    />
                    <input
                      id="acct-phone"
                      name="phone"
                      type="tel"
                      autoComplete="tel"
                      value={phoneInput}
                      onChange={(event) => setPhoneInput(event.target.value)}
                      disabled={wizardBusy}
                      placeholder="+1 415 555 0123"
                      className="w-full rounded-xl border border-slate-700 bg-slate-950/70 py-2.5 pl-9 pr-3 font-mono text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                    />
                  </div>
                  <p className="mt-1.5 text-xs text-slate-500">
                    Use international format. Only a masked phone number is stored or shown.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="submit"
                    disabled={wizardBusy}
                    className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-wait disabled:opacity-60"
                  >
                    {wizardBusy ? (
                      <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <Send className="h-4 w-4" aria-hidden="true" />
                    )}
                    {wizardBusy ? "Requesting code…" : "Send login code"}
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelWizard}
                    disabled={wizardBusy}
                    className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-60"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {step === "code" && (
              <form onSubmit={handleSubmitCode} className="mt-5 space-y-4">
                <div className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-300">
                  <Send className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
                  <span>
                    Enter the login code Telegram sent to{" "}
                    <span className="font-mono text-slate-100">{sentTo ?? "your phone"}</span>.
                  </span>
                </div>
                <div>
                  <label htmlFor="acct-code" className="mb-1.5 block text-sm font-medium text-slate-300">
                    Login code
                  </label>
                  <input
                    id="acct-code"
                    name="code"
                    type="text"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    maxLength={16}
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    disabled={wizardBusy}
                    autoFocus
                    placeholder="12345"
                    className="w-full max-w-xs rounded-xl border border-slate-700 bg-slate-950/70 px-4 py-2.5 text-center font-mono text-lg tracking-[0.3em] text-slate-100 placeholder:tracking-normal placeholder:text-slate-600 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="submit"
                    disabled={wizardBusy}
                    className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-wait disabled:opacity-60"
                  >
                    {wizardBusy ? (
                      <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <CircleCheck className="h-4 w-4" aria-hidden="true" />
                    )}
                    {wizardBusy ? "Verifying…" : "Verify code"}
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelWizard}
                    disabled={wizardBusy}
                    className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-60"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}

            {step === "password" && (
              <form onSubmit={handleSubmitPassword} className="mt-5 space-y-4">
                <div className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-950/40 p-3.5 text-sm text-slate-300">
                  <Lock className="mt-0.5 h-4 w-4 shrink-0 text-sky-400" aria-hidden="true" />
                  <span>
                    Two-step verification is enabled on this account. Enter the password you set in
                    Telegram.
                  </span>
                </div>
                <div>
                  <label htmlFor="acct-password" className="mb-1.5 block text-sm font-medium text-slate-300">
                    Two-step verification password
                  </label>
                  <input
                    id="acct-password"
                    name="password"
                    type="password"
                    autoComplete="current-password"
                    maxLength={256}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    disabled={wizardBusy}
                    autoFocus
                    className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-950/70 px-4 py-2.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none focus:ring-2 focus:ring-sky-500/30 disabled:opacity-60"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="submit"
                    disabled={wizardBusy}
                    className="inline-flex items-center gap-2 rounded-xl bg-sky-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-sky-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-300 disabled:cursor-wait disabled:opacity-60"
                  >
                    {wizardBusy ? (
                      <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <Lock className="h-4 w-4" aria-hidden="true" />
                    )}
                    {wizardBusy ? "Verifying…" : "Verify password"}
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelWizard}
                    disabled={wizardBusy}
                    className="rounded-xl border border-slate-700 bg-slate-800/70 px-4 py-2.5 text-sm font-medium text-slate-100 transition hover:bg-slate-800 disabled:opacity-60"
                  >
                    Cancel
                  </button>
                </div>
              </form>
            )}
          </section>
        )}

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 shadow-lg">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-4 w-4 text-sky-400" aria-hidden="true" />
            <h3 className="text-sm font-semibold text-white">How account isolation works</h3>
          </div>
          <ul className="mt-3 space-y-2 text-sm leading-relaxed text-slate-400">
            <li>
              Each account&apos;s session is encrypted with AES-256-GCM under a key wrapped by Windows
              DPAPI and stored separately in your local TeleJoin data folder.
            </li>
            <li>
              Links, queues, validation results, history, and dashboard analytics are scoped to the
              selected account and enforced by the local backend.
            </li>
            <li>
              Login codes, passwords, and the API hash are never logged or shown again after you
              submit them.
            </li>
          </ul>
        </section>
      </div>
    </main>
  );
}
