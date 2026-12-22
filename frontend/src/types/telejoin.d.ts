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

export interface OpenLogsResult {
  ok: boolean;
  error: string | null;
}

export interface TelegramAccount {
  telegramUserId: number;
  username: string | null;
  displayName: string | null;
  phoneMasked: string | null;
  connectedAt: string | null;
  lastVerifiedAt: string | null;
}

export interface TelegramAccountStatus {
  connected: boolean;
  account: TelegramAccount | null;
  credentialsSaved: boolean;
}

export interface TelegramAuthStartInput {
  apiId: number | null;
  apiHash: string | null;
  phone: string;
}

export interface TelegramAuthStartResult {
  status: "code_sent";
  phoneMasked: string;
  codeType: string | null;
  timeoutSeconds: number | null;
  nextCodeType: string | null;
}

export interface TelegramAuthVerifyResult {
  status: "connected" | "password_required";
  account: TelegramAccount | null;
}

export interface TelegramActionResponse {
  status: string;
}

export interface TelegramActionError {
  code: string;
  message: string;
  hint: string;
  retryAfter: number | null;
  status: number;
}

export type TelegramResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: TelegramActionError };

export type BackendActionError = TelegramActionError;
export type BackendResult<T> = TelegramResult<T>;

export type QueueStatus = "idle" | "running" | "paused" | "stopped" | "completed";

export type QueueItemStatus =
  | "pending"
  | "processing"
  | "joined"
  | "already_joined"
  | "approval_required"
  | "invalid"
  | "expired"
  | "failed"
  | "rate_limited";

export type LinkType = "public_username" | "private_invite";

export type LinkReviewStatus =
  | "ready"
  | "added"
  | "duplicate_batch"
  | "duplicate_queue"
  | "invalid";

export interface LinkReviewEntry {
  index: number;
  rawDisplay: string;
  status: LinkReviewStatus;
  kind: LinkType | null;
  display: string;
  publicUsername: string | null;
  normalizedUrl: string | null;
  errorCode: string | null;
  errorMessage: string | null;
}

export interface LinkPreviewSummary {
  total: number;
  ready: number;
  duplicateBatch: number;
  duplicateQueue: number;
  invalid: number;
}

export interface LinkPreview {
  entries: LinkReviewEntry[];
  summary: LinkPreviewSummary;
}

export interface LinkAddSummary {
  total: number;
  added: number;
  duplicateBatch: number;
  duplicateQueue: number;
  invalid: number;
}

export interface QueueInfo {
  id: number;
  name: string;
  status: QueueStatus;
  createdAt: string;
  updatedAt: string;
  startedAt: string | null;
  pausedAt: string | null;
  stoppedAt: string | null;
  completedAt: string | null;
}

export interface QueueItem {
  id: number;
  queueId: number;
  position: number;
  linkType: LinkType;
  display: string;
  publicUsername: string | null;
  normalizedUrl: string | null;
  communityId: number | null;
  communityUsername: string | null;
  communityTitle: string | null;
  status: QueueItemStatus;
  errorCode: string | null;
  errorMessage: string | null;
  retryAt: string | null;
  attemptCount: number;
  createdAt: string;
  updatedAt: string;
  processedAt: string | null;
}

export type QueueCounts = Record<QueueItemStatus, number>;

export interface QueueState {
  queue: QueueInfo | null;
  items: QueueItem[];
  counts: QueueCounts;
  total: number;
}

export interface LinkAddResult {
  entries: LinkReviewEntry[];
  summary: LinkAddSummary;
  queue: QueueState;
}

export interface ClearCompletedResult {
  removed: number;
  state: QueueState;
}

export interface HistoryEvent {
  id: number;
  eventType: string;
  queueId: number | null;
  queueItemId: number | null;
  message: string;
  details: Record<string, unknown> | null;
  createdAt: string;
}

export interface HistoryPage {
  events: HistoryEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface HistoryQuery {
  limit?: number;
  offset?: number;
  query?: string;
  eventType?: string;
}

export type AppTheme = "system" | "dark" | "light";

export interface AppSettings {
  theme: AppTheme;
  notificationsEnabled: boolean;
  notifyOnComplete: boolean;
  notifyOnAttention: boolean;
}

export interface DashboardStats {
  queue: QueueInfo | null;
  counts: QueueCounts;
  total: number;
  finished: number;
  successful: number;
  successRate: number | null;
  needsAttention: number;
  pending: number;
  processedLast7Days: number;
  joinedLast7Days: number;
  historyTotal: number;
  eventsLast7Days: number;
  lastActivityAt: string | null;
  recentEvents: HistoryEvent[];
}

export interface SavedExport {
  saved: boolean;
  filePath: string | null;
  rowCount: number;
  truncated: boolean;
  includesPlaintextInvites: boolean;
}

export interface HistoryExportInput {
  confirmed: true;
  query?: string | null;
  eventType?: string | null;
}

export interface DeleteAllLocalDataOutcome {
  removed: number;
  failed: number;
}

export interface TeleJoinSystemApi {
  getState(): Promise<AppStatePayload>;
  retryBackend(): Promise<AppStatePayload>;
  openLogsFolder(): Promise<OpenLogsResult>;
  quit(): Promise<void>;
  onBackendState(listener: (state: AppStatePayload) => void): () => void;
}

export interface TeleJoinTelegramApi {
  getStatus(): Promise<TelegramResult<TelegramAccountStatus>>;
  verifyAccount(): Promise<TelegramResult<TelegramAccountStatus>>;
  startAuth(input: TelegramAuthStartInput): Promise<TelegramResult<TelegramAuthStartResult>>;
  submitCode(code: string): Promise<TelegramResult<TelegramAuthVerifyResult>>;
  submitPassword(password: string): Promise<TelegramResult<TelegramAuthVerifyResult>>;
  cancelAuth(): Promise<TelegramResult<TelegramActionResponse>>;
  logout(): Promise<TelegramResult<TelegramActionResponse>>;
}

export interface TeleJoinQueueApi {
  get(): Promise<BackendResult<QueueState>>;
  previewLinks(text: string): Promise<BackendResult<LinkPreview>>;
  addLinks(text: string): Promise<BackendResult<LinkAddResult>>;
  start(confirmed: boolean): Promise<BackendResult<QueueState>>;
  pause(): Promise<BackendResult<QueueState>>;
  resume(): Promise<BackendResult<QueueState>>;
  stop(): Promise<BackendResult<QueueState>>;
  retryItem(itemId: number): Promise<BackendResult<QueueState>>;
  removeItem(itemId: number): Promise<BackendResult<QueueState>>;
  clearCompleted(): Promise<BackendResult<ClearCompletedResult>>;
  exportCsv(confirmed: boolean): Promise<BackendResult<SavedExport>>;
}

export interface TeleJoinHistoryApi {
  list(query?: HistoryQuery): Promise<BackendResult<HistoryPage>>;
  exportCsv(input: HistoryExportInput): Promise<BackendResult<SavedExport>>;
}

export interface TeleJoinDashboardApi {
  get(): Promise<BackendResult<DashboardStats>>;
}

export interface TeleJoinSettingsApi {
  get(): Promise<BackendResult<AppSettings>>;
  update(settings: AppSettings): Promise<BackendResult<AppSettings>>;
  deleteAllLocalData(confirmed: boolean): Promise<BackendResult<DeleteAllLocalDataOutcome>>;
}

export interface TeleJoinApi {
  system: TeleJoinSystemApi;
  telegram: TeleJoinTelegramApi;
  queue: TeleJoinQueueApi;
  history: TeleJoinHistoryApi;
  dashboard: TeleJoinDashboardApi;
  settings: TeleJoinSettingsApi;
}

declare global {
  interface Window {
    telejoin?: TeleJoinApi;
  }
}

export {};
