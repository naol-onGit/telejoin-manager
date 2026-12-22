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
  ExportFile,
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

function readQueueItemId(value: unknown): number | null {
  if (
    typeof value !== "number" ||
    !Number.isInteger(value) ||
    value < 1 ||
    value > 2_147_483_647
  ) {
    return null;
  }
  return value;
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

  ipcMain.handle(IPC_CHANNELS.dashboardGet, async (event) => {
    assertTrusted(event);
    markRendererReady();
    return withClient((client) => client.getDashboard());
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
    ipcMain.removeHandler(IPC_CHANNELS.historyList);
    ipcMain.removeHandler(IPC_CHANNELS.queueExport);
    ipcMain.removeHandler(IPC_CHANNELS.historyExport);
    ipcMain.removeHandler(IPC_CHANNELS.dashboardGet);
    ipcMain.removeHandler(IPC_CHANNELS.settingsGet);
    ipcMain.removeHandler(IPC_CHANNELS.settingsUpdate);
    ipcMain.removeHandler(IPC_CHANNELS.settingsDeleteAll);
  };
}
