/**
 * Minimal authenticated client for the loopback backend API.
 *
 * Only Electron main uses this client. The per-launch token is held in memory
 * and sent on the X-TeleJoin-Token header; it is never placed in a URL or log.
 * Telegram credentials, codes, and passwords pass through this client to the
 * local backend only and are never logged here.
 */

export interface BackendHealth {
  status: "ok" | "degraded";
  service: string;
  version: string;
  uptime_seconds: number;
  database: {
    status: "ok" | "unavailable";
    schema_revision: string | null;
  };
}

export interface BackendClientOptions {
  port: number;
  token: string;
  requestTimeoutMs?: number;
  fetchImpl?: typeof fetch;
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

export interface TelegramCredentialsStatus {
  configured: boolean;
}

export interface TelegramCredentialsInput {
  apiId: number;
  apiHash: string;
}

export type AccountKind = "telegram" | "legacy_v1";
export type AccountConnectionStatus = "connected" | "disconnected" | "attention" | "removed";

export interface TelegramAccountRecord {
  id: number;
  accountKind: AccountKind;
  connectionStatus: AccountConnectionStatus;
  connected: boolean;
  readOnly: boolean;
  telegramUserId: number | null;
  username: string | null;
  displayName: string | null;
  phoneMasked: string | null;
  connectedAt: string | null;
  lastVerifiedAt: string | null;
  removedAt: string | null;
}

export interface AccountAuthStartInput {
  phone: string;
  accountId?: number | null;
}

export interface AccountAuthStartResult {
  status: "code_sent";
  phoneMasked: string;
  codeType: string | null;
  timeoutSeconds: number | null;
  nextCodeType: string | null;
  targetAccountId: number | null;
}

export interface AccountAuthVerifyResult {
  status: "connected" | "password_required";
  account: TelegramAccountRecord | null;
}

export interface TelegramAccountsResponse {
  accounts: TelegramAccountRecord[];
}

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
  accountId: number | null;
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
  collectedLinkId: number | null;
  batchNumber: number | null;
  batchPosition: number | null;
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
  accountId: number | null;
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

export interface ExportFile {
  filename: string;
  content: string;
  rowCount: number;
  truncated: boolean;
  includesPlaintextInvites: boolean;
}

export interface HistoryExportInput {
  query?: string | null;
  eventType?: string | null;
}

export type CollectedLinkStatus =
  | "pending_validation"
  | "active"
  | "expired"
  | "invalid"
  | "joined"
  | "already_member"
  | "approval_pending"
  | "failed"
  | "rate_limited";

export type LinkAccessRequirement = "direct" | "approval_required" | "unknown";

export interface CollectedLinkRecord {
  id: number;
  accountId: number;
  linkType: LinkType;
  display: string;
  publicUsername: string | null;
  normalizedUrl: string | null;
  originalUrl: string | null;
  communityId: number | null;
  communityName: string | null;
  communityUsername: string | null;
  accessRequirement: LinkAccessRequirement;
  status: string;
  effectiveStatus: string;
  manualOverrideStatus: string | null;
  manualOverrideNote: string | null;
  manualOverrideAt: string | null;
  lastValidatedAt: string | null;
  validationEvidenceCode: string | null;
  validationEvidenceMessage: string | null;
  addedAt: string;
  updatedAt: string;
  removedAt: string | null;
}

export type CollectedLinkReviewStatus =
  | "ready"
  | "added"
  | "duplicate_library"
  | "duplicate_batch"
  | "invalid";

export interface CollectedLinkReviewEntry {
  index: number;
  status: CollectedLinkReviewStatus;
  linkId: number | null;
  linkType: LinkType | null;
  display: string;
  rawDisplay: string;
  publicUsername: string | null;
  normalizedUrl: string | null;
  errorCode: string | null;
  errorMessage: string | null;
}

export interface CollectedLinkExtractSummary {
  total: number;
  ready: number;
  duplicateLibrary: number;
  duplicateBatch: number;
  invalid: number;
}

export interface CollectedLinkAddSummary {
  total: number;
  added: number;
  duplicateLibrary: number;
  duplicateBatch: number;
  invalid: number;
}

export interface CollectedLinkExtractResult {
  entries: CollectedLinkReviewEntry[];
  summary: CollectedLinkExtractSummary;
}

export interface CollectedLinkAddResult {
  entries: CollectedLinkReviewEntry[];
  summary: CollectedLinkAddSummary;
}

export interface CollectedLinkListQuery {
  status?: string | null;
  accessRequirement?: LinkAccessRequirement | null;
  search?: string | null;
  includeRemoved?: boolean;
  limit?: number;
  offset?: number;
}

export interface CollectedLinkListPage {
  links: CollectedLinkRecord[];
  total: number;
  limit: number;
  offset: number;
  counts: Record<string, number>;
}

export interface CollectedLinkOverrideInput {
  status: CollectedLinkStatus | null;
  note?: string | null;
}

export interface LinkCopyResolution {
  linkId: number;
  linkType: LinkType;
  url: string;
}

export interface LinkCopyOutcome {
  linkId: number;
  linkType: LinkType;
  copied: boolean;
}

export type QueueBatchOutcome =
  | "eligible"
  | "approval_required"
  | "needs_validation"
  | "already_member"
  | "invalid"
  | "expired"
  | "unavailable"
  | "duplicate_batch"
  | "duplicate_queue"
  | "already_queued"
  | "missing";

export interface QueueBatchEntry {
  linkId: number;
  display: string | null;
  linkType: LinkType | null;
  status: string | null;
  effectiveStatus: string | null;
  accessRequirement: LinkAccessRequirement | null;
  outcome: QueueBatchOutcome;
  eligible: boolean;
  requiresApproval: boolean;
  needsValidation: boolean;
  added: boolean;
}

export interface QueueBatchSummary {
  total: number;
  eligible: number;
  added: number;
  approvalRequired: number;
  alreadyMember: number;
  invalid: number;
  expired: number;
  unavailable: number;
  needsValidation: number;
  duplicateBatch: number;
  duplicateQueue: number;
  missing: number;
  alreadyQueued: number;
}

export interface QueueBatchPreview {
  entries: QueueBatchEntry[];
  summary: QueueBatchSummary;
}

export interface QueueBatchAddResult {
  entries: QueueBatchEntry[];
  summary: QueueBatchSummary;
  queue: QueueState;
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

export type BackendResult<T> = TelegramResult<T>;

const DEFAULT_AUTH_TIMEOUT_MS = 90_000;
const VERIFY_TIMEOUT_MS = 60_000;
const STATUS_TIMEOUT_MS = 10_000;
const LOGOUT_TIMEOUT_MS = 30_000;
const QUEUE_READ_TIMEOUT_MS = 15_000;
const QUEUE_WRITE_TIMEOUT_MS = 30_000;
const HISTORY_TIMEOUT_MS = 15_000;
const DASHBOARD_TIMEOUT_MS = 15_000;
const EXPORT_TIMEOUT_MS = 60_000;
const JSON_HEADERS = { "Content-Type": "application/json" };
const THEMES: readonly AppTheme[] = ["system", "dark", "light"];

const QUEUE_STATUSES: readonly QueueStatus[] = [
  "idle",
  "running",
  "paused",
  "stopped",
  "completed",
];
const QUEUE_ITEM_STATUSES: readonly QueueItemStatus[] = [
  "pending",
  "processing",
  "joined",
  "already_joined",
  "approval_required",
  "invalid",
  "expired",
  "failed",
  "rate_limited",
];
const LINK_TYPES: readonly LinkType[] = ["public_username", "private_invite"];
const LINK_REVIEW_STATUSES: readonly LinkReviewStatus[] = [
  "ready",
  "added",
  "duplicate_batch",
  "duplicate_queue",
  "invalid",
];
const ACCOUNT_KINDS: readonly AccountKind[] = ["telegram", "legacy_v1"];
const ACCOUNT_CONNECTION_STATUSES: readonly AccountConnectionStatus[] = [
  "connected",
  "disconnected",
  "attention",
  "removed",
];
const ACCESS_REQUIREMENTS: readonly LinkAccessRequirement[] = [
  "direct",
  "approval_required",
  "unknown",
];
const COLLECTED_LINK_REVIEW_STATUSES: readonly CollectedLinkReviewStatus[] = [
  "ready",
  "added",
  "duplicate_library",
  "duplicate_batch",
  "invalid",
];
const COLLECTED_LINK_STATUSES: readonly CollectedLinkStatus[] = [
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
const QUEUE_BATCH_OUTCOMES: readonly QueueBatchOutcome[] = [
  "eligible",
  "approval_required",
  "needs_validation",
  "already_member",
  "invalid",
  "expired",
  "unavailable",
  "duplicate_batch",
  "duplicate_queue",
  "already_queued",
  "missing",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function parseTelegramAccount(value: unknown): TelegramAccount | null {
  if (!isRecord(value) || typeof value.telegram_user_id !== "number") {
    return null;
  }
  return {
    telegramUserId: value.telegram_user_id,
    username: asString(value.username),
    displayName: asString(value.display_name),
    phoneMasked: asString(value.phone_masked),
    connectedAt: asString(value.connected_at),
    lastVerifiedAt: asString(value.last_verified_at),
  };
}

function parseTelegramStatus(body: unknown): TelegramAccountStatus {
  if (!isRecord(body) || typeof body.connected !== "boolean") {
    throw new Error("The local service returned an unexpected Telegram status.");
  }
  return {
    connected: body.connected,
    account: parseTelegramAccount(body.account),
    credentialsSaved: body.credentials_saved === true,
  };
}

function parseTelegramStart(body: unknown): TelegramAuthStartResult {
  if (
    !isRecord(body) ||
    body.status !== "code_sent" ||
    typeof body.phone_masked !== "string"
  ) {
    throw new Error("The local service returned an unexpected Telegram response.");
  }
  return {
    status: "code_sent",
    phoneMasked: body.phone_masked,
    codeType: asString(body.code_type),
    timeoutSeconds: asNumber(body.timeout_seconds),
    nextCodeType: asString(body.next_code_type),
  };
}

function parseTelegramVerify(body: unknown): TelegramAuthVerifyResult {
  if (
    !isRecord(body) ||
    (body.status !== "connected" && body.status !== "password_required")
  ) {
    throw new Error("The local service returned an unexpected Telegram response.");
  }
  return {
    status: body.status,
    account: parseTelegramAccount(body.account),
  };
}

function parseTelegramAction(body: unknown): TelegramActionResponse {
  if (!isRecord(body) || typeof body.status !== "string") {
    throw new Error("The local service returned an unexpected Telegram response.");
  }
  return { status: body.status };
}

function malformed(field: string): never {
  throw new Error(`The local service returned an unexpected queue response (${field}).`);
}

function asOneOf<T extends string>(value: unknown, allowed: readonly T[]): T | null {
  return typeof value === "string" && (allowed as readonly string[]).includes(value)
    ? (value as T)
    : null;
}

function readBoolean(value: unknown, field: string): boolean {
  if (typeof value !== "boolean") {
    malformed(field);
  }
  return value;
}

function readString(value: unknown, field: string): string {
  if (typeof value !== "string") {
    malformed(field);
  }
  return value;
}

function readNullableString(value: unknown, field: string): string | null {
  if (value === null || value === undefined) {
    return null;
  }
  return readString(value, field);
}

function readNumber(value: unknown, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    malformed(field);
  }
  return value;
}

function readNullableNumber(value: unknown, field: string): number | null {
  if (value === null || value === undefined) {
    return null;
  }
  return readNumber(value, field);
}

function parseLinkReviewEntry(value: unknown): LinkReviewEntry {
  if (!isRecord(value)) {
    malformed("entries");
  }
  const status = asOneOf(value.status, LINK_REVIEW_STATUSES);
  if (status === null) {
    malformed("entries.status");
  }
  let kind: LinkType | null = null;
  if (value.kind !== null && value.kind !== undefined) {
    kind = asOneOf(value.kind, LINK_TYPES);
    if (kind === null) {
      malformed("entries.kind");
    }
  }
  return {
    index: readNumber(value.index, "entries.index"),
    rawDisplay: readString(value.raw_display, "entries.raw_display"),
    status,
    kind,
    display: readString(value.display, "entries.display"),
    publicUsername: readNullableString(value.public_username, "entries.public_username"),
    normalizedUrl: readNullableString(value.normalized_url, "entries.normalized_url"),
    errorCode: readNullableString(value.error_code, "entries.error_code"),
    errorMessage: readNullableString(value.error_message, "entries.error_message"),
  };
}

function parseLinkPreviewSummary(value: unknown): LinkPreviewSummary {
  if (!isRecord(value)) {
    malformed("summary");
  }
  return {
    total: readNumber(value.total, "summary.total"),
    ready: readNumber(value.ready, "summary.ready"),
    duplicateBatch: readNumber(value.duplicate_batch, "summary.duplicate_batch"),
    duplicateQueue: readNumber(value.duplicate_queue, "summary.duplicate_queue"),
    invalid: readNumber(value.invalid, "summary.invalid"),
  };
}

function parseLinkAddSummary(value: unknown): LinkAddSummary {
  if (!isRecord(value)) {
    malformed("summary");
  }
  return {
    total: readNumber(value.total, "summary.total"),
    added: readNumber(value.added, "summary.added"),
    duplicateBatch: readNumber(value.duplicate_batch, "summary.duplicate_batch"),
    duplicateQueue: readNumber(value.duplicate_queue, "summary.duplicate_queue"),
    invalid: readNumber(value.invalid, "summary.invalid"),
  };
}

function parseLinkPreview(body: unknown): LinkPreview {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("entries");
  }
  return {
    entries: body.entries.map(parseLinkReviewEntry),
    summary: parseLinkPreviewSummary(body.summary),
  };
}

function parseQueueInfo(value: unknown): QueueInfo | null {
  if (value === null || value === undefined) {
    return null;
  }
  if (!isRecord(value)) {
    malformed("queue");
  }
  const status = asOneOf(value.status, QUEUE_STATUSES);
  if (status === null) {
    malformed("queue.status");
  }
  return {
    id: readNumber(value.id, "queue.id"),
    name: readString(value.name, "queue.name"),
    status,
    createdAt: readString(value.created_at, "queue.created_at"),
    updatedAt: readString(value.updated_at, "queue.updated_at"),
    startedAt: readNullableString(value.started_at, "queue.started_at"),
    pausedAt: readNullableString(value.paused_at, "queue.paused_at"),
    stoppedAt: readNullableString(value.stopped_at, "queue.stopped_at"),
    completedAt: readNullableString(value.completed_at, "queue.completed_at"),
    accountId: readNullableNumber(value.account_id, "queue.account_id"),
  };
}

function parseQueueItem(value: unknown): QueueItem {
  if (!isRecord(value)) {
    malformed("items");
  }
  const linkType = asOneOf(value.link_type, LINK_TYPES);
  if (linkType === null) {
    malformed("items.link_type");
  }
  const status = asOneOf(value.status, QUEUE_ITEM_STATUSES);
  if (status === null) {
    malformed("items.status");
  }
  return {
    id: readNumber(value.id, "items.id"),
    queueId: readNumber(value.queue_id, "items.queue_id"),
    position: readNumber(value.position, "items.position"),
    linkType,
    display: readString(value.display, "items.display"),
    publicUsername: readNullableString(value.public_username, "items.public_username"),
    normalizedUrl: readNullableString(value.normalized_url, "items.normalized_url"),
    communityId: readNullableNumber(value.community_id, "items.community_id"),
    communityUsername: readNullableString(value.community_username, "items.community_username"),
    communityTitle: readNullableString(value.community_title, "items.community_title"),
    status,
    errorCode: readNullableString(value.error_code, "items.error_code"),
    errorMessage: readNullableString(value.error_message, "items.error_message"),
    retryAt: readNullableString(value.retry_at, "items.retry_at"),
    attemptCount: readNumber(value.attempt_count, "items.attempt_count"),
    createdAt: readString(value.created_at, "items.created_at"),
    updatedAt: readString(value.updated_at, "items.updated_at"),
    processedAt: readNullableString(value.processed_at, "items.processed_at"),
    collectedLinkId: readNullableNumber(value.collected_link_id, "items.collected_link_id"),
    batchNumber: readNullableNumber(value.batch_number, "items.batch_number"),
    batchPosition: readNullableNumber(value.batch_position, "items.batch_position"),
  };
}

function parseQueueCounts(value: unknown): QueueCounts {
  if (!isRecord(value)) {
    malformed("counts");
  }
  const counts = {} as QueueCounts;
  for (const status of QUEUE_ITEM_STATUSES) {
    counts[status] = readNumber(value[status], `counts.${status}`);
  }
  return counts;
}

function parseQueueState(value: unknown): QueueState {
  if (!isRecord(value) || !Array.isArray(value.items)) {
    malformed("queue state");
  }
  return {
    queue: parseQueueInfo(value.queue),
    items: value.items.map(parseQueueItem),
    counts: parseQueueCounts(value.counts),
    total: readNumber(value.total, "total"),
  };
}

function parseLinkAddResult(body: unknown): LinkAddResult {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("entries");
  }
  return {
    entries: body.entries.map(parseLinkReviewEntry),
    summary: parseLinkAddSummary(body.summary),
    queue: parseQueueState(body.queue),
  };
}

function parseClearCompletedResult(body: unknown): ClearCompletedResult {
  if (!isRecord(body)) {
    malformed("clear completed");
  }
  return {
    removed: readNumber(body.removed, "removed"),
    state: parseQueueState(body.state),
  };
}

function parseHistoryEvent(value: unknown): HistoryEvent {
  if (!isRecord(value)) {
    malformed("events");
  }
  let details: Record<string, unknown> | null = null;
  const rawDetails = value.details;
  if (rawDetails !== null && rawDetails !== undefined) {
    if (!isRecord(rawDetails)) {
      malformed("events.details");
    }
    details = rawDetails;
  }
  return {
    id: readNumber(value.id, "events.id"),
    eventType: readString(value.event_type, "events.event_type"),
    queueId: readNullableNumber(value.queue_id, "events.queue_id"),
    queueItemId: readNullableNumber(value.queue_item_id, "events.queue_item_id"),
    accountId: readNullableNumber(value.account_id, "events.account_id"),
    message: readString(value.message, "events.message"),
    details,
    createdAt: readString(value.created_at, "events.created_at"),
  };
}

function parseHistoryPage(body: unknown): HistoryPage {
  if (!isRecord(body) || !Array.isArray(body.events)) {
    malformed("events");
  }
  return {
    events: body.events.map(parseHistoryEvent),
    total: readNumber(body.total, "total"),
    limit: readNumber(body.limit, "limit"),
    offset: readNumber(body.offset, "offset"),
  };
}

function parseAppSettings(body: unknown): AppSettings {
  if (!isRecord(body)) {
    malformed("settings");
  }
  const theme = asOneOf(body.theme, THEMES);
  if (theme === null) {
    malformed("settings.theme");
  }
  for (const field of [
    "notifications_enabled",
    "notify_on_complete",
    "notify_on_attention",
  ] as const) {
    if (typeof body[field] !== "boolean") {
      malformed(`settings.${field}`);
    }
  }
  return {
    theme,
    notificationsEnabled: body.notifications_enabled as boolean,
    notifyOnComplete: body.notify_on_complete as boolean,
    notifyOnAttention: body.notify_on_attention as boolean,
  };
}

function parseDashboard(body: unknown): DashboardStats {
  if (!isRecord(body) || !Array.isArray(body.recent_events)) {
    malformed("dashboard");
  }
  return {
    queue: parseQueueInfo(body.queue),
    counts: parseQueueCounts(body.counts),
    total: readNumber(body.total, "total"),
    finished: readNumber(body.finished, "finished"),
    successful: readNumber(body.successful, "successful"),
    successRate: readNullableNumber(body.success_rate, "success_rate"),
    needsAttention: readNumber(body.needs_attention, "needs_attention"),
    pending: readNumber(body.pending, "pending"),
    processedLast7Days: readNumber(body.processed_last_7_days, "processed_last_7_days"),
    joinedLast7Days: readNumber(body.joined_last_7_days, "joined_last_7_days"),
    historyTotal: readNumber(body.history_total, "history_total"),
    eventsLast7Days: readNumber(body.events_last_7_days, "events_last_7_days"),
    lastActivityAt: readNullableString(body.last_activity_at, "last_activity_at"),
    recentEvents: body.recent_events.map(parseHistoryEvent),
  };
}

function parseTelegramCredentialsStatus(body: unknown): TelegramCredentialsStatus {
  if (!isRecord(body) || typeof body.configured !== "boolean") {
    throw new Error("The local service returned an unexpected credentials status.");
  }
  return { configured: body.configured };
}

function parseAccountRecord(value: unknown): TelegramAccountRecord {
  if (!isRecord(value)) {
    malformed("account");
  }
  const accountKind = asOneOf(value.account_kind, ACCOUNT_KINDS);
  if (accountKind === null) {
    malformed("account.account_kind");
  }
  const connectionStatus = asOneOf(value.connection_status, ACCOUNT_CONNECTION_STATUSES);
  if (connectionStatus === null) {
    malformed("account.connection_status");
  }
  return {
    id: readNumber(value.id, "account.id"),
    accountKind,
    connectionStatus,
    connected: readBoolean(value.connected, "account.connected"),
    readOnly: readBoolean(value.read_only, "account.read_only"),
    telegramUserId: readNullableNumber(value.telegram_user_id, "account.telegram_user_id"),
    username: readNullableString(value.username, "account.username"),
    displayName: readNullableString(value.display_name, "account.display_name"),
    phoneMasked: readNullableString(value.phone_masked, "account.phone_masked"),
    connectedAt: readNullableString(value.connected_at, "account.connected_at"),
    lastVerifiedAt: readNullableString(value.last_verified_at, "account.last_verified_at"),
    removedAt: readNullableString(value.removed_at, "account.removed_at"),
  };
}

function parseAccountsResponse(body: unknown): TelegramAccountsResponse {
  if (!isRecord(body) || !Array.isArray(body.accounts)) {
    malformed("accounts");
  }
  return { accounts: body.accounts.map(parseAccountRecord) };
}

function parseAccountEnvelope(body: unknown): TelegramAccountRecord {
  if (!isRecord(body) || !isRecord(body.account)) {
    malformed("account");
  }
  return parseAccountRecord(body.account);
}

function parseAccountAuthStart(body: unknown): AccountAuthStartResult {
  if (
    !isRecord(body) ||
    body.status !== "code_sent" ||
    typeof body.phone_masked !== "string"
  ) {
    throw new Error("The local service returned an unexpected Telegram response.");
  }
  return {
    status: "code_sent",
    phoneMasked: body.phone_masked,
    codeType: asString(body.code_type),
    timeoutSeconds: asNumber(body.timeout_seconds),
    nextCodeType: asString(body.next_code_type),
    targetAccountId: asNumber(body.target_account_id),
  };
}

function parseAccountAuthVerify(body: unknown): AccountAuthVerifyResult {
  if (
    !isRecord(body) ||
    (body.status !== "connected" && body.status !== "password_required")
  ) {
    throw new Error("The local service returned an unexpected Telegram response.");
  }
  let account: TelegramAccountRecord | null = null;
  if (body.account !== null && body.account !== undefined) {
    account = parseAccountRecord(body.account);
  }
  return { status: body.status, account };
}

function parseCollectedLinkReviewEntry(value: unknown): CollectedLinkReviewEntry {
  if (!isRecord(value)) {
    malformed("links.entries");
  }
  const status = asOneOf(value.status, COLLECTED_LINK_REVIEW_STATUSES);
  if (status === null) {
    malformed("links.entries.status");
  }
  let linkType: LinkType | null = null;
  if (value.link_type !== null && value.link_type !== undefined) {
    linkType = asOneOf(value.link_type, LINK_TYPES);
    if (linkType === null) {
      malformed("links.entries.link_type");
    }
  }
  return {
    index: readNumber(value.index, "links.entries.index"),
    status,
    linkId: readNullableNumber(value.link_id, "links.entries.link_id"),
    linkType,
    display: readString(value.display, "links.entries.display"),
    rawDisplay: readString(value.raw_display, "links.entries.raw_display"),
    publicUsername: readNullableString(value.public_username, "links.entries.public_username"),
    normalizedUrl: readNullableString(value.normalized_url, "links.entries.normalized_url"),
    errorCode: readNullableString(value.error_code, "links.entries.error_code"),
    errorMessage: readNullableString(value.error_message, "links.entries.error_message"),
  };
}

function parseCollectedLinkExtractSummary(value: unknown): CollectedLinkExtractSummary {
  if (!isRecord(value)) {
    malformed("links.summary");
  }
  return {
    total: readNumber(value.total, "links.summary.total"),
    ready: readNumber(value.ready, "links.summary.ready"),
    duplicateLibrary: readNumber(value.duplicate_library, "links.summary.duplicate_library"),
    duplicateBatch: readNumber(value.duplicate_batch, "links.summary.duplicate_batch"),
    invalid: readNumber(value.invalid, "links.summary.invalid"),
  };
}

function parseCollectedLinkAddSummary(value: unknown): CollectedLinkAddSummary {
  if (!isRecord(value)) {
    malformed("links.summary");
  }
  return {
    total: readNumber(value.total, "links.summary.total"),
    added: readNumber(value.added, "links.summary.added"),
    duplicateLibrary: readNumber(value.duplicate_library, "links.summary.duplicate_library"),
    duplicateBatch: readNumber(value.duplicate_batch, "links.summary.duplicate_batch"),
    invalid: readNumber(value.invalid, "links.summary.invalid"),
  };
}

function parseCollectedLinkExtractResult(body: unknown): CollectedLinkExtractResult {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("links.entries");
  }
  return {
    entries: body.entries.map(parseCollectedLinkReviewEntry),
    summary: parseCollectedLinkExtractSummary(body.summary),
  };
}

function parseCollectedLinkAddResult(body: unknown): CollectedLinkAddResult {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("links.entries");
  }
  return {
    entries: body.entries.map(parseCollectedLinkReviewEntry),
    summary: parseCollectedLinkAddSummary(body.summary),
  };
}

function parseCollectedLinkRecord(value: unknown): CollectedLinkRecord {
  if (!isRecord(value)) {
    malformed("links");
  }
  const linkType = asOneOf(value.link_type, LINK_TYPES);
  if (linkType === null) {
    malformed("links.link_type");
  }
  const accessRequirement = asOneOf(value.access_requirement, ACCESS_REQUIREMENTS);
  if (accessRequirement === null) {
    malformed("links.access_requirement");
  }
  return {
    id: readNumber(value.id, "links.id"),
    accountId: readNumber(value.account_id, "links.account_id"),
    linkType,
    display: readString(value.display, "links.display"),
    publicUsername: readNullableString(value.public_username, "links.public_username"),
    normalizedUrl: readNullableString(value.normalized_url, "links.normalized_url"),
    originalUrl: readNullableString(value.original_url, "links.original_url"),
    communityId: readNullableNumber(value.community_id, "links.community_id"),
    communityName: readNullableString(value.community_name, "links.community_name"),
    communityUsername: readNullableString(value.community_username, "links.community_username"),
    accessRequirement,
    status: readString(value.status, "links.status"),
    effectiveStatus: readString(value.effective_status, "links.effective_status"),
    manualOverrideStatus: readNullableString(
      value.manual_override_status,
      "links.manual_override_status"
    ),
    manualOverrideNote: readNullableString(value.manual_override_note, "links.manual_override_note"),
    manualOverrideAt: readNullableString(value.manual_override_at, "links.manual_override_at"),
    lastValidatedAt: readNullableString(value.last_validated_at, "links.last_validated_at"),
    validationEvidenceCode: readNullableString(
      value.validation_evidence_code,
      "links.validation_evidence_code"
    ),
    validationEvidenceMessage: readNullableString(
      value.validation_evidence_message,
      "links.validation_evidence_message"
    ),
    addedAt: readString(value.added_at, "links.added_at"),
    updatedAt: readString(value.updated_at, "links.updated_at"),
    removedAt: readNullableString(value.removed_at, "links.removed_at"),
  };
}

function parseCollectedLinkListPage(body: unknown): CollectedLinkListPage {
  if (!isRecord(body) || !Array.isArray(body.links) || !isRecord(body.counts)) {
    malformed("links");
  }
  const counts: Record<string, number> = {};
  for (const [key, value] of Object.entries(body.counts)) {
    counts[key] = readNumber(value, `links.counts.${key}`);
  }
  return {
    links: body.links.map(parseCollectedLinkRecord),
    total: readNumber(body.total, "links.total"),
    limit: readNumber(body.limit, "links.limit"),
    offset: readNumber(body.offset, "links.offset"),
    counts,
  };
}

function parseCollectedLinkEnvelope(body: unknown): CollectedLinkRecord {
  if (!isRecord(body) || !isRecord(body.link)) {
    malformed("links.link");
  }
  return parseCollectedLinkRecord(body.link);
}

function parseLinkCopyResolution(body: unknown): LinkCopyResolution {
  if (!isRecord(body)) {
    malformed("links.copy");
  }
  const linkType = asOneOf(body.link_type, LINK_TYPES);
  if (linkType === null) {
    malformed("links.copy.link_type");
  }
  return {
    linkId: readNumber(body.link_id, "links.copy.link_id"),
    linkType,
    url: readString(body.url, "links.copy.url"),
  };
}

function parseQueueBatchEntry(value: unknown): QueueBatchEntry {
  if (!isRecord(value)) {
    malformed("batch.entries");
  }
  const outcome = asOneOf(value.outcome, QUEUE_BATCH_OUTCOMES);
  if (outcome === null) {
    malformed("batch.entries.outcome");
  }
  let linkType: LinkType | null = null;
  if (value.link_type !== null && value.link_type !== undefined) {
    linkType = asOneOf(value.link_type, LINK_TYPES);
    if (linkType === null) {
      malformed("batch.entries.link_type");
    }
  }
  let accessRequirement: LinkAccessRequirement | null = null;
  if (value.access_requirement !== null && value.access_requirement !== undefined) {
    accessRequirement = asOneOf(value.access_requirement, ACCESS_REQUIREMENTS);
    if (accessRequirement === null) {
      malformed("batch.entries.access_requirement");
    }
  }
  return {
    linkId: readNumber(value.link_id, "batch.entries.link_id"),
    display: readNullableString(value.display, "batch.entries.display"),
    linkType,
    status: readNullableString(value.status, "batch.entries.status"),
    effectiveStatus: readNullableString(value.effective_status, "batch.entries.effective_status"),
    accessRequirement,
    outcome,
    eligible: readBoolean(value.eligible, "batch.entries.eligible"),
    requiresApproval: readBoolean(value.requires_approval, "batch.entries.requires_approval"),
    needsValidation: readBoolean(value.needs_validation, "batch.entries.needs_validation"),
    added: readBoolean(value.added, "batch.entries.added"),
  };
}

function parseQueueBatchSummary(value: unknown): QueueBatchSummary {
  if (!isRecord(value)) {
    malformed("batch.summary");
  }
  return {
    total: readNumber(value.total, "batch.summary.total"),
    eligible: readNumber(value.eligible, "batch.summary.eligible"),
    added: readNumber(value.added, "batch.summary.added"),
    approvalRequired: readNumber(value.approval_required, "batch.summary.approval_required"),
    alreadyMember: readNumber(value.already_member, "batch.summary.already_member"),
    invalid: readNumber(value.invalid, "batch.summary.invalid"),
    expired: readNumber(value.expired, "batch.summary.expired"),
    unavailable: readNumber(value.unavailable, "batch.summary.unavailable"),
    needsValidation: readNumber(value.needs_validation, "batch.summary.needs_validation"),
    duplicateBatch: readNumber(value.duplicate_batch, "batch.summary.duplicate_batch"),
    duplicateQueue: readNumber(value.duplicate_queue, "batch.summary.duplicate_queue"),
    missing: readNumber(value.missing, "batch.summary.missing"),
    alreadyQueued: readNumber(value.already_queued, "batch.summary.already_queued"),
  };
}

function parseQueueBatchPreview(body: unknown): QueueBatchPreview {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("batch.entries");
  }
  return {
    entries: body.entries.map(parseQueueBatchEntry),
    summary: parseQueueBatchSummary(body.summary),
  };
}

function parseQueueBatchAddResult(body: unknown): QueueBatchAddResult {
  if (!isRecord(body) || !Array.isArray(body.entries)) {
    malformed("batch.entries");
  }
  return {
    entries: body.entries.map(parseQueueBatchEntry),
    summary: parseQueueBatchSummary(body.summary),
    queue: parseQueueState(body.queue),
  };
}

function parseExportFile(body: unknown): ExportFile {
  if (
    !isRecord(body) ||
    typeof body.filename !== "string" ||
    typeof body.content !== "string" ||
    typeof body.truncated !== "boolean" ||
    typeof body.includes_plaintext_invites !== "boolean"
  ) {
    malformed("export");
  }
  return {
    filename: body.filename,
    content: body.content,
    rowCount: readNumber(body.row_count, "row_count"),
    truncated: body.truncated,
    includesPlaintextInvites: body.includes_plaintext_invites,
  };
}

function validateExportFilename(filename: string): string {
  const base = filename.trim();
  if (
    !base ||
    base !== filename ||
    base.includes("/") ||
    base.includes("\\") ||
    base === "." ||
    base === ".." ||
    !/^[A-Za-z0-9._-]+$/.test(base) ||
    !base.toLowerCase().endsWith(".csv")
  ) {
    throw new Error("The local service returned an invalid export filename.");
  }
  return base;
}

async function parseBackendError(response: Response): Promise<TelegramActionError> {
  let detail: unknown = null;
  try {
    const body: unknown = await response.json();
    if (isRecord(body)) {
      detail = body.detail;
    }
  } catch {
    // Non-JSON error body; fall through to the generic message.
  }
  if (
    isRecord(detail) &&
    typeof detail.code === "string" &&
    typeof detail.message === "string"
  ) {
    return {
      code: detail.code,
      message: detail.message,
      hint:
        typeof detail.hint === "string" && detail.hint
          ? detail.hint
          : "Open the logs folder for details.",
      retryAfter: asNumber(detail.retry_after),
      status: response.status,
    };
  }
  return {
    code: "backend_error",
    message: `The local service returned HTTP ${response.status}.`,
    hint: "Open the logs folder for details.",
    retryAfter: null,
    status: response.status,
  };
}

class BackendRequestError extends Error {
  constructor(readonly detail: TelegramActionError) {
    super(detail.message);
    this.name = "BackendRequestError";
  }
}

export class BackendClient {
  private readonly baseUrl: string;
  private readonly token: string;
  private readonly requestTimeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(options: BackendClientOptions) {
    this.baseUrl = `http://127.0.0.1:${options.port}`;
    this.token = options.token;
    this.requestTimeoutMs = options.requestTimeoutMs ?? 3000;
    this.fetchImpl = options.fetchImpl ?? globalThis.fetch;
  }

  async health(): Promise<BackendHealth> {
    const response = await this.request("/api/v1/health", { method: "GET" });
    if (!response.ok) {
      throw new Error(`Health check returned HTTP ${response.status}`);
    }
    const body: unknown = await response.json();
    if (
      !isRecord(body) ||
      (body.status !== "ok" && body.status !== "degraded") ||
      typeof body.version !== "string" ||
      !isRecord(body.database)
    ) {
      throw new Error("Health check returned an unexpected response");
    }
    const database = body.database;
    if (database.status !== "ok" && database.status !== "unavailable") {
      throw new Error("Health check returned an unexpected database status");
    }
    return {
      status: body.status,
      service: typeof body.service === "string" ? body.service : "telejoin-backend",
      version: body.version,
      uptime_seconds: typeof body.uptime_seconds === "number" ? body.uptime_seconds : 0,
      database: {
        status: database.status,
        schema_revision:
          typeof database.schema_revision === "string" ? database.schema_revision : null,
      },
    };
  }

  async requestShutdown(): Promise<void> {
    const response = await this.request("/api/v1/system/shutdown", { method: "POST" });
    if (response.status !== 202 && !response.ok) {
      throw new Error(`Shutdown request returned HTTP ${response.status}`);
    }
  }

  async getTelegramStatus(): Promise<TelegramResult<TelegramAccountStatus>> {
    return this.guard(async () =>
      parseTelegramStatus(
        await this.requestJson("/api/v1/telegram/account", { method: "GET" }, STATUS_TIMEOUT_MS)
      )
    );
  }

  async verifyTelegramAccount(): Promise<TelegramResult<TelegramAccountStatus>> {
    return this.guard(async () =>
      parseTelegramStatus(
        await this.requestJson(
          "/api/v1/telegram/account/verify",
          { method: "POST" },
          VERIFY_TIMEOUT_MS
        )
      )
    );
  }

  async startTelegramAuth(
    input: TelegramAuthStartInput
  ): Promise<TelegramResult<TelegramAuthStartResult>> {
    return this.guard(async () =>
      parseTelegramStart(
        await this.requestJson(
          "/api/v1/telegram/auth/start",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              api_id: input.apiId,
              api_hash: input.apiHash,
              phone: input.phone,
            }),
          },
          DEFAULT_AUTH_TIMEOUT_MS
        )
      )
    );
  }

  async submitTelegramCode(code: string): Promise<TelegramResult<TelegramAuthVerifyResult>> {
    return this.guard(async () =>
      parseTelegramVerify(
        await this.requestJson(
          "/api/v1/telegram/auth/verify-code",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code }),
          },
          VERIFY_TIMEOUT_MS
        )
      )
    );
  }

  async submitTelegramPassword(
    password: string
  ): Promise<TelegramResult<TelegramAuthVerifyResult>> {
    return this.guard(async () =>
      parseTelegramVerify(
        await this.requestJson(
          "/api/v1/telegram/auth/verify-password",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ password }),
          },
          VERIFY_TIMEOUT_MS
        )
      )
    );
  }

  async cancelTelegramAuth(): Promise<TelegramResult<TelegramActionResponse>> {
    return this.guard(async () =>
      parseTelegramAction(
        await this.requestJson(
          "/api/v1/telegram/auth/cancel",
          { method: "POST" },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  async logoutTelegram(): Promise<TelegramResult<TelegramActionResponse>> {
    return this.guard(async () =>
      parseTelegramAction(
        await this.requestJson("/api/v1/telegram/logout", { method: "POST" }, LOGOUT_TIMEOUT_MS)
      )
    );
  }

  async getQueue(): Promise<BackendResult<QueueState>> {
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson("/api/v1/queue", { method: "GET" }, QUEUE_READ_TIMEOUT_MS)
      )
    );
  }

  async previewLinks(text: string): Promise<BackendResult<LinkPreview>> {
    return this.guard(async () =>
      parseLinkPreview(
        await this.requestJson(
          "/api/v1/queue/links/preview",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ text }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async addLinks(text: string): Promise<BackendResult<LinkAddResult>> {
    return this.guard(async () =>
      parseLinkAddResult(
        await this.requestJson(
          "/api/v1/queue/links",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ text }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async startQueue(confirmed: boolean): Promise<BackendResult<QueueState>> {
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(
          "/api/v1/queue/start",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ confirmed: confirmed === true }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async pauseQueue(): Promise<BackendResult<QueueState>> {
    return this.queueAction("/api/v1/queue/pause");
  }

  async resumeQueue(): Promise<BackendResult<QueueState>> {
    return this.queueAction("/api/v1/queue/resume");
  }

  async stopQueue(): Promise<BackendResult<QueueState>> {
    return this.queueAction("/api/v1/queue/stop");
  }

  async retryQueueItem(itemId: number): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = this.itemPath(itemId, "retry");
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "POST" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  async removeQueueItem(itemId: number): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = this.itemPath(itemId);
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "DELETE" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  async clearCompleted(): Promise<BackendResult<ClearCompletedResult>> {
    return this.guard(async () =>
      parseClearCompletedResult(
        await this.requestJson(
          "/api/v1/queue/clear-completed",
          { method: "POST" },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async listHistory(query: HistoryQuery = {}): Promise<BackendResult<HistoryPage>> {
    const limit = query.limit ?? 50;
    const offset = query.offset ?? 0;
    const search = query.query ?? "";
    const eventType = query.eventType ?? "";
    if (
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > 200 ||
      !Number.isInteger(offset) ||
      offset < 0 ||
      typeof search !== "string" ||
      search.length > 120 ||
      typeof eventType !== "string" ||
      eventType.length > 64
    ) {
      return this.failed(new Error("Invalid history query."));
    }
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    if (search.length > 0) {
      params.set("query", search);
    }
    if (eventType.length > 0) {
      params.set("event_type", eventType);
    }
    return this.guard(async () =>
      parseHistoryPage(
        await this.requestJson(
          `/api/v1/history?${params.toString()}`,
          { method: "GET" },
          HISTORY_TIMEOUT_MS
        )
      )
    );
  }

  async getSettings(): Promise<BackendResult<AppSettings>> {
    return this.guard(async () =>
      parseAppSettings(
        await this.requestJson("/api/v1/settings", { method: "GET" }, STATUS_TIMEOUT_MS)
      )
    );
  }

  async updateSettings(settings: AppSettings): Promise<BackendResult<AppSettings>> {
    const normalized: AppSettings = {
      theme: settings.theme,
      notificationsEnabled: settings.notificationsEnabled === true,
      notifyOnComplete: settings.notifyOnComplete === true,
      notifyOnAttention: settings.notifyOnAttention === true,
    };
    if (
      !THEMES.includes(normalized.theme) ||
      typeof settings.notificationsEnabled !== "boolean" ||
      typeof settings.notifyOnComplete !== "boolean" ||
      typeof settings.notifyOnAttention !== "boolean"
    ) {
      return this.failed(new Error("Invalid settings payload."));
    }
    return this.guard(async () =>
      parseAppSettings(
        await this.requestJson(
          "/api/v1/settings",
          {
            method: "PUT",
            headers: JSON_HEADERS,
            body: JSON.stringify({
              theme: normalized.theme,
              notifications_enabled: normalized.notificationsEnabled,
              notify_on_complete: normalized.notifyOnComplete,
              notify_on_attention: normalized.notifyOnAttention,
            }),
          },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  async getDashboard(): Promise<BackendResult<DashboardStats>> {
    return this.guard(async () =>
      parseDashboard(
        await this.requestJson(
          "/api/v1/dashboard",
          { method: "GET" },
          DASHBOARD_TIMEOUT_MS
        )
      )
    );
  }

  async exportHistory(input: HistoryExportInput = {}): Promise<BackendResult<ExportFile>> {
    const query = input.query ?? null;
    const eventType = input.eventType ?? null;
    if (
      (query !== null && (typeof query !== "string" || query.length > 120)) ||
      (eventType !== null && (typeof eventType !== "string" || eventType.length > 64))
    ) {
      return this.failed(new Error("Invalid history export filters."));
    }
    return this.guard(async () => {
      const parsed = parseExportFile(
        await this.requestJson(
          "/api/v1/history/export",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({
              confirmed: true,
              query,
              event_type: eventType,
            }),
          },
          EXPORT_TIMEOUT_MS
        )
      );
      parsed.filename = validateExportFilename(parsed.filename);
      return parsed;
    });
  }

  async exportQueue(confirmed: boolean): Promise<BackendResult<ExportFile>> {
    return this.guard(async () => {
      const parsed = parseExportFile(
        await this.requestJson(
          "/api/v1/queue/export",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ confirmed: confirmed === true }),
          },
          EXPORT_TIMEOUT_MS
        )
      );
      parsed.filename = validateExportFilename(parsed.filename);
      return parsed;
    });
  }

  // ------------------------------------------------------------ V2 credentials

  async getTelegramCredentials(): Promise<BackendResult<TelegramCredentialsStatus>> {
    return this.guard(async () =>
      parseTelegramCredentialsStatus(
        await this.requestJson(
          "/api/v1/telegram/credentials",
          { method: "GET" },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  async saveTelegramCredentials(
    input: TelegramCredentialsInput
  ): Promise<BackendResult<TelegramCredentialsStatus>> {
    if (
      !Number.isInteger(input.apiId) ||
      input.apiId < 1 ||
      input.apiId > 2_147_483_647 ||
      typeof input.apiHash !== "string" ||
      input.apiHash.length < 1 ||
      input.apiHash.length > 256
    ) {
      return this.failed(new Error("Invalid Telegram API credentials."));
    }
    return this.guard(async () =>
      parseTelegramCredentialsStatus(
        await this.requestJson(
          "/api/v1/telegram/credentials",
          {
            method: "PUT",
            headers: JSON_HEADERS,
            body: JSON.stringify({ api_id: input.apiId, api_hash: input.apiHash }),
          },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  async deleteTelegramCredentials(): Promise<BackendResult<TelegramCredentialsStatus>> {
    return this.guard(async () =>
      parseTelegramCredentialsStatus(
        await this.requestJson(
          "/api/v1/telegram/credentials",
          { method: "DELETE" },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  // ------------------------------------------------------------ V2 accounts

  async listAccounts(): Promise<BackendResult<TelegramAccountsResponse>> {
    return this.guard(async () =>
      parseAccountsResponse(
        await this.requestJson("/api/v1/accounts", { method: "GET" }, STATUS_TIMEOUT_MS)
      )
    );
  }

  async startAccountAuth(
    input: AccountAuthStartInput
  ): Promise<BackendResult<AccountAuthStartResult>> {
    if (typeof input.phone !== "string" || input.phone.length < 1 || input.phone.length > 64) {
      return this.failed(new Error("Invalid phone number."));
    }
    const targetId = input.accountId ?? null;
    if (
      targetId !== null &&
      (!Number.isInteger(targetId) || targetId < 1 || targetId > 2_147_483_647)
    ) {
      return this.failed(new Error("Invalid account id."));
    }
    return this.guard(async () =>
      parseAccountAuthStart(
        await this.requestJson(
          "/api/v1/accounts/auth/start",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ phone: input.phone, account_id: targetId }),
          },
          DEFAULT_AUTH_TIMEOUT_MS
        )
      )
    );
  }

  async submitAccountCode(code: string): Promise<BackendResult<AccountAuthVerifyResult>> {
    if (typeof code !== "string" || code.length < 1 || code.length > 16) {
      return this.failed(new Error("Invalid login code."));
    }
    return this.guard(async () =>
      parseAccountAuthVerify(
        await this.requestJson(
          "/api/v1/accounts/auth/verify-code",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ code }),
          },
          VERIFY_TIMEOUT_MS
        )
      )
    );
  }

  async submitAccountPassword(password: string): Promise<BackendResult<AccountAuthVerifyResult>> {
    if (typeof password !== "string" || password.length < 1 || password.length > 256) {
      return this.failed(new Error("Invalid password."));
    }
    return this.guard(async () =>
      parseAccountAuthVerify(
        await this.requestJson(
          "/api/v1/accounts/auth/verify-password",
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ password }),
          },
          VERIFY_TIMEOUT_MS
        )
      )
    );
  }

  async cancelAccountAuth(): Promise<BackendResult<TelegramActionResponse>> {
    return this.guard(async () =>
      parseTelegramAction(
        await this.requestJson(
          "/api/v1/accounts/auth/cancel",
          { method: "POST" },
          STATUS_TIMEOUT_MS
        )
      )
    );
  }

  async verifyAccount(accountId: number): Promise<BackendResult<TelegramAccountRecord>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/verify`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseAccountEnvelope(
        await this.requestJson(pathname, { method: "POST" }, VERIFY_TIMEOUT_MS)
      )
    );
  }

  async disconnectAccount(accountId: number): Promise<BackendResult<TelegramAccountRecord>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/disconnect`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseAccountEnvelope(
        await this.requestJson(pathname, { method: "POST" }, LOGOUT_TIMEOUT_MS)
      )
    );
  }

  async removeAccount(accountId: number): Promise<BackendResult<TelegramAccountRecord>> {
    let pathname: string;
    try {
      pathname = this.accountPath(accountId);
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseAccountEnvelope(
        await this.requestJson(pathname, { method: "DELETE" }, LOGOUT_TIMEOUT_MS)
      )
    );
  }

  // ------------------------------------------------------------ V2 collected links

  async listAccountLinks(
    accountId: number,
    query: CollectedLinkListQuery = {}
  ): Promise<BackendResult<CollectedLinkListPage>> {
    let base: string;
    try {
      base = `${this.accountPath(accountId)}/links`;
    } catch (error) {
      return this.failed(error);
    }
    const status = query.status ?? "";
    const accessRequirement = query.accessRequirement ?? "";
    const search = query.search ?? "";
    const includeRemoved = query.includeRemoved === true;
    const limit = query.limit ?? 100;
    const offset = query.offset ?? 0;
    if (
      typeof status !== "string" ||
      status.length > 32 ||
      (accessRequirement !== "" &&
        !(ACCESS_REQUIREMENTS as readonly string[]).includes(accessRequirement)) ||
      typeof search !== "string" ||
      search.length > 120 ||
      typeof includeRemoved !== "boolean" ||
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > 500 ||
      !Number.isInteger(offset) ||
      offset < 0
    ) {
      return this.failed(new Error("Invalid link query."));
    }
    const params = new URLSearchParams({
      include_removed: String(includeRemoved),
      limit: String(limit),
      offset: String(offset),
    });
    if (status.length > 0) {
      params.set("status", status);
    }
    if (accessRequirement.length > 0) {
      params.set("access_requirement", accessRequirement);
    }
    if (search.length > 0) {
      params.set("search", search);
    }
    return this.guard(async () =>
      parseCollectedLinkListPage(
        await this.requestJson(
          `${base}?${params.toString()}`,
          { method: "GET" },
          HISTORY_TIMEOUT_MS
        )
      )
    );
  }

  async extractAccountLinks(
    accountId: number,
    text: string
  ): Promise<BackendResult<CollectedLinkExtractResult>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/links/extract`;
    } catch (error) {
      return this.failed(error);
    }
    if (typeof text !== "string" || text.length < 1 || text.length > 120_000) {
      return this.failed(new Error("Invalid link text."));
    }
    return this.guard(async () =>
      parseCollectedLinkExtractResult(
        await this.requestJson(
          pathname,
          { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ text }) },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async addAccountLinks(
    accountId: number,
    text: string
  ): Promise<BackendResult<CollectedLinkAddResult>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/links`;
    } catch (error) {
      return this.failed(error);
    }
    if (typeof text !== "string" || text.length < 1 || text.length > 120_000) {
      return this.failed(new Error("Invalid link text."));
    }
    return this.guard(async () =>
      parseCollectedLinkAddResult(
        await this.requestJson(
          pathname,
          { method: "POST", headers: JSON_HEADERS, body: JSON.stringify({ text }) },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async getAccountLink(
    accountId: number,
    linkId: number
  ): Promise<BackendResult<CollectedLinkRecord>> {
    let pathname: string;
    try {
      pathname = this.accountLinkPath(accountId, linkId);
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseCollectedLinkEnvelope(
        await this.requestJson(pathname, { method: "GET" }, HISTORY_TIMEOUT_MS)
      )
    );
  }

  async validateAccountLink(
    accountId: number,
    linkId: number
  ): Promise<BackendResult<CollectedLinkRecord>> {
    let pathname: string;
    try {
      pathname = this.accountLinkPath(accountId, linkId, "/validate");
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseCollectedLinkEnvelope(
        await this.requestJson(pathname, { method: "POST" }, VERIFY_TIMEOUT_MS)
      )
    );
  }

  async overrideAccountLink(
    accountId: number,
    linkId: number,
    input: CollectedLinkOverrideInput
  ): Promise<BackendResult<CollectedLinkRecord>> {
    let pathname: string;
    try {
      pathname = this.accountLinkPath(accountId, linkId, "/override");
    } catch (error) {
      return this.failed(error);
    }
    const status = input.status ?? null;
    const note = input.note ?? null;
    if (
      (status !== null && !(COLLECTED_LINK_STATUSES as readonly string[]).includes(status)) ||
      (note !== null && (typeof note !== "string" || note.length > 500))
    ) {
      return this.failed(new Error("Invalid link override."));
    }
    return this.guard(async () =>
      parseCollectedLinkEnvelope(
        await this.requestJson(
          pathname,
          {
            method: "PUT",
            headers: JSON_HEADERS,
            body: JSON.stringify({ status, note }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async removeAccountLink(
    accountId: number,
    linkId: number
  ): Promise<BackendResult<CollectedLinkRecord>> {
    let pathname: string;
    try {
      pathname = this.accountLinkPath(accountId, linkId);
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseCollectedLinkEnvelope(
        await this.requestJson(pathname, { method: "DELETE" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  /**
   * Resolve a link's plaintext URL. Only Electron main may call this, and it
   * must write the URL straight to the clipboard without returning or logging it.
   */
  async resolveAccountLinkCopy(
    accountId: number,
    linkId: number
  ): Promise<BackendResult<LinkCopyResolution>> {
    let pathname: string;
    try {
      pathname = this.accountLinkPath(accountId, linkId, "/copy");
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseLinkCopyResolution(
        await this.requestJson(pathname, { method: "POST" }, STATUS_TIMEOUT_MS)
      )
    );
  }

  // ------------------------------------------------------------ V2 account queue

  async getAccountQueue(accountId: number): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId);
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "GET" }, QUEUE_READ_TIMEOUT_MS)
      )
    );
  }

  async previewAccountQueueBatch(
    accountId: number,
    linkIds: number[]
  ): Promise<BackendResult<QueueBatchPreview>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId, "/batch/preview");
    } catch (error) {
      return this.failed(error);
    }
    if (!this.validBatchIds(linkIds)) {
      return this.failed(new Error("Invalid batch selection."));
    }
    return this.guard(async () =>
      parseQueueBatchPreview(
        await this.requestJson(
          pathname,
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ link_ids: linkIds }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async addAccountQueueBatch(
    accountId: number,
    linkIds: number[]
  ): Promise<BackendResult<QueueBatchAddResult>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId, "/batch");
    } catch (error) {
      return this.failed(error);
    }
    if (!this.validBatchIds(linkIds)) {
      return this.failed(new Error("Invalid batch selection."));
    }
    return this.guard(async () =>
      parseQueueBatchAddResult(
        await this.requestJson(
          pathname,
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ link_ids: linkIds }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async startAccountQueue(
    accountId: number,
    confirmed: boolean
  ): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId, "/start");
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(
          pathname,
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ confirmed: confirmed === true }),
          },
          QUEUE_WRITE_TIMEOUT_MS
        )
      )
    );
  }

  async pauseAccountQueue(accountId: number): Promise<BackendResult<QueueState>> {
    return this.accountQueueAction(accountId, "/pause");
  }

  async resumeAccountQueue(accountId: number): Promise<BackendResult<QueueState>> {
    return this.accountQueueAction(accountId, "/resume");
  }

  async stopAccountQueue(accountId: number): Promise<BackendResult<QueueState>> {
    return this.accountQueueAction(accountId, "/stop");
  }

  async retryAccountQueueItem(
    accountId: number,
    itemId: number
  ): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = `${this.accountQueuePath(accountId)}/items/${this.validItemId(itemId)}/retry`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "POST" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  async removeAccountQueueItem(
    accountId: number,
    itemId: number
  ): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = `${this.accountQueuePath(accountId)}/items/${this.validItemId(itemId)}`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "DELETE" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  async clearAccountCompleted(accountId: number): Promise<BackendResult<ClearCompletedResult>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId, "/clear-completed");
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseClearCompletedResult(
        await this.requestJson(pathname, { method: "POST" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  // ------------------------------------------------------------ V2 account history / dashboard / exports

  async listAccountHistory(
    accountId: number,
    query: HistoryQuery = {}
  ): Promise<BackendResult<HistoryPage>> {
    let base: string;
    try {
      base = `${this.accountPath(accountId)}/history`;
    } catch (error) {
      return this.failed(error);
    }
    const limit = query.limit ?? 50;
    const offset = query.offset ?? 0;
    const search = query.query ?? "";
    const eventType = query.eventType ?? "";
    if (
      !Number.isInteger(limit) ||
      limit < 1 ||
      limit > 200 ||
      !Number.isInteger(offset) ||
      offset < 0 ||
      typeof search !== "string" ||
      search.length > 120 ||
      typeof eventType !== "string" ||
      eventType.length > 64
    ) {
      return this.failed(new Error("Invalid history query."));
    }
    const params = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    });
    if (search.length > 0) {
      params.set("query", search);
    }
    if (eventType.length > 0) {
      params.set("event_type", eventType);
    }
    return this.guard(async () =>
      parseHistoryPage(
        await this.requestJson(
          `${base}?${params.toString()}`,
          { method: "GET" },
          HISTORY_TIMEOUT_MS
        )
      )
    );
  }

  async getAccountDashboard(accountId: number): Promise<BackendResult<DashboardStats>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/dashboard`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () =>
      parseDashboard(
        await this.requestJson(pathname, { method: "GET" }, DASHBOARD_TIMEOUT_MS)
      )
    );
  }

  async exportAccountHistory(
    accountId: number,
    input: HistoryExportInput = {}
  ): Promise<BackendResult<ExportFile>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/history/export`;
    } catch (error) {
      return this.failed(error);
    }
    const query = input.query ?? null;
    const eventType = input.eventType ?? null;
    if (
      (query !== null && (typeof query !== "string" || query.length > 120)) ||
      (eventType !== null && (typeof eventType !== "string" || eventType.length > 64))
    ) {
      return this.failed(new Error("Invalid history export filters."));
    }
    return this.guard(async () => {
      const parsed = parseExportFile(
        await this.requestJson(
          pathname,
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({
              confirmed: true,
              query,
              event_type: eventType,
            }),
          },
          EXPORT_TIMEOUT_MS
        )
      );
      parsed.filename = validateExportFilename(parsed.filename);
      return parsed;
    });
  }

  async exportAccountQueue(
    accountId: number,
    confirmed: boolean
  ): Promise<BackendResult<ExportFile>> {
    let pathname: string;
    try {
      pathname = `${this.accountPath(accountId)}/queue/export`;
    } catch (error) {
      return this.failed(error);
    }
    return this.guard(async () => {
      const parsed = parseExportFile(
        await this.requestJson(
          pathname,
          {
            method: "POST",
            headers: JSON_HEADERS,
            body: JSON.stringify({ confirmed: confirmed === true }),
          },
          EXPORT_TIMEOUT_MS
        )
      );
      parsed.filename = validateExportFilename(parsed.filename);
      return parsed;
    });
  }

  private accountQueueAction(
    accountId: number,
    suffix: string
  ): Promise<BackendResult<QueueState>> {
    let pathname: string;
    try {
      pathname = this.accountQueuePath(accountId, suffix);
    } catch (error) {
      return Promise.resolve(this.failed(error));
    }
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "POST" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  private accountPath(accountId: number): string {
    if (!Number.isInteger(accountId) || accountId < 1 || accountId > 2_147_483_647) {
      throw new Error("Invalid account id.");
    }
    return `/api/v1/accounts/${accountId}`;
  }

  private accountQueuePath(accountId: number, suffix = ""): string {
    return `${this.accountPath(accountId)}/queue${suffix}`;
  }

  private accountLinkPath(accountId: number, linkId: number, suffix = ""): string {
    if (!Number.isInteger(linkId) || linkId < 1 || linkId > 2_147_483_647) {
      throw new Error("Invalid link id.");
    }
    return `${this.accountPath(accountId)}/links/${linkId}${suffix}`;
  }

  private validItemId(itemId: number): number {
    if (!Number.isInteger(itemId) || itemId < 1 || itemId > 2_147_483_647) {
      throw new Error("Invalid queue item id.");
    }
    return itemId;
  }

  private validBatchIds(linkIds: number[]): boolean {
    if (!Array.isArray(linkIds) || linkIds.length < 1 || linkIds.length > 5000) {
      return false;
    }
    return linkIds.every(
      (id) => Number.isInteger(id) && id >= 1 && id <= 2_147_483_647
    );
  }

  private queueAction(pathname: string): Promise<BackendResult<QueueState>> {
    return this.guard(async () =>
      parseQueueState(
        await this.requestJson(pathname, { method: "POST" }, QUEUE_WRITE_TIMEOUT_MS)
      )
    );
  }

  private itemPath(itemId: number, action?: "retry"): string {
    if (!Number.isInteger(itemId) || itemId < 1 || itemId > 2_147_483_647) {
      throw new Error("Invalid queue item id.");
    }
    const base = `/api/v1/queue/items/${itemId}`;
    return action ? `${base}/${action}` : base;
  }

  private failed<T>(error: unknown): BackendResult<T> {
    return {
      ok: false,
      error: {
        code: "network_error",
        message: error instanceof Error ? error.message : String(error),
        hint: "Check that the local service is running, then retry.",
        retryAfter: null,
        status: 0,
      },
    };
  }

  private async guard<T>(operation: () => Promise<T>): Promise<TelegramResult<T>> {
    try {
      return { ok: true, data: await operation() };
    } catch (error) {
      if (error instanceof BackendRequestError) {
        return { ok: false, error: error.detail };
      }
      return {
        ok: false,
        error: {
          code: "network_error",
          message: error instanceof Error ? error.message : String(error),
          hint: "Check that the local service is running, then retry.",
          retryAfter: null,
          status: 0,
        },
      };
    }
  }

  private async requestJson(
    pathname: string,
    init: RequestInit,
    timeoutMs: number = this.requestTimeoutMs
  ): Promise<unknown> {
    const response = await this.request(pathname, init, timeoutMs);
    if (!response.ok) {
      throw new BackendRequestError(await parseBackendError(response));
    }
    if (response.status === 204) {
      return null;
    }
    try {
      return (await response.json()) as unknown;
    } catch {
      throw new Error("The local service returned an invalid response.");
    }
  }

  private async request(
    pathname: string,
    init: RequestInit,
    timeoutMs: number = this.requestTimeoutMs
  ): Promise<Response> {
    const headers: Record<string, string> = {
      ...((init.headers as Record<string, string> | undefined) ?? {}),
      "X-TeleJoin-Token": this.token,
      Accept: "application/json",
    };
    return this.fetchImpl(`${this.baseUrl}${pathname}`, {
      ...init,
      headers,
      signal: AbortSignal.timeout(timeoutMs),
    });
  }
}
