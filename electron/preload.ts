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
  telegramGetCredentials: "telegram:get-credentials",
  telegramSaveCredentials: "telegram:save-credentials",
  telegramDeleteCredentials: "telegram:delete-credentials",
  accountsList: "accounts:list",
  accountsStartAuth: "accounts:start-auth",
  accountsSubmitCode: "accounts:submit-code",
  accountsSubmitPassword: "accounts:submit-password",
  accountsCancelAuth: "accounts:cancel-auth",
  accountsVerify: "accounts:verify",
  accountsDisconnect: "accounts:disconnect",
  accountsRemove: "accounts:remove",
  linksList: "links:list",
  linksExtract: "links:extract",
  linksAdd: "links:add",
  linksGet: "links:get",
  linksValidate: "links:validate",
  linksOverride: "links:override",
  linksRemove: "links:remove",
  linksCopy: "links:copy",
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
  queueGetAccount: "queue:get-account",
  queuePreviewBatch: "queue:preview-batch",
  queueAddBatch: "queue:add-batch",
  queueStartAccount: "queue:start-account",
  queuePauseAccount: "queue:pause-account",
  queueResumeAccount: "queue:resume-account",
  queueStopAccount: "queue:stop-account",
  queueRetryAccountItem: "queue:retry-account-item",
  queueRemoveAccountItem: "queue:remove-account-item",
  queueClearAccountCompleted: "queue:clear-account-completed",
  queueExportAccount: "queue:export-account",
  historyList: "history:list",
  historyExport: "history:export",
  historyListAccount: "history:list-account",
  historyExportAccount: "history:export-account",
  dashboardGet: "dashboard:get",
  dashboardGetAccount: "dashboard:get-account",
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
    getCredentials: (): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramGetCredentials),
    saveCredentials: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramSaveCredentials, input),
    deleteCredentials: (): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.telegramDeleteCredentials),
  },
  accounts: {
    list: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.accountsList),
    startAuth: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsStartAuth, input),
    submitCode: (code: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsSubmitCode, code),
    submitPassword: (password: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsSubmitPassword, password),
    cancelAuth: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.accountsCancelAuth),
    verify: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsVerify, accountId),
    disconnect: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsDisconnect, accountId),
    remove: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.accountsRemove, accountId),
  },
  links: {
    list: (accountId: number, query: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksList, accountId, query),
    extract: (accountId: number, text: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksExtract, accountId, text),
    add: (accountId: number, text: string): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksAdd, accountId, text),
    get: (accountId: number, linkId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksGet, accountId, linkId),
    validate: (accountId: number, linkId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksValidate, accountId, linkId),
    override: (accountId: number, linkId: number, input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksOverride, accountId, linkId, input),
    remove: (accountId: number, linkId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksRemove, accountId, linkId),
    copy: (accountId: number, linkId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.linksCopy, accountId, linkId),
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
    getAccount: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueGetAccount, accountId),
    previewBatch: (accountId: number, linkIds: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queuePreviewBatch, accountId, linkIds),
    addBatch: (accountId: number, linkIds: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueAddBatch, accountId, linkIds),
    startAccount: (accountId: number, confirmed: boolean): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueStartAccount, accountId, confirmed),
    pauseAccount: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queuePauseAccount, accountId),
    resumeAccount: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueResumeAccount, accountId),
    stopAccount: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueStopAccount, accountId),
    retryAccountItem: (accountId: number, itemId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueRetryAccountItem, accountId, itemId),
    removeAccountItem: (accountId: number, itemId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueRemoveAccountItem, accountId, itemId),
    clearAccountCompleted: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueClearAccountCompleted, accountId),
    exportAccountCsv: (accountId: number, confirmed: boolean): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.queueExportAccount, accountId, confirmed),
  },
  history: {
    list: (query: unknown): Promise<unknown> => ipcRenderer.invoke(CHANNELS.historyList, query),
    exportCsv: (input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.historyExport, input),
    listAccount: (accountId: number, query: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.historyListAccount, accountId, query),
    exportAccountCsv: (accountId: number, input: unknown): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.historyExportAccount, accountId, input),
  },
  dashboard: {
    get: (): Promise<unknown> => ipcRenderer.invoke(CHANNELS.dashboardGet),
    getAccount: (accountId: number): Promise<unknown> =>
      ipcRenderer.invoke(CHANNELS.dashboardGetAccount, accountId),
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
