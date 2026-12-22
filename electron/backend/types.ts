/** Backend process state shared by the manager, IPC layer, and renderer payloads. */

export type BackendPhase = "stopped" | "starting" | "ready" | "stopping" | "failed";

export type FailureCode =
  | "locator_failed"
  | "spawn_failed"
  | "startup_failed_event"
  | "startup_timeout"
  | "exited_early"
  | "health_failed"
  | "crashed";

export interface BackendFailure {
  code: FailureCode;
  message: string;
  hint: string;
  exitCode: number | null;
  stderrTail: string[];
}

export interface BackendState {
  phase: BackendPhase;
  version: string | null;
  pid: number | null;
  port: number | null;
  schemaRevision: string | null;
  databaseStatus: "ok" | "unavailable" | null;
  startedAt: string | null;
  failure: BackendFailure | null;
}

export interface AppStatePayload {
  backend: BackendState;
  appVersion: string;
  isPackaged: boolean;
  dataDir: string;
  logsDir: string;
  platform: string;
}

export function initialBackendState(): BackendState {
  return {
    phase: "stopped",
    version: null,
    pid: null,
    port: null,
    schemaRevision: null,
    databaseStatus: null,
    startedAt: null,
    failure: null,
  };
}

export function cloneBackendState(state: BackendState): BackendState {
  const failure = state.failure
    ? { ...state.failure, stderrTail: [...state.failure.stderrTail] }
    : null;
  return { ...state, failure };
}
