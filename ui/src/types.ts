export interface UsageInfo {
  balance: number;
  rate_hourly: number;
  assignments_count: number;
  estimated_hours_remaining: number | null;
}

export interface ExpiringBatch {
  granted_at: string;
  expires_at: string;
  days_until_expiry: number;
  remaining_units: number;
  source: string;
}

export interface NextExpiringInfo {
  units: number;
  granted_at: string;
  expires_at: string;
  days_until_expiry: number;
  expiry_window_days: number;
  source: "recorded" | "estimated";
  batches?: ExpiringBatch[];
}

export interface RenewalInfo {
  billing_day: number | null;
  billing_day_source: "auto" | "manual" | null;
  monthly_grant_units: number;
  next_renewal_date: string | null;
  days_until_renewal: number | null;
  last_grant_detected_at: string | null;
  last_grant_delta: number | null;
  next_expiring?: NextExpiringInfo | null;
}

export interface HardwareSpecRef {
  category?: "cpu" | "gpu" | "tpu";
  vram: string;
  ram_standard: string;
  ram_high_mem: string | null;
  supports_high_mem: boolean;
  rate_standard?: number | null;
  rate_high_mem?: number | null;
  rate_standard_source?: "live" | "remote" | "bundled" | "unknown";
  rate_high_mem_source?: "live" | "remote" | "bundled" | "unknown";
  rate_observed_at?: string | null;
  eligible?: boolean;
  note: string;
}

export interface PricingMeta {
  source: "remote" | "bundled";
  catalog_updated_at?: string | null;
  last_synced_at?: string | null;
  models_synced_at?: string | null;
  auto_refresh_hours?: number;
  usd_per_cu_approx?: number;
  observed_count?: number;
  sync_error?: string | null;
}

export interface RuntimeSpecs {
  hostname?: string | null;
  cwd?: string | null;
  python_version?: string | null;
  cpu_count?: number | null;
  ram_used_gb?: number | null;
  ram_total_gb?: number | null;
  disk_used_gb?: number | null;
  disk_total_gb?: number | null;
  gpu_name?: string | null;
  gpu_vram_used_gb?: number | null;
  gpu_vram_total_gb?: number | null;
  gpu_util_pct?: number | null;
  gpu_temp_c?: number | null;
  cuda_version?: string | null;
  torch_version?: string | null;
  probed_at?: string | null;
}

export interface DriveMountJobInfo {
  job_id: string;
  endpoint: string;
  session: string;
  account_id: string;
  account_email: string;
  mount_path: string;
  status: "starting" | "awaiting_auth" | "mounting" | "mounted" | "error" | "cancelled";
  auth_url: string | null;
  message: string;
  error: string | null;
  finished: boolean;
}

export interface AssignmentItem {
  endpoint: string;
  name: string | null;
  hardware: string;
  variant: string;
  shape: string;
  proxy_url: string;
  web_url?: string;
  token_expires_in_seconds: number;
  kernel_id?: string | null;
  kernel_status?: "busy" | "idle" | "ready";
  running_task?: string | null;
  last_execution?: string | null;
  specs?: RuntimeSpecs | null;
  estimated_specs?: HardwareSpecRef | null;
  rate_hourly?: number | null;
  rate_source?: "live" | "remote" | "bundled" | "unknown";
  idle_minutes?: number | null;
  is_idle_alert?: boolean;
  drive_mounted?: string | null;
  drive_mount_job?: DriveMountJobInfo | null;
}

export interface PreferencesInfo {
  poll_interval_seconds: number;
  default_accelerator: string;
  auto_check_updates: boolean;
  pricing_url: string;
  idle_alert_minutes: number;
  low_balance_threshold: number;
  console_history_limit: number;
}

export interface IdleAlertItem {
  endpoint: string;
  name: string | null;
  hardware: string;
  idle_minutes: number;
  rate_hourly?: number | null;
}

export interface AlertsInfo {
  low_balance: {
    active: boolean;
    balance: number | null;
    threshold: number;
  };
  idle_runtimes: IdleAlertItem[];
  idle_threshold_minutes: number;
}

export interface ConsoleHistoryEntry {
  id: string;
  timestamp: string;
  code: string;
  session: string;
  hardware: string;
  ok: boolean;
  elapsed_seconds?: number | null;
  output_preview?: string;
}

export interface RemoteFileEntry {
  name: string;
  path?: string;
  type: "file" | "directory" | string;
  size?: number | null;
  last_modified?: string | null;
}

export interface UpdateInfo {
  current_version: string;
  running_version?: string;
  disk_version?: string;
  needs_restart?: boolean;
  latest_version: string | null;
  has_update: boolean;
  dismissed: boolean;
  release_url: string;
  release_title?: string | null;
  checked_at?: string | null;
  source?: string;
  repo_url?: string;
  error?: string | null;
}

export interface AccountSummaryItem {
  id: string;
  email: string;
  label: string;
  added_at?: string | null;
  active: boolean;
  authenticated: boolean;
  balance: number | null;
  rate_hourly: number;
  assignments_count: number;
  error?: string | null;
}

export interface BurningAccountRef {
  id: string;
  email: string;
  label: string;
  assignments_count: number;
  rate_hourly: number;
}

export interface AccountsOverview {
  active_id: string | null;
  count: number;
  items: AccountSummaryItem[];
  other_active_count: number;
  other_rate_hourly: number;
  other_burning_accounts: BurningAccountRef[];
}

export interface Snapshot {
  updated_at: string;
  cloud: {
    authenticated: boolean;
    direct_mode?: boolean;
    account_id?: string | null;
    account_label?: string | null;
    email: string | null;
    error: string | null;
    usage: UsageInfo | null;
    eligible_gpus: string[];
    ineligible_gpus: string[];
    eligible_tpus: string[];
    renewal: RenewalInfo;
    hardware_catalog?: Record<string, HardwareSpecRef>;
    pricing_meta?: PricingMeta;
    assignments: AssignmentItem[];
  };
  accounts?: AccountsOverview;
  preferences?: PreferencesInfo;
  alerts?: AlertsInfo;
  console_history?: ConsoleHistoryEntry[];
  update?: UpdateInfo;
  notice?: string | null;
}

export interface ExecResult {
  ok: boolean;
  session: string;
  endpoint: string;
  hardware: string;
  shape: string;
  auto_created?: boolean;
  elapsed_seconds?: number;
  stdout?: string;
  stderr?: string;
  display?: string;
  images?: string[];
  image_previews?: Array<{ mime: string; data: string; path: string }>;
  errors?: Array<{ ename: string; evalue: string; traceback: string }>;
}

export interface HardwareOption {
  value: string;
  label: string;
  group: "cpu" | "gpu" | "tpu";
}

export interface AppState {
  currentSnapshot: Snapshot | null;
  activeTab: "overview" | "console";
  isRefreshing: boolean;
  isRefreshingPricing: boolean;
  pollIntervalSeconds: number;
  pollTimer: number | null;
  prefsInitialized: boolean;

  showSettings: boolean;
  savingSettings: boolean;
  checkingUpdate: boolean;
  dismissingUpdate: boolean;
  confirmingSignOut: boolean;
  settingsPollDraft: number;
  settingsDefaultHwDraft: string;
  settingsAutoUpdateDraft: boolean;
  settingsBillingDayDraft: number;
  settingsMonthlyGrantDraft: number;
  settingsPricingUrlDraft: string;
  settingsIdleAlertDraft: number;
  settingsLowBalanceDraft: number;
  settingsHistoryLimitDraft: number;

  authUrl: string | null;
  authBusy: boolean;
  authError: string | null;

  showAccountDrawer: boolean;
  showAddAccountForm: boolean;
  addAccountLabelDraft: string;
  addAccountCodeDraft: string;
  switchingAccountId: string | null;
  renamingAccountId: string | null;
  renameAccountDraft: string;
  confirmingRemoveAccountId: string | null;
  removingAccountId: string | null;

  toastMessage: string | null;
  toastType: "info" | "error" | "success";
  toastTimer: number | null;

  confirmingStopEndpoint: string | null;
  stoppingEndpoint: string | null;
  restartingEndpoint: string | null;
  probingEndpoint: string | null;
  driveMountBusyEndpoint: string | null;
  driveMountJobs: Record<string, DriveMountJobInfo>;
  copiedKey: string | null;
  copyTimer: number | null;

  showCreateForm: boolean;
  showAdvancedCreate: boolean;
  creatingRuntime: boolean;
  createNameDraft: string;
  createHwDraft: string;
  createHighMemDraft: boolean;
  createInitKernelDraft: boolean;
  createWorkDirDraft: string;
  createPackagesDraft: string;
  createEnvDraft: string;
  createStartupCodeDraft: string;

  showBillingEditor: boolean;
  savingBillingDay: boolean;

  consoleTarget: string;
  consoleCode: string;
  consoleRunning: boolean;
  consoleJobId: string | null;
  consoleJobStatus: "idle" | "starting" | "running" | "done" | "error" | "interrupted";
  consoleJobElapsed: number;
  consoleInterrupting: boolean;
  consolePollTimer: number | null;
  lastExecResult: ExecResult | null;
  lastExecError: string | null;
  showConsoleHistory: boolean;
  consolePinBottom: boolean;
  consoleScrollTop: number | null;

  showFileBrowser: boolean;
  filesPath: string;
  filesSession: string | null;
  filesEntries: RemoteFileEntry[];
  filesLoading: boolean;
  filesError: string | null;
  filesUploading: boolean;
  filesDownloadingPath: string | null;
  filesShowPathUpload: boolean;
  filesLocalUploadDraft: string;
  filesDownloadDirDraft: string;
  filesLastDownloaded: string | null;
  confirmingDeleteFile: string | null;
  deletingFile: string | null;
}
