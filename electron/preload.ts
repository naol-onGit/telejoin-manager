/**
 * Sandboxed preload script.
 *
 * IMPORTANT: With `sandbox: true`, a preload script cannot require local
 * files, so this file must stay self-contained and only import from
 * "electron". Channel names mirror electron/ipc/channels.ts; the test in
 * tests/electron-preload.test.cjs verifies they stay in sync.
 */

import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";

const CHANNELS = {
  getState: "system:get-state",
  retryBackend: "system:retry-backend",
  openLogsFolder: "system:open-logs-folder",
  quit: "system:quit",
  backendState: "system:backend-state",
  telegramGetStatus: "telegram:get-status",
  telegramVerifyAccount: "telegram:verify-account",
  telegramStartAuth: "telegram:start-auth",
  telegramSubmitCode: "telegram:submit-code",
  telegramSubmitPassword: "telegram:submit-password",
  telegramCancelAuth: "telegram:cancel-auth",
  telegramLogout: "telegram:logout",
  queueGet: "queue:get",
  queuePreviewLinks: "queue:preview-links",
  queueAddLinks: "queue:add-links",
  queueStart: "queue:start",
  queuePause: "queue:pause",
  queueResume: "queue:resume",
  queueStop: "queue:stop",
  queueRetryItem: "queue:retry-item",
  queueRemoveItem: "queue:remove-item",
  queueClearCompleted: "queue:clear-completed",
  queueExport: "queue:export",
  historyList: "history:list",
  historyExport: "history:export",
  dashboardGet: "dashboard:get",
  settingsGet: "settings:get",
  settingsUpdate: "settings:update",
  settingsDeleteAll: "settings:delete-all-local-data",
} as const;

const telejoin = {
  system: {
    getState: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.getState),
    retryBackend: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.retryBackend),
    openLogsFolder: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.openLogsFolder),
    quit: (): Promise<void> => ipcRenderer.invoke(CHANNELS.quit),
    onBackendState: (listener: (state: unknown) => void): (() => void) => {
      if (typeof listener !== "function") {
        throw new TypeError("onBackendState listener must be a function");
      }
      const wrapped = (_event: IpcRendererEvent, state: unknown): void => {
        listener(state);
      };
      ipcRenderer.on(CHANNELS.backendState, wrapped);
      return () => {
        ipcRenderer.removeListener(CHANNELS.backendState, wrapped);
      };
    },
  },
  telegram: {
    getStatus: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.telegramGetStatus),
    verifyAccount: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.telegramVerifyAccount),
    startAuth: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramStartAuth, input),
    submitCode: (code: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramSubmitCode, code),
    submitPassword: (password: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramSubmitPassword, password),
    cancelAuth: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.telegramCancelAuth),
    logout: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.telegramLogout),
  },
  queue: {
    get: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.queueGet),
    previewLinks: (text: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queuePreviewLinks, text),
    addLinks: (text: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueAddLinks, text),
    start: (confirmed: boolean): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueStart, confirmed),
    pause: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.queuePause),
    resume: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.queueResume),
    stop: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.queueStop),
    retryItem: (itemId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueRetryItem, itemId),
    removeItem: (itemId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueRemoveItem, itemId),
    clearCompleted: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.queueClearCompleted),
    exportCsv: (confirmed: boolean): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueExport, confirmed),
  },
  history: {
    list: (query: unknown): Promise<unknown> => ipcRenderer.invoke(CHANNELS.historyList, query),
    exportCsv: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.historyExport, input),
  },
  dashboard: {
    get: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.dashboardGet),
  },
  settings: {
    get: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.settingsGet),
    update: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.settingsUpdate, input),
    deleteAllLocalData: (confirmed: boolean): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.settingsDeleteAll, confirmed),
  },
};

contextBridge.exposeInMainWorld("telejoin", telejoin);
