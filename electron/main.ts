/**
 * TeleJoin Manager - Electron main process.
 *
 * Responsibilities:
 *   1. Enforce a single running instance.
 *   2. Create one hardened BrowserWindow (sandboxed renderer, context
 *      isolation, no Node.js, no new windows, no permission grants).
 *   3. Supervise the local Python backend through BackendManager.
 *   4. Expose a narrow, sender-validated IPC surface to the renderer.
 *   5. Shut down gracefully on window close, Exit, app quit, or signal,
 *      without leaving an orphaned backend process.
 */

import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import {
  app,
  BrowserWindow,
  clipboard,
  dialog,
  Menu,
  Notification,
  session,
  type WebContents,
} from "electron";

import { BackendManager } from "./backend/backend-manager";
import { resolveBackendCommand } from "./backend/backend-locator";
import type { TelegramResult } from "./backend/backend-client";
import type { AppStatePayload, BackendState } from "./backend/types";
import { resetDataDirectory } from "./data-reset";
import { runRendererE2eScenario, type E2eCheck } from "./e2e";
import { registerIpcHandlers, type DeleteAllLocalDataOutcome, type SaveCsvOutcome } from "./ipc/register-ipc";
import { IPC_CHANNELS } from "./ipc/channels";
import { isAllowedRendererRequestUrl, isAllowedRendererUrl } from "./ipc/url-policy";
import { createAppLogger, type AppLogger } from "./logger";
import { QueueNotificationWatcher, type NotificationPayload } from "./notifications";

const isPackaged = app.isPackaged;
const isSmokeTest = !isPackaged && Boolean(process.env.TELEJOIN_SMOKE_REPORT?.trim());

function describeError(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function resolveDataDir(): string {
  // The override exists only for automated smoke tests of the unpackaged app.
  if (!isPackaged) {
    const override = process.env.TELEJOIN_DATA_DIR_OVERRIDE?.trim();
    if (override) {
      return path.resolve(override);
    }
  }
  const localAppData = process.env.LOCALAPPDATA?.trim() || app.getPath("appData");
  return path.join(localAppData, "TeleJoinManager");
}

function resolveDevRendererUrl(): string | null {
  if (isPackaged) {
    return null;
  }
  const raw = process.env.VITE_DEV_SERVER_URL?.trim();
  if (!raw) {
    return null;
  }
  // Only allow the local Vite dev server over plain HTTP on loopback.
  if (!/^http:\/\/127\.0\.0\.1:\d{1,5}\/?$/.test(raw)) {
    return null;
  }
  return raw.replace(/\/+$/, "");
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  void run();
}

async function run(): Promise<void> {
  const dataDir = resolveDataDir();
  const logsDir = path.join(dataDir, "logs");
  const userDataDir = path.join(dataDir, "electron");

  // Keep Chromium's own profile/cache inside the TeleJoin data folder so the
  // application owns a single directory under %LOCALAPPDATA%\TeleJoinManager.
  // app.setPath requires the target directory to exist first.
  fs.mkdirSync(userDataDir, { recursive: true });
  app.setPath("userData", userDataDir);

  const logger: AppLogger = createAppLogger(logsDir);
  logger.info(
    `Electron main starting (version ${app.getVersion()}, packaged=${isPackaged}, pid=${process.pid})`
  );

  const devRendererUrl = resolveDevRendererUrl();
  const rendererIndexPath = path.join(app.getAppPath(), "frontend", "dist", "index.html");
  const allowedRendererUrl = devRendererUrl
    ? `${devRendererUrl}/`
    : pathToFileURL(rendererIndexPath).href;

  const smokeReportPath = !isPackaged ? process.env.TELEJOIN_SMOKE_REPORT?.trim() : undefined;
  const e2eReportPath = !isPackaged ? process.env.TELEJOIN_E2E_REPORT?.trim() : undefined;
  const isE2eTest = Boolean(e2eReportPath);
  const smokeProblems: string[] = [];
  let rendererReady = false;
  let smokeFinalized = false;
  let e2eStarted = false;

  let mainWindow: BrowserWindow | null = null;
  let quitting = false;
  let quitPromise: Promise<void> | null = null;
  let pendingDataReset = false;
  let queueNotifications: QueueNotificationWatcher | null = null;
  const activeNotifications = new Set<Notification>();

  const manager = new BackendManager({
    resolveCommand: () =>
      resolveBackendCommand({
        isPackaged,
        appPath: app.getAppPath(),
        resourcesPath: process.resourcesPath,
      }),
    dataDir,
    logsDir,
    startupTimeoutMs: 30_000,
    shutdownTimeoutMs: 10_000,
    requestTimeoutMs: 3_000,
    log: (level, message) => {
      if (level === "ERROR") {
        logger.error(message);
      } else if (level === "WARN") {
        logger.warn(message);
      } else {
        logger.info(message);
      }
    },
  });

  function getPayload(): AppStatePayload {
    return {
      backend: manager.getState(),
      appVersion: app.getVersion(),
      isPackaged,
      dataDir,
      logsDir,
      platform: process.platform,
    };
  }

  function pushState(): void {
    const win = mainWindow;
    if (win && !win.isDestroyed() && !win.webContents.isDestroyed()) {
      win.webContents.send(IPC_CHANNELS.backendState, getPayload());
    }
  }

  function showNativeNotification(payload: NotificationPayload): void {
    if (!Notification.isSupported()) {
      return;
    }
    const notification = new Notification({
      title: payload.title,
      body: payload.body,
      silent: false,
    });
    activeNotifications.add(notification);
    notification.on("click", () => {
      const win = mainWindow;
      if (win && !win.isDestroyed()) {
        if (win.isMinimized()) {
          win.restore();
        }
        win.show();
        win.focus();
      }
    });
    notification.on("close", () => {
      activeNotifications.delete(notification);
    });
    notification.show();
  }

  async function saveCsvWithDialog(
    suggestedFilename: string,
    content: string
  ): Promise<TelegramResult<SaveCsvOutcome>> {
    const safeName = path.basename(suggestedFilename);
    if (
      safeName !== suggestedFilename ||
      !/^[A-Za-z0-9._-]+\.csv$/i.test(safeName)
    ) {
      return {
        ok: false,
        error: {
          code: "invalid_request",
          message: "The export filename is not valid.",
          hint: "Retry the export from the application.",
          retryAfter: null,
          status: 0,
        },
      };
    }
    try {
      const options: Electron.SaveDialogOptions = {
        title: "Save TeleJoin CSV export",
        defaultPath: path.join(app.getPath("documents"), safeName),
        filters: [{ name: "CSV files", extensions: ["csv"] }],
      };
      const win = mainWindow;
      const result =
        win && !win.isDestroyed()
          ? await dialog.showSaveDialog(win, options)
          : await dialog.showSaveDialog(options);
      if (result.canceled || !result.filePath) {
        return { ok: true, data: { saved: false, filePath: null } };
      }
      fs.writeFileSync(result.filePath, content, "utf8");
      logger.info(`CSV export saved (filename=${safeName}, bytes=${Buffer.byteLength(content, "utf8")})`);
      return { ok: true, data: { saved: true, filePath: result.filePath } };
    } catch (error) {
      logger.error(`CSV export failed: ${describeError(error)}`);
      return {
        ok: false,
        error: {
          code: "export_failed",
          message: "The CSV file could not be saved.",
          hint: "Choose another folder or check file permissions, then retry.",
          retryAfter: null,
          status: 0,
        },
      };
    }
  }

  async function deleteAllLocalData(): Promise<TelegramResult<DeleteAllLocalDataOutcome>> {
    logger.info("Delete all local data confirmed; stopping backend and clearing data");
    queueNotifications?.stop();
    queueNotifications = null;
    try {
      await manager.stop();
    } catch (error) {
      logger.error(`Error while stopping backend for data deletion: ${describeError(error)}`);
    }
    try {
      await session.defaultSession.clearStorageData();
      await session.defaultSession.clearCache();
    } catch {
      // Chromium may already be tearing down; directory cleanup still runs.
    }
    pendingDataReset = true;
    try {
      const result = resetDataDirectory(dataDir);
      setTimeout(() => {
        void requestQuit("delete-all-data");
      }, 300);
      return {
        ok: true,
        data: { removed: result.removed.length, failed: result.failed.length },
      };
    } catch (error) {
      logger.error(`Could not delete local data: ${describeError(error)}`);
      return {
        ok: false,
        error: {
          code: "delete_failed",
          message: "Local data could not be deleted.",
          hint: "Close TeleJoin Manager and remove the data folder manually, or check the logs folder.",
          retryAfter: null,
          status: 0,
        },
      };
    }
  }

  function requestQuit(reason: string, exitCode = 0): Promise<void> {
    if (quitPromise) {
      return quitPromise;
    }
    quitting = true;
    queueNotifications?.stop();
    queueNotifications = null;
    logger.info(`Shutdown requested (${reason})`);

    quitPromise = (async () => {
      try {
        await manager.stop();
      } catch (error) {
        logger.error(`Error while stopping backend: ${describeError(error)}`);
      }
      const win = mainWindow;
      if (win && !win.isDestroyed()) {
        win.destroy();
      }
      logger.info(`Shutdown complete (exit code ${exitCode})`);
      if (pendingDataReset) {
        try {
          resetDataDirectory(dataDir);
        } catch (error) {
          logger.error(`Final data cleanup failed: ${describeError(error)}`);
        }
      }
      app.exit(exitCode);
    })();

    return quitPromise;
  }

  function writeSmokeReport(): void {
    if (!smokeReportPath) {
      return;
    }
    try {
      fs.mkdirSync(path.dirname(smokeReportPath), { recursive: true });
      fs.writeFileSync(
        smokeReportPath,
        `${JSON.stringify(
          {
            reportVersion: 1,
            rendererReady,
            rendererUrl: allowedRendererUrl,
            backend: manager.getState(),
            appVersion: app.getVersion(),
            isPackaged,
            dataDir,
            logsDir,
            problems: smokeProblems,
          },
          null,
          2
        )}\n`,
        "utf8"
      );
    } catch (error) {
      logger.error(`Could not write smoke report: ${describeError(error)}`);
    }
  }

  function finalizeSmoke(exitCode: number): void {
    if (!smokeReportPath || smokeFinalized) {
      return;
    }
    smokeFinalized = true;
    writeSmokeReport();
    setTimeout(() => {
      void requestQuit("smoke-test", exitCode);
    }, 200);
  }

  function maybeWriteSmokeReport(): void {
    if (!smokeReportPath || !rendererReady || smokeFinalized) {
      return;
    }
    const state = manager.getState();
    if (state.phase === "ready") {
      finalizeSmoke(0);
    } else if (state.phase === "failed") {
      finalizeSmoke(1);
    }
  }

  function writeE2eReport(checks: E2eCheck[]): void {
    if (!e2eReportPath) {
      return;
    }
    try {
      fs.mkdirSync(path.dirname(e2eReportPath), { recursive: true });
      fs.writeFileSync(
        e2eReportPath,
        `${JSON.stringify(
          {
            reportVersion: 1,
            ok: checks.length > 0 && checks.every((item) => item.ok),
            checks,
            rendererReady,
            rendererUrl: allowedRendererUrl,
            backend: manager.getState(),
            appVersion: app.getVersion(),
            isPackaged,
            dataDir,
            logsDir,
          },
          null,
          2
        )}\n`,
        "utf8"
      );
    } catch (error) {
      logger.error(`Could not write E2E report: ${describeError(error)}`);
    }
  }

  async function runE2e(): Promise<void> {
    if (
      !e2eReportPath ||
      e2eStarted ||
      smokeFinalized ||
      !rendererReady ||
      manager.getState().phase !== "ready"
    ) {
      return;
    }
    e2eStarted = true;
    logger.info("E2E scenario starting");
    let checks: E2eCheck[];
    try {
      const win = mainWindow;
      if (!win || win.isDestroyed()) {
        throw new Error("Main window is not available");
      }
      checks = await runRendererE2eScenario(win.webContents);
    } catch (error) {
      checks = [
        { name: "E2E scenario startup", ok: false, detail: describeError(error) },
      ];
    }
    const ok = checks.length > 0 && checks.every((item) => item.ok);
    writeE2eReport(checks);
    logger.info(`E2E scenario finished (ok=${ok}, checks=${checks.length})`);
    setTimeout(() => {
      void requestQuit("e2e-test", ok ? 0 : 1);
    }, 250);
  }

  manager.on("state-changed", (state: BackendState) => {
    const detail = state.failure ? ` (${state.failure.code}: ${state.failure.message})` : "";
    logger.info(`Backend state: ${state.phase}${detail}`);
    pushState();
    maybeWriteSmokeReport();
    void runE2e();

    if (state.phase === "ready") {
      const client = manager.getClient();
      if (client && !queueNotifications) {
        queueNotifications = new QueueNotificationWatcher({
          client,
          notify: showNativeNotification,
          log: (message) => logger.warn(message),
        });
        queueNotifications.start();
      }
    } else if (queueNotifications) {
      queueNotifications.stop();
      queueNotifications = null;
    }
  });

  registerIpcHandlers({
    getWindow: () => mainWindow,
    allowedRendererUrl,
    manager,
    getPayload,
    getBackendClient: () => manager.getClient(),
    logsDir,
    requestQuit: (reason) => {
      void requestQuit(reason);
    },
    onRendererReady: () => {
      if (!rendererReady) {
        rendererReady = true;
        logger.info("Renderer reported ready through IPC");
        maybeWriteSmokeReport();
        void runE2e();
      }
    },
    saveCsv: saveCsvWithDialog,
    deleteAllLocalData,
    writeClipboard: (text: string) => {
      clipboard.writeText(text);
    },
  });

  function createWindow(): BrowserWindow {
    const preloadPath = path.join(__dirname, "preload.js");
    const win = new BrowserWindow({
      width: 1180,
      height: 780,
      minWidth: 940,
      minHeight: 640,
      show: false,
      backgroundColor: "#020617",
      title: "TeleJoin Manager",
      autoHideMenuBar: true,
      webPreferences: {
        preload: preloadPath,
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        nodeIntegrationInWorker: false,
        nodeIntegrationInSubFrames: false,
        webSecurity: true,
        allowRunningInsecureContent: false,
        webviewTag: false,
        spellcheck: false,
        navigateOnDragDrop: false,
        devTools: !isPackaged,
      },
    });

    win.once("ready-to-show", () => {
      if (!isSmokeTest && !isE2eTest && !win.isDestroyed()) {
        win.show();
      }
    });

    win.on("close", (event) => {
      if (!quitting) {
        event.preventDefault();
        void requestQuit("window-close");
      }
    });

    win.on("closed", () => {
      if (mainWindow === win) {
        mainWindow = null;
      }
    });

    const contents = win.webContents;

    contents.setWindowOpenHandler(() => ({ action: "deny" }));

    const blockForeignNavigation = (event: Electron.Event, url: string): void => {
      if (!isAllowedRendererUrl(url, allowedRendererUrl)) {
        logger.warn("Blocked navigation to a non-application URL");
        event.preventDefault();
      }
    };
    contents.on("will-navigate", blockForeignNavigation);
    contents.on("will-redirect", blockForeignNavigation);
    contents.on("will-frame-navigate", (details) => {
      if (!isAllowedRendererUrl(details.url, allowedRendererUrl)) {
        logger.warn("Blocked a non-application frame navigation");
        details.preventDefault();
      }
    });
    contents.on("will-attach-webview", (event) => {
      event.preventDefault();
    });

    contents.on("did-fail-load", (_event, errorCode, errorDescription, validatedUrl, isMainFrame) => {
      // -3 is ERR_ABORTED, which happens on normal in-app reloads/navigation.
      if (!isMainFrame || errorCode === -3) {
        return;
      }
      const detail = `Renderer failed to load (${errorCode} ${errorDescription}) from ${validatedUrl}`;
      logger.error(detail);
      smokeProblems.push(detail);
      if (isSmokeTest) {
        finalizeSmoke(1);
      }
    });

    contents.on("render-process-gone", (_event, details) => {
      const detail = `Renderer process exited unexpectedly (reason=${details.reason}, exitCode=${details.exitCode})`;
      logger.error(detail);
      if (isSmokeTest) {
        smokeProblems.push(detail);
        finalizeSmoke(1);
      }
    });

    if (devRendererUrl) {
      void win.loadURL(`${devRendererUrl}/`).catch((error: unknown) => {
        const detail = `Could not load the development renderer: ${describeError(error)}`;
        logger.error(detail);
        smokeProblems.push(detail);
        if (isSmokeTest) {
          finalizeSmoke(1);
        }
      });
    } else if (!fs.existsSync(rendererIndexPath)) {
      const detail = `Renderer build not found at ${rendererIndexPath}. Run "npm run build:renderer" first.`;
      logger.error(detail);
      smokeProblems.push(detail);
      if (isSmokeTest) {
        finalizeSmoke(1);
      }
    } else {
      void win.loadFile(rendererIndexPath).catch((error: unknown) => {
        const detail = `Could not load the renderer: ${describeError(error)}`;
        logger.error(detail);
        smokeProblems.push(detail);
        if (isSmokeTest) {
          finalizeSmoke(1);
        }
      });
    }

    return win;
  }

  function applySessionHardening(target: WebContents): void {
    target.on("will-attach-webview", (event) => {
      event.preventDefault();
    });
    target.setWindowOpenHandler(() => ({ action: "deny" }));
  }

  app.on("web-contents-created", (_event, contents) => {
    applySessionHardening(contents);
  });

  app.on("second-instance", () => {
    const win = mainWindow;
    if (win && !win.isDestroyed()) {
      if (win.isMinimized()) {
        win.restore();
      }
      win.show();
      win.focus();
    }
  });

  app.on("before-quit", (event) => {
    if (!quitting) {
      event.preventDefault();
      void requestQuit("app-quit");
    }
  });

  app.on("window-all-closed", () => {
    if (!quitting) {
      void requestQuit("all-windows-closed");
    }
  });

  process.on("SIGINT", () => {
    void requestQuit("sigint");
  });
  process.on("SIGTERM", () => {
    void requestQuit("sigterm");
  });

  await app.whenReady();

  Menu.setApplicationMenu(null);

  const defaultSession = session.defaultSession;
  defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => {
    callback(false);
  });
  defaultSession.setPermissionCheckHandler(() => false);
  defaultSession.setDevicePermissionHandler(() => false);

  // Defense in depth in addition to the renderer CSP: the production renderer
  // session cannot make any HTTP(S)/WebSocket request. During development only
  // the local Vite server origin is reachable.
  defaultSession.webRequest.onBeforeRequest((details, callback) => {
    if (
      isAllowedRendererRequestUrl(
        details.url,
        devRendererUrl ? `${devRendererUrl}/` : null
      )
    ) {
      callback({});
      return;
    }
    logger.warn(`Blocked a renderer network request (resourceType=${details.resourceType})`);
    callback({ cancel: true });
  });

  mainWindow = createWindow();

  if (isSmokeTest) {
    const watchdog = setTimeout(() => {
      if (!smokeFinalized) {
        smokeProblems.push("Smoke test timed out before the application became ready");
        finalizeSmoke(1);
      }
    }, 75_000);
    watchdog.unref?.();
  }

  // Start the backend after the window is loading so the renderer can show the
  // loading screen and receive state updates immediately.
  try {
    await manager.start();
  } catch (error) {
    logger.error(`Unexpected error while starting backend: ${describeError(error)}`);
  }
}
