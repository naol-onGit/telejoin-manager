/**
 * IPC handlers for the renderer -> main bridge.
 *
 * Every handler verifies that the call came from the main window's top-level
 * frame at the expected renderer URL. Any other sender (an iframe, a devtools
 * context, or a different frame) is rejected.
 *
 * Telegram handlers validate input shapes again in the main process and never
 * log or persist API hashes, login codes, or 2FA passwords.
 */

import { ipcMain, shell, type BrowserWindow, type IpcMainInvokeEvent } from "electron";

import type {
  AppSettings,
  AppTheme,
  BackendClient,
  CollectedLinkOverrideInput,
  CollectedLinkStatus,
  ExportFile,
  LinkAccessRequirement,
  LinkCopyOutcome,
  TelegramActionError,
  TelegramResult,
} from "../backend/backend-client";
import type { BackendManager } from "../backend/backend-manager";
import type { AppStatePayload } from "../backend/types";
import { IPC_CHANNELS } from "./channels";
import { isAllowedRendererUrl } from "./url-policy";

export interface SaveCsvOutcome {
  saved: boolean;
  filePath: string | null;
}

export interface SavedExport {
  saved: boolean;
  filePath: string | null;
  rowCount: number;
  truncated: boolean;
  includesPlaintextInvites: boolean;
}

export interface DeleteAllLocalDataOutcome {
  removed: number;
  failed: number;
}

export interface IpcDependencies {
  getWindow: () => BrowserWindow | null;
  allowedRendererUrl: string;
  manager: BackendManager;
  getPayload: () => AppStatePayload;
  getBackendClient: () => BackendClient | null;
  logsDir: string;
  requestQuit: (reason: string) => void;
  onRendererReady?: () => void;
  saveCsv: (suggestedFilename: string, content: string) => Promise<TelegramResult<SaveCsvOutcome>>;
  deleteAllLocalData: () => Promise<TelegramResult<DeleteAllLocalDataOutcome>>;
  /** Writes plaintext copy text to the OS clipboard without logging it. */
  writeClipboard: (text: string) => void;
}

export function isTrustedSender(
  event: IpcMainInvokeEvent,
  window: BrowserWindow | null,
  allowedUrl: string
): boolean {
  if (!window || window.isDestroyed()) {
    return false;
  }
  const contents = window.webContents;
  if (event.sender !== contents) {
    return false;
  }
  const frame = event.senderFrame;
  if (!frame || frame !== contents.mainFrame) {
    return false;
  }
  return isAllowedRendererUrl(frame.url, allowedUrl);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function failure<T>(code: string, message: string, hint: string): TelegramResult<T> {
  const error: TelegramActionError = {
    code,
    message,
    hint,
    retryAfter: null,
    status: 0,
  };
  return { ok: false, error };
}

function invalidInput<T>(message: string): TelegramResult<T> {
  return failure(
    "invalid_request",
    message,
    "Check the form and try again."
  );
}

function readRequiredString(value: unknown, maxLength: number): string | null {
  if (typeof value !== "string" || value.length === 0 || value.length > maxLength) {
    return null;
  }
  return value;
}

function readOptionalString(value: unknown, maxLength: number): string | null | undefined {
  if (value === null || value === undefined) {
    return null;
  }
  if (typeof value !== "string" || value.length === 0 || value.length > maxLength) {
    return undefined;
  }
  return value;
}

function readOptionalApiId(value: unknown): number | null | undefined {
  if (value === null || value === undefined) {
    return null;
  }
  if (
    typeof value !== "number" ||
    !Number.isInteger(value) ||
    value < 1 ||
    value > 2_147_483_647
  ) {
    return undefined;
  }
  return value;
}

export function validateQueueStartConfirmation(raw: unknown): TelegramResult<true> {
  if (raw === true) {
    return { ok: true, data: true };
  }
  return failure(
    "confirmation_required",
    "Starting the queue requires explicit confirmation.",
    "Confirm that your Telegram account will join the selected communities and that Telegram limits apply."
  );
}

export function validateQueueExportConfirmation(raw: unknown): TelegramResult<true> {
  if (raw === true) {
    return { ok: true, data: true };
  }
  return failure(
    "confirmation_required",
    "Exporting queue results requires explicit confirmation.",
    "CSV files contain plaintext invitation links, including private invites, and are saved as a plaintext file on this computer."
  );
}

export function validateDeleteAllLocalDataConfirmation(raw: unknown): TelegramResult<true> {
  if (raw === true) {
    return { ok: true, data: true };
  }
  return failure(
    "confirmation_required",
    "Deleting all local data requires explicit confirmation.",
    "This permanently removes the local database, encrypted Telegram session, settings, queue history, logs, and backups from this computer."
  );
}

export interface ValidatedHistoryExportInput {
  confirmed: true;
  query: string | null;
  eventType: string | null;
}

export function validateHistoryExportInput(
  raw: unknown
): TelegramResult<ValidatedHistoryExportInput> {
  if (!isRecord(raw) || raw.confirmed !== true) {
    return failure(
      "confirmation_required",
      "Exporting history requires explicit confirmation.",
      "CSV files are plaintext files saved on this computer outside the application data folder."
    );
  }
  if (Object.keys(raw).some((key) => !["confirmed", "query", "eventType"].includes(key))) {
    return invalidInput("The history export request contains an unknown field.");
  }
  const query = raw.query;
  const eventType = raw.eventType;
  if (
    (query !== undefined && query !== null && (typeof query !== "string" || query.length > 120)) ||
    (eventType !== undefined &&
      eventType !== null &&
      (typeof eventType !== "string" || eventType.length > 64))
  ) {
    return invalidInput("The history export filters are not valid.");
  }
  return {
    ok: true,
    data: {
      confirmed: true,
      query: typeof query === "string" ? query : null,
      eventType: typeof eventType === "string" ? eventType : null,
    },
  };
}

const THEMES: readonly AppTheme[] = ["system", "dark", "light"];
const SETTINGS_KEYS = new Set([
  "theme",
  "notificationsEnabled",
  "notifyOnComplete",
  "notifyOnAttention",
]);

export function validateSettingsUpdate(raw: unknown): TelegramResult<AppSettings> {
  if (!isRecord(raw)) {
    return invalidInput("The settings request is not valid.");
  }
  if (Object.keys(raw).some((key) => !SETTINGS_KEYS.has(key))) {
    return invalidInput("The settings request contains an unknown field.");
  }
  const theme = raw.theme;
  if (typeof theme !== "string" || !THEMES.includes(theme as AppTheme)) {
    return invalidInput("Choose a valid theme.");
  }
  if (
    typeof raw.notificationsEnabled !== "boolean" ||
    typeof raw.notifyOnComplete !== "boolean" ||
    typeof raw.notifyOnAttention !== "boolean"
  ) {
    return invalidInput("Notification settings must be true or false.");
  }
  return {
    ok: true,
    data: {
      theme: theme as AppTheme,
      notificationsEnabled: raw.notificationsEnabled,
      notifyOnComplete: raw.notifyOnComplete,
      notifyOnAttention: raw.notifyOnAttention,
    },
  };
}

const MAX_LINK_BATCH_CHARS = 120_000;

function readLinkBatch(value: unknown): string | null {
  if (typeof value !== "string" || value.length === 0 || value.length > MAX_LINK_BATCH_CHARS) {
    return null;
  }
  return value;
}

const MAX_ENTITY_ID = 2_147_483_647;
const MAX_BATCH_LINKS = 5000;
const ACCESS_REQUIREMENT_VALUES: readonly LinkAccessRequirement[] = [
  "direct",
  "approval_required",
  "unknown",
];
const COLLECTED_LINK_STATUS_VALUES: readonly CollectedLinkStatus[] = [
  "pending_validation",
  "active",
  "expired",
  "invalid",
  "joined",
  "already_member",
  "approval_pending",
  "failed",
  "rate_limited",
];

function readEntityId(value: unknown): number | null {
  if (
    typeof value !== "number" ||
    !Number.isInteger(value) ||
    value < 1 ||
    value > MAX_ENTITY_ID
  ) {
    return null;
  }
  return value;
}

function readQueueItemId(value: unknown): number | null {
  return readEntityId(value);
}

export interface ValidatedTelegramCredentials {
  apiId: number;
  apiHash: string;
}

export function validateTelegramCredentialsInput(
  raw: unknown
): TelegramResult<ValidatedTelegramCredentials> {
  if (!isRecord(raw)) {
    return invalidInput("Enter your Telegram API ID and API hash.");
  }
  if (Object.keys(raw).some((key) => !["apiId", "apiHash"].includes(key))) {
    return invalidInput("The credentials request contains an unknown field.");
  }
  const apiId = readEntityId(raw.apiId);
  const apiHash = raw.apiHash;
  if (apiId === null) {
    return invalidInput("Enter a valid numeric Telegram API ID.");
  }
  if (
    typeof apiHash !== "string" ||
    apiHash.length === 0 ||
    apiHash.length > 256 ||
    apiHash.trim().length === 0
  ) {
    return invalidInput("Enter a valid Telegram API hash.");
  }
  return { ok: true, data: { apiId, apiHash } };
}

export interface ValidatedAccountAuthStart {
  phone: string;
  accountId: number | null;
}

export function validateAccountAuthStartInput(
  raw: unknown
): TelegramResult<ValidatedAccountAuthStart> {
  if (!isRecord(raw)) {
    return invalidInput("Enter your phone number.");
  }
  if (Object.keys(raw).some((key) => !["phone", "accountId"].includes(key))) {
    return invalidInput("The sign-in request contains an unknown field.");
  }
  const phone = readRequiredString(raw.phone, 64);
  if (phone === null || phone.trim().length === 0) {
    return invalidInput("Enter your phone number in international format.");
  }
  let accountId: number | null = null;
  if (raw.accountId !== undefined && raw.accountId !== null) {
    accountId = readEntityId(raw.accountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account to reconnect.");
    }
  }
  return { ok: true, data: { phone, accountId } };
}

export interface ValidatedLinkQuery {
  status?: string;
  accessRequirement?: LinkAccessRequirement;
  search?: string;
  includeRemoved: boolean;
  limit: number;
  offset: number;
}

export function validateLinkQuery(raw: unknown): TelegramResult<ValidatedLinkQuery> {
  const defaults: ValidatedLinkQuery = {
    includeRemoved: false,
    limit: 100,
    offset: 0,
  };
  if (raw === undefined || raw === null) {
    return { ok: true, data: defaults };
  }
  if (!isRecord(raw)) {
    return invalidInput("The link filter request is not valid.");
  }
  if (
    Object.keys(raw).some(
      (key) =>
        !["status", "accessRequirement", "search", "includeRemoved", "limit", "offset"].includes(
          key
        )
    )
  ) {
    return invalidInput("The link filter request contains an unknown field.");
  }
  const result: ValidatedLinkQuery = { ...defaults };

  const status = raw.status;
  if (status !== undefined && status !== null && status !== "") {
    if (typeof status !== "string" || status.length > 32) {
      return invalidInput("Choose a valid link status filter.");
    }
    result.status = status;
  }

  const access = raw.accessRequirement;
  if (access !== undefined && access !== null && access !== "") {
    if (
      typeof access !== "string" ||
      !(ACCESS_REQUIREMENT_VALUES as readonly string[]).includes(access)
    ) {
      return invalidInput("Choose a valid access requirement filter.");
    }
    result.accessRequirement = access as LinkAccessRequirement;
  }

  const search = raw.search;
  if (search !== undefined && search !== null) {
    if (typeof search !== "string" || search.length > 120) {
      return invalidInput("The link search text is not valid.");
    }
    if (search.length > 0) {
      result.search = search;
    }
  }

  const includeRemoved = raw.includeRemoved;
  if (includeRemoved !== undefined && includeRemoved !== null) {
    if (typeof includeRemoved !== "boolean") {
      return invalidInput("The include-removed filter must be true or false.");
    }
    result.includeRemoved = includeRemoved;
  }

  const limit = raw.limit;
  if (limit !== undefined && limit !== null) {
    if (
      typeof limit !== "number" ||
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > 500
    ) {
      return invalidInput("The link page size is not valid.");
    }
    result.limit = limit;
  }

  const offset = raw.offset;
  if (offset !== undefined && offset !== null) {
    if (typeof offset !== "number" || !Number.isInteger(offset) || offset < 0) {
      return invalidInput("The link page offset is not valid.");
    }
    result.offset = offset;
  }

  return { ok: true, data: result };
}

export function validateLinkOverrideInput(
  raw: unknown
): TelegramResult<CollectedLinkOverrideInput> {
  if (!isRecord(raw)) {
    return invalidInput("The link override request is not valid.");
  }
  if (Object.keys(raw).some((key) => !["status", "note"].includes(key))) {
    return invalidInput("The link override request contains an unknown field.");
  }
  let status: CollectedLinkStatus | null = null;
  if (raw.status !== undefined && raw.status !== null) {
    if (
      typeof raw.status !== "string" ||
      !(COLLECTED_LINK_STATUS_VALUES as readonly string[]).includes(raw.status)
    ) {
      return invalidInput("Choose a valid manual link status.");
    }
    status = raw.status as CollectedLinkStatus;
  }
  let note: string | null = null;
  if (raw.note !== undefined && raw.note !== null) {
    if (typeof raw.note !== "string" || raw.note.length > 500) {
      return invalidInput("Keep the override note under 500 characters.");
    }
    note = raw.note;
  }
  return { ok: true, data: { status, note } };
}

export function validateBatchLinkIds(raw: unknown): TelegramResult<number[]> {
  if (!Array.isArray(raw) || raw.length < 1 || raw.length > MAX_BATCH_LINKS) {
    return invalidInput(
      `Choose between 1 and ${MAX_BATCH_LINKS} collected links for the batch.`
    );
  }
  const ids: number[] = [];
  for (const value of raw) {
    const id = readEntityId(value);
    if (id === null) {
      return invalidInput("The batch selection contains an invalid link.");
    }
    ids.push(id);
  }
  return { ok: true, data: ids };
}

function readHistoryQuery(
  value: unknown
): { limit: number; offset: number; query?: string; eventType?: string } | null {
  if (value === undefined || value === null) {
    return { limit: 50, offset: 0 };
  }
  if (!isRecord(value)) {
    return null;
  }
  if (
    Object.keys(value).some(
      (key) => !["limit", "offset", "query", "eventType"].includes(key)
    )
  ) {
    return null;
  }
  const limit = value.limit === undefined ? 50 : value.limit;
  const offset = value.offset === undefined ? 0 : value.offset;
  if (typeof limit !== "number" || !Number.isInteger(limit) || limit < 1 || limit > 200) {
    return null;
  }
  if (typeof offset !== "number" || !Number.isInteger(offset) || offset < 0) {
    return null;
  }
  const query = value.query;
  if (
    query !== undefined &&
    query !== null &&
    (typeof query !== "string" || query.length > 120)
  ) {
    return null;
  }
  const eventType = value.eventType;
  if (
    eventType !== undefined &&
    eventType !== null &&
    (typeof eventType !== "string" || eventType.length > 64)
  ) {
    return null;
  }
  const result: { limit: number; offset: number; query?: string; eventType?: string } = {
    limit,
    offset,
  };
  if (typeof query === "string") {
    result.query = query;
  }
  if (typeof eventType === "string") {
    result.eventType = eventType;
  }
  return result;
}

export function validateHistoryQuery(
  raw: unknown
): TelegramResult<{ limit: number; offset: number; query?: string; eventType?: string }> {
  const parsed = readHistoryQuery(raw);
  if (parsed === null) {
    return invalidInput("The history page request is not valid.");
  }
  return { ok: true, data: parsed };
}

export function registerIpcHandlers(deps: IpcDependencies): () => void {
  const assertTrusted = (event: IpcMainInvokeEvent): void => {
    if (!isTrustedSender(event, deps.getWindow(), deps.allowedRendererUrl)) {
      throw new Error("Unauthorized IPC sender");
    }
  };

  let rendererMarkedReady = false;
  const markRendererReady = (): void => {
    if (!rendererMarkedReady) {
      rendererMarkedReady = true;
      deps.onRendererReady?.();
    }
  };

  const withClient = async <T>(
    operation: (client: BackendClient) => Promise<TelegramResult<T>>
  ): Promise<TelegramResult<T>> => {
    const client = deps.getBackendClient();
    if (!client) {
      return failure(
        "backend_unavailable",
        "The local service is not ready.",
        "Wait for the local service to finish starting, then retry."
      );
    }
    try {
      return await operation(client);
    } catch {
      return failure(
        "ipc_error",
        "The desktop bridge could not complete the request.",
        "Restart TeleJoin Manager and try again."
      );
    }
  };

  ipcMain.handle(IPC_CHANNELS.getState, (event) => {
    assertTrusted(event);
    markRendererReady();
    return deps.getPayload();
  });

  ipcMain.handle(IPC_CHANNELS.retryBackend, async (event) => {
    assertTrusted(event);
    markRendererReady();
    await deps.manager.start();
    return deps.getPayload();
  });

  ipcMain.handle(IPC_CHANNELS.openLogsFolder, async (event) => {
    assertTrusted(event);
    const error = await shell.openPath(deps.logsDir);
    return { ok: !error, error: error || null };
  });

  ipcMain.handle(IPC_CHANNELS.quit, (event) => {
    assertTrusted(event);
    setImmediate(() => deps.requestQuit("renderer"));
  });

  ipcMain.handle(IPC_CHANNELS.telegramGetStatus, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getTelegramStatus());
  });

  ipcMain.handle(IPC_CHANNELS.telegramVerifyAccount, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.verifyTelegramAccount());
  });

  ipcMain.handle(IPC_CHANNELS.telegramStartAuth, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    if (!isRecord(raw)) {
      return invalidInput("Enter your phone number and Telegram API credentials.");
    }
    const phone = readRequiredString(raw.phone, 64);
    const apiId = readOptionalApiId(raw.apiId);
    const apiHash = readOptionalString(raw.apiHash, 256);
    if (phone === null || phone.trim().length === 0) {
      return invalidInput("Enter your phone number in international format.");
    }
    if (apiId === undefined || apiHash === undefined) {
      return invalidInput("Enter a valid Telegram API ID and API hash.");
    }
    if ((apiId === null) !== (apiHash === null)) {
      return invalidInput(
        "Enter both the API ID and the API hash, or leave both blank to use saved credentials."
      );
    }
    return withClient((client) => client.startTelegramAuth({ apiId, apiHash, phone }));
  });

  ipcMain.handle(IPC_CHANNELS.telegramSubmitCode, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const code = readRequiredString(raw, 16);
    if (code === null || code.trim().length === 0) {
      return invalidInput("Enter the login code Telegram sent you.");
    }
    return withClient((client) => client.submitTelegramCode(code));
  });

  ipcMain.handle(IPC_CHANNELS.telegramSubmitPassword, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const password = readRequiredString(raw, 256);
    if (password === null) {
      return invalidInput("Enter your Telegram two-step verification password.");
    }
    return withClient((client) => client.submitTelegramPassword(password));
  });

  ipcMain.handle(IPC_CHANNELS.telegramCancelAuth, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.cancelTelegramAuth());
  });

  ipcMain.handle(IPC_CHANNELS.telegramLogout, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.logoutTelegram());
  });

  ipcMain.handle(IPC_CHANNELS.telegramGetCredentials, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getTelegramCredentials());
  });

  ipcMain.handle(IPC_CHANNELS.telegramSaveCredentials, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const credentials = validateTelegramCredentialsInput(raw);
    if (!credentials.ok) {
      return credentials;
    }
    return withClient((client) =>
      client.saveTelegramCredentials({
        apiId: credentials.data.apiId,
        apiHash: credentials.data.apiHash,
      })
    );
  });

  ipcMain.handle(IPC_CHANNELS.telegramDeleteCredentials, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.deleteTelegramCredentials());
  });

  ipcMain.handle(IPC_CHANNELS.accountsList, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.listAccounts());
  });

  ipcMain.handle(IPC_CHANNELS.accountsStartAuth, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const input = validateAccountAuthStartInput(raw);
    if (!input.ok) {
      return input;
    }
    return withClient((client) =>
      client.startAccountAuth({ phone: input.data.phone, accountId: input.data.accountId })
    );
  });

  ipcMain.handle(IPC_CHANNELS.accountsSubmitCode, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const code = readRequiredString(raw, 16);
    if (code === null || code.trim().length === 0) {
      return invalidInput("Enter the login code Telegram sent you.");
    }
    return withClient((client) => client.submitAccountCode(code));
  });

  ipcMain.handle(IPC_CHANNELS.accountsSubmitPassword, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const password = readRequiredString(raw, 256);
    if (password === null) {
      return invalidInput("Enter your Telegram two-step verification password.");
    }
    return withClient((client) => client.submitAccountPassword(password));
  });

  ipcMain.handle(IPC_CHANNELS.accountsCancelAuth, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.cancelAccountAuth());
  });

  ipcMain.handle(IPC_CHANNELS.accountsVerify, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account to verify.");
    }
    return withClient((client) => client.verifyAccount(accountId));
  });

  ipcMain.handle(IPC_CHANNELS.accountsDisconnect, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account to disconnect.");
    }
    return withClient((client) => client.disconnectAccount(accountId));
  });

  ipcMain.handle(IPC_CHANNELS.accountsRemove, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account to remove.");
    }
    return withClient((client) => client.removeAccount(accountId));
  });

  ipcMain.handle(
    IPC_CHANNELS.linksList,
    async (event, rawAccountId: unknown, rawQuery: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const query = validateLinkQuery(rawQuery);
      if (!query.ok) {
        return query;
      }
      return withClient((client) => client.listAccountLinks(accountId, query.data));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksExtract,
    async (event, rawAccountId: unknown, rawText: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const text = readLinkBatch(rawText);
      if (text === null) {
        return invalidInput("Paste at least one Telegram link (up to 120,000 characters).");
      }
      return withClient((client) => client.extractAccountLinks(accountId, text));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksAdd,
    async (event, rawAccountId: unknown, rawText: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const text = readLinkBatch(rawText);
      if (text === null) {
        return invalidInput("Paste at least one Telegram link (up to 120,000 characters).");
      }
      return withClient((client) => client.addAccountLinks(accountId, text));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksGet,
    async (event, rawAccountId: unknown, rawLinkId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const linkId = readEntityId(rawLinkId);
      if (accountId === null || linkId === null) {
        return invalidInput("Choose a valid collected link.");
      }
      return withClient((client) => client.getAccountLink(accountId, linkId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksValidate,
    async (event, rawAccountId: unknown, rawLinkId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const linkId = readEntityId(rawLinkId);
      if (accountId === null || linkId === null) {
        return invalidInput("Choose a valid collected link to validate.");
      }
      return withClient((client) => client.validateAccountLink(accountId, linkId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksOverride,
    async (event, rawAccountId: unknown, rawLinkId: unknown, rawInput: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const linkId = readEntityId(rawLinkId);
      if (accountId === null || linkId === null) {
        return invalidInput("Choose a valid collected link.");
      }
      const input = validateLinkOverrideInput(rawInput);
      if (!input.ok) {
        return input;
      }
      return withClient((client) =>
        client.overrideAccountLink(accountId, linkId, input.data)
      );
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksRemove,
    async (event, rawAccountId: unknown, rawLinkId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const linkId = readEntityId(rawLinkId);
      if (accountId === null || linkId === null) {
        return invalidInput("Choose a valid collected link to remove.");
      }
      return withClient((client) => client.removeAccountLink(accountId, linkId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.linksCopy,
    async (event, rawAccountId: unknown, rawLinkId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const linkId = readEntityId(rawLinkId);
      if (accountId === null || linkId === null) {
        return invalidInput("Choose a valid collected link to copy.");
      }
      return withClient<LinkCopyOutcome>(async (client) => {
        const resolved = await client.resolveAccountLinkCopy(accountId, linkId);
        if (!resolved.ok) {
          return resolved;
        }
        try {
          deps.writeClipboard(resolved.data.url);
        } catch {
          return failure(
            "clipboard_unavailable",
            "The link could not be copied to the clipboard.",
            "Try copying the link again."
          );
        }
        // Return only metadata; the plaintext URL never leaves the main process.
        return {
          ok: true,
          data: {
            linkId: resolved.data.linkId,
            linkType: resolved.data.linkType,
            copied: true,
          },
        };
      });
    }
  );

  ipcMain.handle(IPC_CHANNELS.queueGet, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getQueue());
  });

  ipcMain.handle(IPC_CHANNELS.queuePreviewLinks, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const text = readLinkBatch(raw);
    if (text === null) {
      return invalidInput("Paste at least one Telegram link (up to 50 per batch).");
    }
    return withClient((client) => client.previewLinks(text));
  });

  ipcMain.handle(IPC_CHANNELS.queueAddLinks, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const text = readLinkBatch(raw);
    if (text === null) {
      return invalidInput("Paste at least one Telegram link (up to 50 per batch).");
    }
    return withClient((client) => client.addLinks(text));
  });

  ipcMain.handle(IPC_CHANNELS.queueStart, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const confirmation = validateQueueStartConfirmation(raw);
    if (!confirmation.ok) {
      return confirmation;
    }
    return withClient((client) => client.startQueue(true));
  });

  ipcMain.handle(IPC_CHANNELS.queuePause, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.pauseQueue());
  });

  ipcMain.handle(IPC_CHANNELS.queueResume, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.resumeQueue());
  });

  ipcMain.handle(IPC_CHANNELS.queueStop, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.stopQueue());
  });

  ipcMain.handle(IPC_CHANNELS.queueRetryItem, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const itemId = readQueueItemId(raw);
    if (itemId === null) {
      return invalidInput("Choose a valid queue item to retry.");
    }
    return withClient((client) => client.retryQueueItem(itemId));
  });

  ipcMain.handle(IPC_CHANNELS.queueRemoveItem, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const itemId = readQueueItemId(raw);
    if (itemId === null) {
      return invalidInput("Choose a valid queue item to remove.");
    }
    return withClient((client) => client.removeQueueItem(itemId));
  });

  ipcMain.handle(IPC_CHANNELS.queueClearCompleted, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.clearCompleted());
  });

  ipcMain.handle(IPC_CHANNELS.historyList, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const query = readHistoryQuery(raw);
    if (query === null) {
      return invalidInput("The history page request is not valid.");
    }
    return withClient((client) => client.listHistory(query));
  });

  const saveExport = async (
    operation: (client: BackendClient) => Promise<TelegramResult<ExportFile>>
  ): Promise<TelegramResult<SavedExport>> =>
    withClient(async (client) => {
      const exported = await operation(client);
      if (!exported.ok) {
        return exported;
      }
      const saved = await deps.saveCsv(exported.data.filename, exported.data.content);
      if (!saved.ok) {
        return saved;
      }
      return {
        ok: true,
        data: {
          saved: saved.data.saved,
          filePath: saved.data.filePath,
          rowCount: exported.data.rowCount,
          truncated: exported.data.truncated,
          includesPlaintextInvites: exported.data.includesPlaintextInvites,
        },
      };
    });

  ipcMain.handle(IPC_CHANNELS.historyExport, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const input = validateHistoryExportInput(raw);
    if (!input.ok) {
      return input;
    }
    return saveExport((client) =>
      client.exportHistory({ query: input.data.query, eventType: input.data.eventType })
    );
  });

  ipcMain.handle(IPC_CHANNELS.queueExport, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const confirmation = validateQueueExportConfirmation(raw);
    if (!confirmation.ok) {
      return confirmation;
    }
    return saveExport((client) => client.exportQueue(true));
  });

  ipcMain.handle(IPC_CHANNELS.queueGetAccount, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account.");
    }
    return withClient((client) => client.getAccountQueue(accountId));
  });

  ipcMain.handle(
    IPC_CHANNELS.queuePreviewBatch,
    async (event, rawAccountId: unknown, rawLinkIds: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const linkIds = validateBatchLinkIds(rawLinkIds);
      if (!linkIds.ok) {
        return linkIds;
      }
      return withClient((client) => client.previewAccountQueueBatch(accountId, linkIds.data));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.queueAddBatch,
    async (event, rawAccountId: unknown, rawLinkIds: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const linkIds = validateBatchLinkIds(rawLinkIds);
      if (!linkIds.ok) {
        return linkIds;
      }
      return withClient((client) => client.addAccountQueueBatch(accountId, linkIds.data));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.queueStartAccount,
    async (event, rawAccountId: unknown, rawConfirmed: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const confirmation = validateQueueStartConfirmation(rawConfirmed);
      if (!confirmation.ok) {
        return confirmation;
      }
      return withClient((client) => client.startAccountQueue(accountId, true));
    }
  );

  ipcMain.handle(IPC_CHANNELS.queuePauseAccount, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account.");
    }
    return withClient((client) => client.pauseAccountQueue(accountId));
  });

  ipcMain.handle(IPC_CHANNELS.queueResumeAccount, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account.");
    }
    return withClient((client) => client.resumeAccountQueue(accountId));
  });

  ipcMain.handle(IPC_CHANNELS.queueStopAccount, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account.");
    }
    return withClient((client) => client.stopAccountQueue(accountId));
  });

  ipcMain.handle(
    IPC_CHANNELS.queueRetryAccountItem,
    async (event, rawAccountId: unknown, rawItemId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const itemId = readQueueItemId(rawItemId);
      if (accountId === null || itemId === null) {
        return invalidInput("Choose a valid queue item to retry.");
      }
      return withClient((client) => client.retryAccountQueueItem(accountId, itemId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.queueRemoveAccountItem,
    async (event, rawAccountId: unknown, rawItemId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      const itemId = readQueueItemId(rawItemId);
      if (accountId === null || itemId === null) {
        return invalidInput("Choose a valid queue item to remove.");
      }
      return withClient((client) => client.removeAccountQueueItem(accountId, itemId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.queueClearAccountCompleted,
    async (event, rawAccountId: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      return withClient((client) => client.clearAccountCompleted(accountId));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.queueExportAccount,
    async (event, rawAccountId: unknown, rawConfirmed: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const confirmation = validateQueueExportConfirmation(rawConfirmed);
      if (!confirmation.ok) {
        return confirmation;
      }
      return saveExport((client) => client.exportAccountQueue(accountId, true));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.historyListAccount,
    async (event, rawAccountId: unknown, rawQuery: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const query = readHistoryQuery(rawQuery);
      if (query === null) {
        return invalidInput("The history page request is not valid.");
      }
      return withClient((client) => client.listAccountHistory(accountId, query));
    }
  );

  ipcMain.handle(
    IPC_CHANNELS.historyExportAccount,
    async (event, rawAccountId: unknown, rawInput: unknown) => {
      assertTrusted(event);
      markRendererReady();
      const accountId = readEntityId(rawAccountId);
      if (accountId === null) {
        return invalidInput("Choose a valid account.");
      }
      const input = validateHistoryExportInput(rawInput);
      if (!input.ok) {
        return input;
      }
      return saveExport((client) =>
        client.exportAccountHistory(accountId, {
          query: input.data.query,
          eventType: input.data.eventType,
        })
      );
    }
  );

  ipcMain.handle(IPC_CHANNELS.dashboardGet, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getDashboard());
  });

  ipcMain.handle(IPC_CHANNELS.dashboardGetAccount, async (event, rawAccountId: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const accountId = readEntityId(rawAccountId);
    if (accountId === null) {
      return invalidInput("Choose a valid account.");
    }
    return withClient((client) => client.getAccountDashboard(accountId));
  });

  ipcMain.handle(IPC_CHANNELS.settingsGet, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getSettings());
  });

  ipcMain.handle(IPC_CHANNELS.settingsUpdate, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const settings = validateSettingsUpdate(raw);
    if (!settings.ok) {
      return settings;
    }
    return withClient((client) => client.updateSettings(settings.data));
  });

  ipcMain.handle(IPC_CHANNELS.settingsDeleteAll, async (event, raw: unknown) => {
    assertTrusted(event);
    markRendererReady();
    const confirmation = validateDeleteAllLocalDataConfirmation(raw);
    if (!confirmation.ok) {
      return confirmation;
    }
    try {
      return await deps.deleteAllLocalData();
    } catch {
      return failure(
        "ipc_error",
        "The desktop bridge could not delete local data.",
        "Close TeleJoin Manager, delete the data folder manually, and restart."
      );
    }
  });

  return () => {
    ipcMain.removeHandler(IPC_CHANNELS.getState);
    ipcMain.removeHandler(IPC_CHANNELS.retryBackend);
    ipcMain.removeHandler(IPC_CHANNELS.openLogsFolder);
    ipcMain.removeHandler(IPC_CHANNELS.quit);
    ipcMain.removeHandler(IPC_CHANNELS.telegramGetStatus);
    ipcMain.removeHandler(IPC_CHANNELS.telegramVerifyAccount);
    ipcMain.removeHandler(IPC_CHANNELS.telegramStartAuth);
    ipcMain.removeHandler(IPC_CHANNELS.telegramSubmitCode);
    ipcMain.removeHandler(IPC_CHANNELS.telegramSubmitPassword);
    ipcMain.removeHandler(IPC_CHANNELS.telegramCancelAuth);
    ipcMain.removeHandler(IPC_CHANNELS.telegramLogout);
    ipcMain.removeHandler(IPC_CHANNELS.telegramGetCredentials);
    ipcMain.removeHandler(IPC_CHANNELS.telegramSaveCredentials);
    ipcMain.removeHandler(IPC_CHANNELS.telegramDeleteCredentials);
    ipcMain.removeHandler(IPC_CHANNELS.accountsList);
    ipcMain.removeHandler(IPC_CHANNELS.accountsStartAuth);
    ipcMain.removeHandler(IPC_CHANNELS.accountsSubmitCode);
    ipcMain.removeHandler(IPC_CHANNELS.accountsSubmitPassword);
    ipcMain.removeHandler(IPC_CHANNELS.accountsCancelAuth);
    ipcMain.removeHandler(IPC_CHANNELS.accountsVerify);
    ipcMain.removeHandler(IPC_CHANNELS.accountsDisconnect);
    ipcMain.removeHandler(IPC_CHANNELS.accountsRemove);
    ipcMain.removeHandler(IPC_CHANNELS.linksList);
    ipcMain.removeHandler(IPC_CHANNELS.linksExtract);
    ipcMain.removeHandler(IPC_CHANNELS.linksAdd);
    ipcMain.removeHandler(IPC_CHANNELS.linksGet);
    ipcMain.removeHandler(IPC_CHANNELS.linksValidate);
    ipcMain.removeHandler(IPC_CHANNELS.linksOverride);
    ipcMain.removeHandler(IPC_CHANNELS.linksRemove);
    ipcMain.removeHandler(IPC_CHANNELS.linksCopy);
    ipcMain.removeHandler(IPC_CHANNELS.queueGet);
    ipcMain.removeHandler(IPC_CHANNELS.queuePreviewLinks);
    ipcMain.removeHandler(IPC_CHANNELS.queueAddLinks);
    ipcMain.removeHandler(IPC_CHANNELS.queueStart);
    ipcMain.removeHandler(IPC_CHANNELS.queuePause);
    ipcMain.removeHandler(IPC_CHANNELS.queueResume);
    ipcMain.removeHandler(IPC_CHANNELS.queueStop);
    ipcMain.removeHandler(IPC_CHANNELS.queueRetryItem);
    ipcMain.removeHandler(IPC_CHANNELS.queueRemoveItem);
    ipcMain.removeHandler(IPC_CHANNELS.queueClearCompleted);
    ipcMain.removeHandler(IPC_CHANNELS.queueGetAccount);
    ipcMain.removeHandler(IPC_CHANNELS.queuePreviewBatch);
    ipcMain.removeHandler(IPC_CHANNELS.queueAddBatch);
    ipcMain.removeHandler(IPC_CHANNELS.queueStartAccount);
    ipcMain.removeHandler(IPC_CHANNELS.queuePauseAccount);
    ipcMain.removeHandler(IPC_CHANNELS.queueResumeAccount);
    ipcMain.removeHandler(IPC_CHANNELS.queueStopAccount);
    ipcMain.removeHandler(IPC_CHANNELS.queueRetryAccountItem);
    ipcMain.removeHandler(IPC_CHANNELS.queueRemoveAccountItem);
    ipcMain.removeHandler(IPC_CHANNELS.queueClearAccountCompleted);
    ipcMain.removeHandler(IPC_CHANNELS.queueExportAccount);
    ipcMain.removeHandler(IPC_CHANNELS.historyList);
    ipcMain.removeHandler(IPC_CHANNELS.queueExport);
    ipcMain.removeHandler(IPC_CHANNELS.historyExport);
    ipcMain.removeHandler(IPC_CHANNELS.historyListAccount);
    ipcMain.removeHandler(IPC_CHANNELS.historyExportAccount);
    ipcMain.removeHandler(IPC_CHANNELS.dashboardGet);
    ipcMain.removeHandler(IPC_CHANNELS.dashboardGetAccount);
    ipcMain.removeHandler(IPC_CHANNELS.settingsGet);
    ipcMain.removeHandler(IPC_CHANNELS.settingsUpdate);
    ipcMain.removeHandler(IPC_CHANNELS.settingsDeleteAll);
  };
}
