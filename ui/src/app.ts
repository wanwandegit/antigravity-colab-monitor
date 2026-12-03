import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

interface UsageInfo {
  balance: number;
  rate_hourly: number;
  assignments_count: number;
  estimated_hours_remaining: number | null;
}

interface ExpiringBatch {
  granted_at: string;
  expires_at: string;
  days_until_expiry: number;
  remaining_units: number;
  source: string;
}

interface NextExpiringInfo {
  units: number;
  granted_at: string;
  expires_at: string;
  days_until_expiry: number;
  expiry_window_days: number;
  source: "recorded" | "estimated";
  batches?: ExpiringBatch[];
}

interface RenewalInfo {
  billing_day: number | null;
  billing_day_source: "auto" | "manual" | null;
  monthly_grant_units: number;
  next_renewal_date: string | null;
  days_until_renewal: number | null;
  last_grant_detected_at: string | null;
  last_grant_delta: number | null;
  next_expiring?: NextExpiringInfo | null;
}

interface HardwareSpecRef {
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

interface PricingMeta {
  source: "remote" | "bundled";
  catalog_updated_at?: string | null;
  last_synced_at?: string | null;
  models_synced_at?: string | null;
  auto_refresh_hours?: number;
  usd_per_cu_approx?: number;
  observed_count?: number;
  sync_error?: string | null;
}

interface RuntimeSpecs {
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

interface AssignmentItem {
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
}

interface PreferencesInfo {
  poll_interval_seconds: number;
  default_accelerator: string;
  auto_check_updates: boolean;
  pricing_url: string;
}

interface UpdateInfo {
  current_version: string;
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

interface Snapshot {
  updated_at: string;
  cloud: {
    authenticated: boolean;
    direct_mode?: boolean;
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
  preferences?: PreferencesInfo;
  update?: UpdateInfo;
  notice?: string | null;
}

interface ExecResult {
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

const app = new App({ name: "Colab Monitor", version: "0.4.0" }, {});

let currentSnapshot: Snapshot | null = null;
let activeTab: "overview" | "console" = "overview";
let isRefreshing = false;
let isRefreshingPricing = false;
let pollIntervalSeconds = 15;
let pollTimer: number | null = null;
let prefsInitialized = false;

let showSettings = false;
let savingSettings = false;
let checkingUpdate = false;
let dismissingUpdate = false;
let confirmingSignOut = false;
let settingsPollDraft = 15;
let settingsDefaultHwDraft = "CPU";
let settingsAutoUpdateDraft = true;
let settingsBillingDayDraft = 0;
let settingsMonthlyGrantDraft = 200;
let settingsPricingUrlDraft = "";

let authUrl: string | null = null;
let authBusy = false;
let authError: string | null = null;

let toastMessage: string | null = null;
let toastType: "info" | "error" | "success" = "info";
let toastTimer: number | null = null;

let confirmingStopEndpoint: string | null = null;
let stoppingEndpoint: string | null = null;
let restartingEndpoint: string | null = null;
let probingEndpoint: string | null = null;
let copiedKey: string | null = null;
let copyTimer: number | null = null;

// Create runtime drawer state
let showCreateForm = false;
let showAdvancedCreate = false;
let creatingRuntime = false;
let createNameDraft = "";
let createHwDraft = "CPU";
let createHighMemDraft = false;
let createInitKernelDraft = true;
let createWorkDirDraft = "/content";
let createPackagesDraft = "";
let createEnvDraft = "";
let createStartupCodeDraft = "";

let showBillingEditor = false;
let savingBillingDay = false;

let consoleTarget = "auto:CPU";
let consoleCode =
  "import platform, os\nprint('Host:', platform.node(), '| CWD:', os.getcwd())";
let consoleRunning = false;
let lastExecResult: ExecResult | null = null;
let lastExecError: string | null = null;

const FALLBACK_CATALOG: Record<string, HardwareSpecRef> = {
  CPU: {
    vram: "无 GPU",
    ram_standard: "~12.7 GB",
    ram_high_mem: "~51 GB",
    supports_high_mem: true,
    note: "轻量脚本、数据清洗与调试",
  },
  T4: {
    vram: "15 GB",
    ram_standard: "~12.7 GB",
    ram_high_mem: "~51 GB",
    supports_high_mem: true,
    note: "入门 GPU · 推理与中小模型",
  },
  L4: {
    vram: "22.5 GB",
    ram_standard: "~53 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "高性价比 GPU · 固定高内存规格",
  },
  G4: {
    vram: "RTX PRO 6000",
    ram_standard: "高显存",
    ram_high_mem: "高内存",
    supports_high_mem: true,
    note: "新一代工作站级 GPU（以实时检测为准）",
  },
  A100: {
    vram: "40 GB",
    ram_standard: "~83.5 GB",
    ram_high_mem: "~167 GB",
    supports_high_mem: true,
    note: "旗舰训练 GPU · 大模型微调",
  },
  H100: {
    vram: "80 GB",
    ram_standard: "~167 GB",
    ram_high_mem: "~167 GB",
    supports_high_mem: true,
    note: "超大规模训练与推理",
  },
  V5E1: {
    vram: "16 GB HBM",
    ram_standard: "~47 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "TPU v5e-1 · JAX / PyTorch XLA",
  },
  V6E1: {
    vram: "32 GB HBM",
    ram_standard: "~170 GB",
    ram_high_mem: null,
    supports_high_mem: false,
    note: "TPU v6e-1 · 高带宽矩阵加速",
  },
};

const ICONS = {
  logo: `<svg class="brand-logo" viewBox="0 0 128 128" fill="none" aria-hidden="true">
    <rect x="12" y="12" width="104" height="104" rx="26" fill="#F9AB00" fill-opacity="0.16" stroke="#E37400" stroke-width="6"/>
    <path d="M46 50C38.268 50 32 56.268 32 64C32 71.732 38.268 78 46 78C51.6 78 56.4 74.7 58.6 69.9" stroke="#E37400" stroke-width="9" stroke-linecap="round"/>
    <path d="M82 50C89.732 50 96 56.268 96 64C96 71.732 89.732 78 82 78C76.4 78 71.6 74.7 69.4 69.9" stroke="#F9AB00" stroke-width="9" stroke-linecap="round"/>
    <path d="M54 64H74" stroke="#E37400" stroke-width="7.5" stroke-linecap="round"/>
  </svg>`,
  refresh: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M13.5 8a5.5 5.5 0 1 1-1.4-3.7"/><path d="M13.5 2.5v2.8h-2.8"/></svg>`,
  bolt: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9.2 1.8 3.6 9h4.1l-.9 5.2L12.4 7H8.3l.9-5.2Z"/></svg>`,
  server: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="2.5" width="12" height="4.5" rx="1.2"/><rect x="2" y="9" width="12" height="4.5" rx="1.2"/><circle cx="4.5" cy="4.75" r="0.6" fill="currentColor"/><circle cx="4.5" cy="11.25" r="0.6" fill="currentColor"/></svg>`,
  terminal: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="1.8" y="2.5" width="12.4" height="11" rx="2"/><path d="m4.8 6 2.2 2-2.2 2"/><path d="M8.5 10h2.7"/></svg>`,
  play: `<svg class="ico" viewBox="0 0 16 16" fill="currentColor"><path d="M4.5 3.3c0-.7.76-1.14 1.37-.78l7.02 4.18c.59.35.59 1.21 0 1.56l-7.02 4.18c-.61.36-1.37-.08-1.37-.78V3.3Z"/></svg>`,
  plus: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M8 3.2v9.6M3.2 8h9.6"/></svg>`,
  copy: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V3.7A1.2 1.2 0 0 0 9.3 2.5H3.7A1.2 1.2 0 0 0 2.5 3.7v5.6a1.2 1.2 0 0 0 1.2 1.2h1.8"/></svg>`,
  check: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m3.5 8.5 3 3 6-6.5"/></svg>`,
  external: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 3.5H3.8A1.3 1.3 0 0 0 2.5 4.8v7.4a1.3 1.3 0 0 0 1.3 1.3h7.4a1.3 1.3 0 0 0 1.3-1.3V9.5"/><path d="M9.5 2.5h4v4"/><path d="M13.5 2.5 7.5 8.5"/></svg>`,
  calendar: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="2.2" y="3.2" width="11.6" height="10.6" rx="1.8"/><path d="M5.2 1.8v2.6M10.8 1.8v2.6M2.2 6.8h11.6"/></svg>`,
  stop: `<svg class="ico-sm" viewBox="0 0 16 16" fill="currentColor"><rect x="3.5" y="3.5" width="9" height="9" rx="1.8"/></svg>`,
  chip: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1.4"/><path d="M6.2 1.8v2.4M9.8 1.8v2.4M6.2 11.8v2.4M9.8 11.8v2.4M1.8 6.2h2.4M1.8 9.8h2.4M11.8 6.2h2.4M11.8 9.8h2.4"/></svg>`,
  sliders: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 4.5h11M2.5 11.5h11"/><circle cx="6" cy="4.5" r="1.5" fill="var(--bg-primary)"/><circle cx="10.5" cy="11.5" r="1.5" fill="var(--bg-primary)"/></svg>`,
  gear: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="2.2"/><path d="M13.2 9.6a1.1 1.1 0 0 0 .22 1.21l.04.04a1.33 1.33 0 1 1-1.88 1.88l-.04-.04a1.1 1.1 0 0 0-1.21-.22 1.1 1.1 0 0 0-.67 1.01v.12a1.33 1.33 0 1 1-2.66 0v-.06a1.1 1.1 0 0 0-.72-1.01 1.1 1.1 0 0 0-1.21.22l-.04.04a1.33 1.33 0 1 1-1.88-1.88l.04-.04a1.1 1.1 0 0 0 .22-1.21 1.1 1.1 0 0 0-1.01-.67h-.12a1.33 1.33 0 1 1 0-2.66h.06a1.1 1.1 0 0 0 1.01-.72 1.1 1.1 0 0 0-.22-1.21l-.04-.04a1.33 1.33 0 1 1 1.88-1.88l.04.04a1.1 1.1 0 0 0 1.21.22h.05a1.1 1.1 0 0 0 .67-1.01v-.12a1.33 1.33 0 1 1 2.66 0v.06a1.1 1.1 0 0 0 .67 1.01 1.1 1.1 0 0 0 1.21-.22l.04-.04a1.33 1.33 0 1 1 1.88 1.88l-.04.04a1.1 1.1 0 0 0-.22 1.21v.05a1.1 1.1 0 0 0 1.01.67h.12a1.33 1.33 0 1 1 0 2.66h-.06a1.1 1.1 0 0 0-1.01.67Z"/></svg>`,
  sparkle: `<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2v2.4M8 11.6V14M2 8h2.4M11.6 8H14M4 4l1.6 1.6M10.4 10.4 12 12M12 4l-1.6 1.6M5.6 10.4 4 12"/></svg>`,
  close: `<svg class="ico-sm" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg>`,
};

function showToast(msg: string, type: "info" | "error" | "success" = "info") {
  toastMessage = msg;
  toastType = type;
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastMessage = null;
    render();
  }, 5500);
  render();
}

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function isUserTyping(): boolean {
  const el = document.activeElement;
  if (!el) return false;
  const tag = el.tagName.toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

function formatLocalTime(iso: string | undefined | null): string {
  if (!iso) return "--:--:--";
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso;
  }
}

function formatTtl(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "即将刷新";
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${hrs}h ${rem}m` : `${hrs}h`;
}

function getHardwareRef(snap: Snapshot | null, hw: string): HardwareSpecRef {
  const key = (hw || "CPU").toUpperCase();
  return (
    snap?.cloud.hardware_catalog?.[key] ||
    FALLBACK_CATALOG[key] || {
      vram: "以实时检测为准",
      ram_standard: "Standard",
      ram_high_mem: "High-RAM",
      supports_high_mem: true,
      note: "Google Colab 云端加速实例",
    }
  );
}

function hardwareTier(hw: string): "cpu" | "t4" | "mid" | "high" | "tpu" {
  const upper = (hw || "CPU").toUpperCase();
  if (upper === "CPU" || upper === "NONE") return "cpu";
  if (upper.includes("A100") || upper.includes("H100")) return "high";
  if (upper.includes("L4") || upper.includes("G4")) return "mid";
  if (upper.includes("V5") || upper.includes("V6") || upper.includes("TPU")) {
    return "tpu";
  }
  return "t4";
}

function hardwareBadgeClass(hw: string): string {
  const tier = hardwareTier(hw);
  if (tier === "cpu") return "badge-cpu";
  if (tier === "high") return "badge-high-gpu";
  if (tier === "mid") return "badge-mid-gpu";
  if (tier === "tpu") return "badge-tpu";
  return "badge-t4";
}

function hardwareAccentClass(hw: string): string {
  return `accent-${hardwareTier(hw)}`;
}

function pctTone(pct: number): string {
  if (pct >= 88) return "tone-danger";
  if (pct >= 68) return "tone-warn";
  return "tone-ok";
}

async function copyText(text: string, key: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
    }
    copiedKey = key;
    if (copyTimer !== null) window.clearTimeout(copyTimer);
    copyTimer = window.setTimeout(() => {
      copiedKey = null;
      if (!isUserTyping()) render();
    }, 1800);
    render();
  } catch {
    showToast("复制失败，请手动选择复制", "error");
  }
}

function syncConsoleTarget(snap: Snapshot) {
  const assignments = snap.cloud.assignments || [];
  if (consoleTarget.startsWith("session:")) {
    const key = consoleTarget.slice("session:".length);
    const exists = assignments.some(
      (a) => (a.name || a.endpoint) === key || a.endpoint === key
    );
    if (!exists) {
      consoleTarget =
        assignments.length > 0
          ? `session:${assignments[0].name || assignments[0].endpoint}`
          : "auto:CPU";
    }
  } else if (consoleTarget.startsWith("auto:") && assignments.length > 0) {
    consoleTarget = `session:${assignments[0].name || assignments[0].endpoint}`;
  }
}

function syncPreferencesFromSnapshot(snap: Snapshot) {
  const prefs = snap.preferences;
  if (!prefs) return;
  if (prefs.poll_interval_seconds !== pollIntervalSeconds) {
    pollIntervalSeconds = prefs.poll_interval_seconds;
    syncPolling();
  }
  if (!prefsInitialized) {
    prefsInitialized = true;
    createHwDraft = prefs.default_accelerator || "CPU";
    if (consoleTarget.startsWith("auto:")) {
      consoleTarget = `auto:${prefs.default_accelerator || "CPU"}`;
    }
  }
}

function openSettingsDrawer() {
  const snap = currentSnapshot;
  const prefs = snap?.preferences;
  const renewal = snap?.cloud.renewal;
  settingsPollDraft = prefs?.poll_interval_seconds ?? pollIntervalSeconds;
  settingsDefaultHwDraft = prefs?.default_accelerator || "CPU";
  settingsAutoUpdateDraft = prefs?.auto_check_updates ?? true;
  settingsBillingDayDraft = renewal?.billing_day ?? 0;
  settingsMonthlyGrantDraft = renewal?.monthly_grant_units ?? 200;
  settingsPricingUrlDraft = prefs?.pricing_url || "";
  confirmingSignOut = false;
  showSettings = true;
  render();
}

function applySnapshotFromResult(result: any, silent = false) {
  const sc = result?.structuredContent;
  const snap = sc?.snapshot || (sc?.cloud ? sc : null);
  if (!snap) return;

  currentSnapshot = snap as Snapshot;
  syncPreferencesFromSnapshot(currentSnapshot);
  if (currentSnapshot.notice) {
    showToast(currentSnapshot.notice, "success");
    currentSnapshot.notice = null;
  }
  if (currentSnapshot.cloud.authenticated) {
    authUrl = null;
    authError = null;
  }
  syncConsoleTarget(currentSnapshot);

  if (silent && (isUserTyping() || showSettings)) {
    const sub = document.getElementById("sync-time-label");
    if (sub) sub.textContent = formatLocalTime(currentSnapshot.updated_at);
    return;
  }
  render();
}

async function refreshNow(silent = false) {
  if (isRefreshing) return;
  isRefreshing = true;
  if (!silent) render();
  try {
    const res = await app.callServerTool({
      name: "get_colab_status",
      arguments: {},
    });
    if (res.isError) {
      if (!silent) showToast("刷新失败，请稍后重试", "error");
    } else {
      applySnapshotFromResult(res, silent);
    }
  } catch (err: any) {
    if (!silent) {
      showToast(`刷新失败: ${err?.message || err}`, "error");
    }
  } finally {
    isRefreshing = false;
    if (!(silent && isUserTyping())) render();
  }
}

function syncPolling() {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
  if (pollIntervalSeconds > 0) {
    pollTimer = window.setInterval(() => {
      void refreshNow(true);
    }, pollIntervalSeconds * 1000);
  }
}

async function handleSaveSettings(resetObserved = false) {
  if (savingSettings) return;
  savingSettings = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "update_colab_monitor_settings",
      arguments: {
        poll_interval_seconds: settingsPollDraft,
        default_accelerator: settingsDefaultHwDraft,
        auto_check_updates: settingsAutoUpdateDraft,
        billing_day: settingsBillingDayDraft,
        monthly_grant_units: settingsMonthlyGrantDraft,
        pricing_url: settingsPricingUrlDraft.trim(),
        reset_observed_rates: resetObserved,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "保存设置失败", "error");
    } else {
      createHwDraft = settingsDefaultHwDraft || "CPU";
      if (!resetObserved) showSettings = false;
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`保存设置失败: ${err?.message || err}`, "error");
  } finally {
    savingSettings = false;
    render();
  }
}

async function handleCheckUpdate() {
  if (checkingUpdate) return;
  checkingUpdate = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "check_colab_monitor_update",
      arguments: {},
    });
    if (res.isError) {
      showToast("检查更新失败，请稍后重试", "error");
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`检查更新失败: ${err?.message || err}`, "error");
  } finally {
    checkingUpdate = false;
    render();
  }
}

async function handleDismissUpdate(version: string) {
  if (dismissingUpdate) return;
  dismissingUpdate = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "dismiss_colab_update",
      arguments: { version },
    });
    if (!res.isError) {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`操作失败: ${err?.message || err}`, "error");
  } finally {
    dismissingUpdate = false;
    render();
  }
}

async function handleBeginAuth() {
  if (authBusy) return;
  authBusy = true;
  authError = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "begin_colab_auth",
      arguments: {},
    });
    const sc: any = res.structuredContent;
    if (res.isError || !sc?.ok || !sc?.auth_url) {
      authError = sc?.error || "生成 Google 授权链接失败";
    } else {
      authUrl = sc.auth_url;
      const caps = app.getHostCapabilities();
      if (caps?.openLinks) {
        try {
          await app.openLink({ url: authUrl });
        } catch {
          // User can copy URL manually
        }
      }
    }
  } catch (err: any) {
    authError = `启动授权失败: ${err?.message || err}`;
  } finally {
    authBusy = false;
    render();
  }
}

async function handleCompleteAuth() {
  const input = document.getElementById(
    "auth-code-input"
  ) as HTMLInputElement | null;
  const code = (input?.value || "").trim();
  if (!code) {
    authError = "请先粘贴浏览器中 Google 返回的授权码";
    render();
    return;
  }
  authBusy = true;
  authError = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "complete_colab_auth",
      arguments: { code },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      authError = sc?.error || "授权码验证失败，请重新点击第一步生成链接";
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    authError = `提交授权码失败: ${err?.message || err}`;
  } finally {
    authBusy = false;
    render();
  }
}

async function handleSignOut() {
  try {
    const res = await app.callServerTool({
      name: "sign_out_colab",
      arguments: {},
    });
    lastExecResult = null;
    lastExecError = null;
    activeTab = "overview";
    applySnapshotFromResult(res);
  } catch (err: any) {
    showToast(`退出失败: ${err?.message || err}`, "error");
  }
}

function parseEnvDraft(raw: string): { env: Record<string, string> | null; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) return { env: null };
  const result: Record<string, string> = {};
  for (const line of trimmed.split(/\r?\n/)) {
    const l = line.trim();
    if (!l || l.startsWith("#")) continue;
    const eq = l.indexOf("=");
    if (eq <= 0) {
      return { env: null, error: `环境变量格式错误（应为 KEY=VALUE）：${l}` };
    }
    const k = l.slice(0, eq).trim();
    const v = l.slice(eq + 1).trim();
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(k)) {
      return { env: null, error: `无效的环境变量名：${k}` };
    }
    result[k] = v;
  }
  return { env: Object.keys(result).length > 0 ? result : null };
}

function parsePackagesDraft(raw: string): string[] | null {
  const parts = raw
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return parts.length > 0 ? parts : null;
}

async function handleCreateRuntime() {
  if (creatingRuntime) return;

  const hwToUse = createHwDraft || "CPU";
  const ref = getHardwareRef(currentSnapshot, hwToUse);
  const effectiveHighMem = ref.supports_high_mem ? createHighMemDraft : false;

  const envParsed = parseEnvDraft(createEnvDraft);
  if (envParsed.error) {
    showToast(envParsed.error, "error");
    return;
  }
  const pkgs = parsePackagesDraft(createPackagesDraft);

  creatingRuntime = true;
  render();
  try {
    const args: Record<string, unknown> = {
      accelerator: hwToUse,
      name: createNameDraft.trim(),
      high_mem: effectiveHighMem,
      init_kernel: createInitKernelDraft,
    };
    const wd = createWorkDirDraft.trim();
    if (wd && wd !== "/content") args.work_dir = wd;
    if (pkgs) args.packages = pkgs;
    if (envParsed.env) args.env = envParsed.env;
    if (createStartupCodeDraft.trim()) {
      args.startup_code = createStartupCodeDraft.trim();
    }

    const res = await app.callServerTool({
      name: "create_colab_runtime",
      arguments: args,
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "创建服务器失败", "error");
    } else {
      showCreateForm = false;
      createNameDraft = "";
      createPackagesDraft = "";
      createEnvDraft = "";
      createStartupCodeDraft = "";
      createWorkDirDraft = "/content";
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`创建服务器失败: ${err?.message || err}`, "error");
  } finally {
    creatingRuntime = false;
    render();
  }
}

async function handleInspectRuntime(endpointOrName: string) {
  if (probingEndpoint) return;
  probingEndpoint = endpointOrName;
  render();
  try {
    const res = await app.callServerTool({
      name: "inspect_colab_runtime",
      arguments: { session: endpointOrName },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "检测硬件参数失败", "error");
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`检测硬件参数失败: ${err?.message || err}`, "error");
  } finally {
    probingEndpoint = null;
    render();
  }
}

async function handleStopAssignment(endpoint: string) {
  if (stoppingEndpoint) return;
  stoppingEndpoint = endpoint;
  confirmingStopEndpoint = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "stop_colab_runtime",
      arguments: { endpoint_or_name: endpoint },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "停止实例失败", "error");
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`停止实例失败: ${err?.message || err}`, "error");
  } finally {
    stoppingEndpoint = null;
    render();
  }
}

async function handleRestartKernel(endpointOrName: string) {
  if (restartingEndpoint) return;
  restartingEndpoint = endpointOrName;
  render();
  try {
    const res = await app.callServerTool({
      name: "restart_colab_kernel",
      arguments: { session: endpointOrName },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "重启内核失败", "error");
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`重启内核失败: ${err?.message || err}`, "error");
  } finally {
    restartingEndpoint = null;
    render();
  }
}

async function handleRunConsoleCode() {
  if (consoleRunning) return;
  const textarea = document.getElementById(
    "console-code-input"
  ) as HTMLTextAreaElement | null;
  const targetSel = document.getElementById(
    "console-target-select"
  ) as HTMLSelectElement | null;
  if (textarea) consoleCode = textarea.value;
  if (targetSel) consoleTarget = targetSel.value;

  const trimmed = consoleCode.trim();
  if (!trimmed) {
    showToast("请先输入 Python 代码或 !shell 命令", "error");
    return;
  }

  let sessionArg = "";
  let accelArg = "";
  if (consoleTarget.startsWith("session:")) {
    sessionArg = consoleTarget.slice("session:".length);
  } else if (consoleTarget.startsWith("auto:")) {
    accelArg = consoleTarget.slice("auto:".length);
  }

  consoleRunning = true;
  lastExecError = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_run_colab_code",
      arguments: {
        code: trimmed,
        session: sessionArg,
        accelerator: accelArg,
        auto_create: true,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.error) {
      lastExecError = sc?.error || "执行失败";
      showToast(lastExecError, "error");
    } else if (sc?.execution) {
      lastExecResult = sc.execution as ExecResult;
      if (sc.snapshot) {
        currentSnapshot = sc.snapshot as Snapshot;
        consoleTarget = `session:${lastExecResult.session}`;
      }
      if (lastExecResult.auto_created) {
        showToast(
          `已自动创建并连接 ${lastExecResult.hardware} 实例 ${lastExecResult.session}`,
          "success"
        );
      }
    }
  } catch (err: any) {
    lastExecError = `执行失败: ${err?.message || err}`;
    showToast(lastExecError, "error");
  } finally {
    consoleRunning = false;
    render();
  }
}

async function handleSaveBillingDay(dayValue: number, monthlyGrant = 0) {
  if (savingBillingDay) return;
  savingBillingDay = true;
  render();
  try {
    const args: Record<string, number> = { day_of_month: dayValue };
    if (monthlyGrant > 0) args.monthly_grant_units = monthlyGrant;
    const res = await app.callServerTool({
      name: "set_billing_day",
      arguments: args,
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "保存发放日失败", "error");
    } else {
      showBillingEditor = false;
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`保存发放日失败: ${err?.message || err}`, "error");
  } finally {
    savingBillingDay = false;
    render();
  }
}

async function refreshPricingNow() {
  if (isRefreshingPricing) return;
  isRefreshingPricing = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "refresh_colab_pricing",
      arguments: {},
    });
    if (res.isError) {
      showToast("刷新机型与费率失败，请稍后重试", "error");
    } else {
      applySnapshotFromResult(res, false);
    }
  } catch (err: any) {
    showToast(`刷新机型与费率失败: ${err?.message || err}`, "error");
  } finally {
    isRefreshingPricing = false;
    render();
  }
}

function formatModelRate(
  ref: HardwareSpecRef,
  highMem = false
): { text: string; rate: number | null; isLive: boolean } {
  const useHm = highMem && ref.supports_high_mem && ref.rate_high_mem != null;
  const rate = useHm ? ref.rate_high_mem ?? null : ref.rate_standard ?? null;
  const src = useHm ? ref.rate_high_mem_source : ref.rate_standard_source;
  const isLive = src === "live";
  if (rate === null || rate === undefined) {
    return { text: "待实测", rate: null, isLive: false };
  }
  const prefix = isLive ? "" : "~";
  return { text: `${prefix}${rate.toFixed(2)} CU/hr`, rate, isLive };
}

function buildHardwareOptions(
  snap: Snapshot
): Array<{ value: string; label: string; group: "cpu" | "gpu" | "tpu" }> {
  const opts: Array<{ value: string; label: string; group: "cpu" | "gpu" | "tpu" }> = [
    { value: "CPU", label: "CPU", group: "cpu" },
  ];
  const seen = new Set<string>(["CPU"]);
  const gpuOrder = ["T4", "L4", "A100", "G4", "H100"];
  const eligibleGpus = (snap.cloud.eligible_gpus || []).map((g) => g.toUpperCase());
  const eligibleGpuSet = new Set(eligibleGpus);

  for (const g of gpuOrder) {
    if ((eligibleGpuSet.size === 0 || eligibleGpuSet.has(g)) && !seen.has(g)) {
      opts.push({ value: g, label: g, group: "gpu" });
      seen.add(g);
    }
  }
  // Dynamically include any brand-new GPU models Google Colab adds
  for (const g of eligibleGpus) {
    if (!seen.has(g)) {
      opts.push({ value: g, label: g, group: "gpu" });
      seen.add(g);
    }
  }
  for (const tRaw of snap.cloud.eligible_tpus || []) {
    const t = tRaw.toUpperCase();
    if (!seen.has(t)) {
      opts.push({ value: t, label: t, group: "tpu" });
      seen.add(t);
    }
  }
  return opts;
}

function buildCombinedOutput(r: ExecResult): string {
  const parts: string[] = [];
  if (r.stdout) parts.push(r.stdout);
  if (r.display) parts.push(r.display);
  if (r.stderr) parts.push(`[stderr]\n${r.stderr}`);
  if (r.errors && r.errors.length > 0) {
    for (const err of r.errors) {
      parts.push(err.traceback || `${err.ename}: ${err.evalue}`);
    }
  }
  return parts.join("\n").trim() || "(无文本输出)";
}

function renderOnboarding(): string {
  return `
    <section class="card onboarding-card">
      <div class="onboarding-hero">
        <div class="onboarding-icon">${ICONS.logo}</div>
        <div>
          <div class="card-title">连接 Google Colab 账号</div>
          <p class="muted small">
            授权后即可在 Antigravity 内直接按需配置并创建云端 GPU/CPU 实例、查看实时显存与内存参数、运行代码与 Notebook，并追踪计算单元消耗与过期时间。
          </p>
        </div>
      </div>

      <div class="feature-grid">
        <div class="feature-chip"><strong>云端内核直连</strong><span>WebSocket 直连执行代码与 Notebook</span></div>
        <div class="feature-chip"><strong>硬件参数可视</strong><span>显存 / 内存 / 磁盘实时检测</span></div>
        <div class="feature-chip"><strong>算力与费率监控</strong><span>余额、过期提醒与一键停机</span></div>
      </div>

      <div class="auth-steps">
        <div class="auth-row">
          <button id="btn-begin-auth" class="btn btn-primary" ${authBusy ? "disabled" : ""}>
            ${authBusy && !authUrl ? "正在生成授权链接..." : "1. 打开 Google 授权页"}
          </button>
          ${
            authUrl
              ? `<button id="btn-reopen-auth" class="btn btn-ghost">重新打开</button>`
              : ""
          }
        </div>
        ${
          authUrl
            ? `
          <div class="auth-url-box">
            <div class="tiny-label">若浏览器未自动打开，可复制下方链接：</div>
            <div class="auth-row">
              <input class="code-input url-readonly" type="text" readonly value="${escapeHtml(authUrl)}" id="auth-url-input" />
              <button id="btn-copy-auth-url" class="btn btn-secondary btn-sm">
                ${copiedKey === "auth_url" ? "已复制" : "复制"}
              </button>
            </div>
          </div>
          <div class="auth-row">
            <input
              id="auth-code-input"
              class="code-input"
              type="text"
              placeholder="2. 粘贴 Google 页面返回的授权码"
              autocomplete="off"
            />
            <button id="btn-complete-auth" class="btn btn-accent" ${authBusy ? "disabled" : ""}>
              ${authBusy ? "验证中..." : "完成授权"}
            </button>
          </div>
        `
            : ""
        }
        ${authError ? `<div class="inline-error">${escapeHtml(authError)}</div>` : ""}
      </div>
      <div class="tiny-label">凭证通过系统凭据管理器安全存储在本地，不会上传到第三方服务器。</div>
    </section>
  `;
}

function renderRenewalBar(snap: Snapshot): string {
  const r = snap.cloud.renewal || {
    billing_day: null,
    billing_day_source: null,
    monthly_grant_units: 200,
    next_renewal_date: null,
    days_until_renewal: null,
    last_grant_detected_at: null,
    last_grant_delta: null,
  };
  const monthlyUnits = r.monthly_grant_units || 200;

  if (showBillingEditor) {
    const dayOpts = Array.from({ length: 31 }, (_, i) => i + 1)
      .map(
        (d) =>
          `<option value="${d}" ${r.billing_day === d ? "selected" : ""}>每月 ${d} 日</option>`
      )
      .join("");
    const grantPresets = [100, 200, 500];
    if (!grantPresets.includes(monthlyUnits)) grantPresets.push(monthlyUnits);
    grantPresets.sort((a, b) => a - b);
    const grantOpts = grantPresets
      .map(
        (u) =>
          `<option value="${u}" ${monthlyUnits === u ? "selected" : ""}>+${u} CU/月</option>`
      )
      .join("");
    return `
      <div class="renewal-bar">
        <div class="renewal-edit">
          <span class="tiny-label">发放周期：</span>
          <select id="billing-day-select" class="select-input">
            ${dayOpts}
          </select>
          <select id="billing-grant-select" class="select-input">
            ${grantOpts}
          </select>
          <button id="btn-save-billing" class="btn btn-primary btn-sm" ${savingBillingDay ? "disabled" : ""}>保存</button>
          ${
            r.billing_day
              ? `<button id="btn-clear-billing" class="btn btn-ghost btn-sm" ${savingBillingDay ? "disabled" : ""}>清除</button>`
              : ""
          }
          <button id="btn-cancel-billing" class="btn btn-ghost btn-sm">取消</button>
        </div>
      </div>
    `;
  }

  const sourceHint =
    r.billing_day_source === "auto"
      ? "自动记录"
      : r.billing_day_source === "manual"
      ? "手动"
      : "";

  return `
    <div class="renewal-bar">
      <div class="renewal-text">
        ${ICONS.calendar}
        <span>
          ${
            r.next_renewal_date
              ? `下次发放 <strong>${escapeHtml(r.next_renewal_date)}</strong>（<strong>${r.days_until_renewal} 天后</strong>${sourceHint ? ` · ${sourceHint}` : ""}）· 每月 +${monthlyUnits} CU`
              : `每月 <strong>+${monthlyUnits} CU</strong>（每批 90 天有效）· 下次到账将自动记录发放日`
          }
        </span>
      </div>
      <div class="controls">
        <button id="btn-open-billing" class="link-btn">账单</button>
        <button id="btn-edit-billing" class="link-btn">
          ${r.billing_day ? `每月 ${r.billing_day} 日` : "设置日期"}
        </button>
      </div>
    </div>
  `;
}

function renderSpecMeter(
  label: string,
  valueText: string,
  pct: number | null,
  subText = ""
): string {
  const safePct = pct !== null ? Math.max(0, Math.min(100, pct)) : null;
  const tone = safePct !== null ? pctTone(safePct) : "";
  return `
    <div class="spec-tile">
      <div class="spec-tile-head">
        <span class="spec-label">${escapeHtml(label)}</span>
        <span class="spec-val">${escapeHtml(valueText)}</span>
      </div>
      ${
        safePct !== null
          ? `<div class="progress-track"><div class="progress-fill ${tone}" style="width:${safePct.toFixed(1)}%"></div></div>`
          : ""
      }
      ${subText ? `<div class="spec-sub">${escapeHtml(subText)}</div>` : ""}
    </div>
  `;
}

function renderRuntimeSpecsPanel(a: AssignmentItem, isProbing: boolean): string {
  const sp = a.specs;
  const targetKey = a.name || a.endpoint;

  if (!sp) {
    const est = a.estimated_specs || getHardwareRef(currentSnapshot, a.hardware);
    const estRam =
      a.shape === "High-RAM" && est.ram_high_mem ? est.ram_high_mem : est.ram_standard;
    return `
      <div class="specs-fallback">
        <div class="specs-fallback-info">
          <span class="tiny-label">参考配置：</span>
          <span class="mini-chip">显存 ${escapeHtml(est.vram)}</span>
          <span class="mini-chip">内存 ${escapeHtml(estRam)}</span>
        </div>
        <button class="link-btn" data-inspect-runtime="${escapeHtml(targetKey)}" ${isProbing ? "disabled" : ""}>
          ${isProbing ? "正在检测..." : "检测实时显存 / 内存"}
        </button>
      </div>
    `;
  }

  const tiles: string[] = [];

  if (sp.gpu_name && sp.gpu_vram_total_gb != null) {
    const used = sp.gpu_vram_used_gb ?? 0;
    const total = sp.gpu_vram_total_gb;
    const pct = total > 0 ? (used / total) * 100 : 0;
    const extras: string[] = [sp.gpu_name];
    if (sp.gpu_util_pct != null) extras.push(`利用率 ${sp.gpu_util_pct}%`);
    if (sp.gpu_temp_c != null) extras.push(`${sp.gpu_temp_c}°C`);
    tiles.push(
      renderSpecMeter(
        "GPU 显存",
        `${used.toFixed(1)} / ${total.toFixed(1)} GB`,
        pct,
        extras.join(" · ")
      )
    );
  } else {
    tiles.push(
      renderSpecMeter(
        "计算核心",
        sp.cpu_count ? `${sp.cpu_count} vCPU` : "CPU 模式",
        null,
        a.hardware === "CPU" ? "无独立 GPU" : `${a.hardware} 加速器`
      )
    );
  }

  if (sp.ram_total_gb != null) {
    const used = sp.ram_used_gb ?? 0;
    const total = sp.ram_total_gb;
    const pct = total > 0 ? (used / total) * 100 : 0;
    const cpuHint =
      sp.gpu_name && sp.cpu_count ? `${sp.cpu_count} vCPU` : `${pct.toFixed(0)}% 已用`;
    tiles.push(
      renderSpecMeter(
        "系统内存",
        `${used.toFixed(1)} / ${total.toFixed(1)} GB`,
        pct,
        cpuHint
      )
    );
  }

  if (sp.disk_total_gb != null) {
    const used = sp.disk_used_gb ?? 0;
    const total = sp.disk_total_gb;
    const pct = total > 0 ? (used / total) * 100 : 0;
    tiles.push(
      renderSpecMeter(
        "磁盘 (/content)",
        `${used.toFixed(1)} / ${total.toFixed(1)} GB`,
        pct,
        `剩余 ${Math.max(0, total - used).toFixed(1)} GB`
      )
    );
  }

  const envTags: string[] = [];
  if (sp.python_version) envTags.push(`Python ${sp.python_version}`);
  if (sp.cuda_version) envTags.push(`CUDA ${sp.cuda_version}`);
  if (sp.torch_version) envTags.push(`PyTorch ${sp.torch_version}`);
  if (sp.cwd && sp.cwd !== "/content") envTags.push(`CWD ${sp.cwd}`);

  return `
    <div class="specs-panel">
      <div class="specs-grid">${tiles.join("")}</div>
      <div class="specs-env-row">
        <div class="specs-env-tags">
          ${envTags.map((t) => `<span class="mini-chip">${escapeHtml(t)}</span>`).join("")}
        </div>
        <span class="tiny-label">检测于 ${escapeHtml(formatLocalTime(sp.probed_at))}</span>
      </div>
    </div>
  `;
}

function renderCreateDrawer(
  snap: Snapshot,
  hwOpts: Array<{ value: string; label: string; group: "cpu" | "gpu" | "tpu" }>
): string {
  const ref = getHardwareRef(snap, createHwDraft);
  const effectiveHm = ref.supports_high_mem && createHighMemDraft;
  const ramPreview =
    effectiveHm && ref.ram_high_mem
      ? `${ref.ram_high_mem} (High-RAM)`
      : `${ref.ram_standard}${ref.supports_high_mem ? " (Standard)" : " (固定规格)"}`;
  const rateInfo = formatModelRate(ref, effectiveHm);
  const balance = snap.cloud.usage?.balance ?? null;
  const estHours =
    balance !== null && rateInfo.rate !== null && rateInfo.rate > 0
      ? `按当前余额约可用 ${(balance / rateInfo.rate).toFixed(1)}h`
      : "";

  return `
    <div class="create-box">
      <div class="create-head">
        <span class="create-section-label">配置新建云端服务器</span>
        <span class="tiny-label">确认参数后再分配计费资源</span>
      </div>

      <div class="hw-picker">
        ${hwOpts
          .map((o) => {
            const selected = createHwDraft === o.value;
            const tierCls = hardwareBadgeClass(o.value);
            const itemRef = getHardwareRef(snap, o.value);
            const itemRate = formatModelRate(itemRef, false);
            return `
              <button
                type="button"
                class="hw-chip ${selected ? "hw-chip-selected" : ""}"
                data-pick-hw="${escapeHtml(o.value)}"
                ${creatingRuntime ? "disabled" : ""}
              >
                <span class="hw-chip-dot ${tierCls}"></span>
                <span class="hw-chip-name">${escapeHtml(o.label)}</span>
                <span class="hw-chip-vram">${escapeHtml(itemRef.vram)}${itemRate.rate !== null ? ` · ${itemRate.isLive ? "" : "~"}${itemRate.rate.toFixed(2)}/hr` : ""}</span>
              </button>
            `;
          })
          .join("")}
      </div>

      <div class="spec-preview-bar">
        <div class="spec-preview-metrics">
          <span><strong>显存：</strong>${escapeHtml(ref.vram)}</span>
          <span><strong>内存：</strong>${escapeHtml(ramPreview)}</span>
          <span>
            <strong>计费：</strong>${escapeHtml(rateInfo.text)}
            <span class="rate-src-tag ${rateInfo.isLive ? "rate-src-live" : ""}">${rateInfo.isLive ? "实测" : "参考"}</span>
          </span>
        </div>
        <div class="tiny-label">${escapeHtml(ref.note)}${estHours ? ` · ${escapeHtml(estHours)}` : ""}</div>
      </div>

      <div class="create-fields">
        <div class="field-row">
          <label class="field-label" for="create-name-input">会话名称</label>
          <input
            id="create-name-input"
            class="code-input"
            type="text"
            placeholder="可选，如 train_l4（留空自动生成）"
            value="${escapeHtml(createNameDraft)}"
            ${creatingRuntime ? "disabled" : ""}
          />
        </div>

        <div class="toggle-grid">
          <label class="checkbox-label ${!ref.supports_high_mem ? "label-disabled" : ""}">
            <input
              id="create-hm-check"
              type="checkbox"
              ${ref.supports_high_mem && createHighMemDraft ? "checked" : ""}
              ${creatingRuntime || !ref.supports_high_mem ? "disabled" : ""}
            />
            <span>
              高内存 (High-RAM)
              ${!ref.supports_high_mem ? `<em class="tiny-label"> · 该机型固定单一高内存</em>` : ""}
            </span>
          </label>

          <label class="checkbox-label">
            <input
              id="create-init-check"
              type="checkbox"
              ${createInitKernelDraft ? "checked" : ""}
              ${creatingRuntime ? "disabled" : ""}
            />
            <span>创建后立即预热内核并自动检测真实显存 / 内存</span>
          </label>
        </div>

        <button
          type="button"
          id="btn-toggle-advanced"
          class="advanced-toggle"
          ${creatingRuntime ? "disabled" : ""}
        >
          ${ICONS.sliders}
          <span>${showAdvancedCreate ? "收起高级启动配置" : "高级启动配置（工作目录 / 预装依赖 / 环境变量 / 初始化命令）"}</span>
        </button>

        ${
          showAdvancedCreate
            ? `
          <div class="advanced-box">
            <div class="field-row">
              <label class="field-label" for="create-workdir-input">工作目录</label>
              <input
                id="create-workdir-input"
                class="code-input"
                type="text"
                placeholder="/content"
                value="${escapeHtml(createWorkDirDraft)}"
                ${creatingRuntime ? "disabled" : ""}
              />
            </div>

            <div class="field-row">
              <label class="field-label" for="create-pkgs-input">预装依赖</label>
              <input
                id="create-pkgs-input"
                class="code-input"
                type="text"
                placeholder="空格或逗号分隔，如 transformers accelerate"
                value="${escapeHtml(createPackagesDraft)}"
                ${creatingRuntime ? "disabled" : ""}
              />
            </div>

            <div class="field-col">
              <label class="field-label" for="create-env-input">环境变量（每行 KEY=VALUE）</label>
              <textarea
                id="create-env-input"
                class="mini-textarea"
                rows="2"
                spellcheck="false"
                placeholder="HF_ENDPOINT=https://hf-mirror.com&#10;WANDB_MODE=disabled"
                ${creatingRuntime ? "disabled" : ""}
              >${escapeHtml(createEnvDraft)}</textarea>
            </div>

            <div class="field-col">
              <label class="field-label" for="create-startup-input">启动后自动执行（Python 或 !shell）</label>
              <textarea
                id="create-startup-input"
                class="mini-textarea"
                rows="2"
                spellcheck="false"
                placeholder="例如：!git clone https://github.com/..."
                ${creatingRuntime ? "disabled" : ""}
              >${escapeHtml(createStartupCodeDraft)}</textarea>
            </div>
          </div>
        `
            : ""
        }
      </div>

      <div class="create-row create-footer">
        <button id="btn-cancel-create" class="btn btn-ghost btn-sm" ${creatingRuntime ? "disabled" : ""}>取消</button>
        <button id="btn-submit-create" class="btn btn-primary btn-sm" ${creatingRuntime ? "disabled" : ""}>
          ${
            creatingRuntime
              ? "正在申请实例并检测硬件..."
              : `确认创建 ${escapeHtml(createHwDraft)}${ref.supports_high_mem && createHighMemDraft ? " · High-RAM" : ""}`
          }
        </button>
      </div>
    </div>
  `;
}

function renderOverviewTab(snap: Snapshot): string {
  const { cloud } = snap;
  const usage = cloud.usage;
  const balance = usage ? usage.balance : null;
  const rate = usage ? usage.rate_hourly : null;
  const count = usage ? usage.assignments_count : cloud.assignments.length;
  const est = usage?.estimated_hours_remaining;
  const monthlyGrant = cloud.renewal?.monthly_grant_units || 200;
  const balancePct =
    balance !== null ? Math.max(0, Math.min(100, (balance / monthlyGrant) * 100)) : 0;

  const balanceTone =
    balance === null
      ? ""
      : balance < 5
      ? "tone-danger"
      : balance < 25
      ? "tone-warn"
      : "tone-ok";
  const rateTone = rate !== null && rate > 0 ? "tone-warn" : "tone-ok";

  const hwOpts = buildHardwareOptions(snap);
  if (!hwOpts.some((o) => o.value === createHwDraft)) {
    createHwDraft = hwOpts[0]?.value || "CPU";
  }

  const email = cloud.email || "Google Colab";
  const avatarLetter = email.slice(0, 1).toUpperCase();

  const activeHwSummary =
    cloud.assignments.length > 0
      ? cloud.assignments.map((a) => a.hardware).join(" / ")
      : "按需自动创建";

  const createFormHtml = showCreateForm ? renderCreateDrawer(snap, hwOpts) : "";

  const quickChips = hwOpts.slice(0, 5);
  const runtimesHtml =
    cloud.assignments.length === 0
      ? showCreateForm
        ? ""
        : `
        <div class="empty-card">
          <div class="empty-title">当前没有运行中的云端服务器（零消耗）</div>
          <div class="empty-desc">
            选择下方任意机型将<strong>打开配置面板</strong>（可预览显存、选择高内存与预装依赖，确认后再创建）；也可前往「直连控制台」自动按需建机：
          </div>
          <div class="quick-launch-row">
            ${quickChips
              .map((o) => {
                const ref = getHardwareRef(snap, o.value);
                return `<button class="btn btn-secondary btn-sm" data-open-create-hw="${escapeHtml(o.value)}" ${creatingRuntime ? "disabled" : ""}>配置 ${escapeHtml(o.label)} <span class="btn-sub-tag">${escapeHtml(ref.vram)}</span></button>`;
              })
              .join("")}
            <button id="btn-goto-console" class="btn btn-ghost btn-sm">去控制台 →</button>
          </div>
        </div>
      `
      : `<div class="list">
          ${cloud.assignments
            .map((a) => {
              const isConfirming = confirmingStopEndpoint === a.endpoint;
              const isStopping = stoppingEndpoint === a.endpoint;
              const isRestarting =
                restartingEndpoint === a.endpoint ||
                (a.name && restartingEndpoint === a.name);
              const isProbing =
                probingEndpoint === a.endpoint ||
                (a.name && probingEndpoint === a.name);
              const kStatus = a.kernel_status || "ready";
              const kPillClass =
                kStatus === "busy"
                  ? "pill-warn"
                  : kStatus === "idle"
                  ? "pill-ok"
                  : "pill-muted";
              const kLabel =
                kStatus === "busy"
                  ? `执行中${a.running_task ? ` · ${a.running_task}` : ""}`
                  : kStatus === "idle"
                  ? "内核空闲"
                  : "已分配";
              const targetKey = a.name || a.endpoint;
              const isCopied = copiedKey === a.endpoint;

              const rtRate =
                a.rate_hourly !== null && a.rate_hourly !== undefined
                  ? `${a.rate_source === "live" ? "" : "~"}${a.rate_hourly.toFixed(2)} CU/hr`
                  : null;

              return `
                <div class="runtime-card ${hardwareAccentClass(a.hardware)}">
                  <div class="runtime-head">
                    <div class="item-top">
                      <span class="hw-badge ${hardwareBadgeClass(a.hardware)}">${escapeHtml(a.hardware)}</span>
                      <span class="item-title">${escapeHtml(a.name || a.endpoint)}</span>
                      <span class="tag">${escapeHtml(a.shape)}</span>
                      ${rtRate ? `<span class="tag">${escapeHtml(rtRate)}</span>` : ""}
                    </div>
                    <span class="pill ${kPillClass}">${escapeHtml(kLabel)}</span>
                  </div>

                  ${renderRuntimeSpecsPanel(a, Boolean(isProbing))}

                  <div class="runtime-meta">
                    <span class="meta-chip" title="Endpoint ID">
                      <code>${escapeHtml(a.endpoint)}</code>
                      <button class="icon-inline-btn" data-copy-ep="${escapeHtml(a.endpoint)}" title="复制 Endpoint">
                        ${isCopied ? ICONS.check : ICONS.copy}
                      </button>
                    </span>
                    <span class="meta-chip">TTL ${escapeHtml(formatTtl(a.token_expires_in_seconds))}</span>
                    ${
                      a.last_execution
                        ? `<span class="meta-chip">最近: ${escapeHtml(a.last_execution)}</span>`
                        : ""
                    }
                  </div>

                  <div class="runtime-actions">
                    ${
                      isStopping
                        ? `<span class="muted small">正在停止并释放云端实例...</span>`
                        : isConfirming
                        ? `
                          <span class="tiny-label confirm-hint">确认释放该实例？（未保存的本地磁盘文件将丢失）</span>
                          <div class="controls">
                            <button class="btn btn-danger btn-sm" data-confirm-stop="${escapeHtml(a.endpoint)}">确认停止</button>
                            <button class="btn btn-ghost btn-sm" data-cancel-stop="1">取消</button>
                          </div>
                        `
                        : `
                          <div class="controls">
                            <button class="btn btn-secondary btn-sm" data-use-console="${escapeHtml(targetKey)}" title="在直连控制台运行代码">
                              ${ICONS.terminal}<span>控制台</span>
                            </button>
                            <button class="btn btn-ghost btn-sm" data-inspect-runtime="${escapeHtml(targetKey)}" ${isProbing ? "disabled" : ""} title="检测实时显存 / 内存 / 磁盘占用">
                              ${ICONS.chip}<span>${isProbing ? "检测中..." : "刷新硬件"}</span>
                            </button>
                            <button class="btn btn-ghost btn-sm" data-restart-kernel="${escapeHtml(targetKey)}" ${isRestarting ? "disabled" : ""} title="重启远程 Python 内核">
                              ${isRestarting ? "重启中..." : "重启内核"}
                            </button>
                            ${
                              a.web_url
                                ? `<button class="btn btn-ghost btn-sm" data-open-web="${escapeHtml(a.web_url)}" title="在浏览器挂载打开同一实例">${ICONS.external}<span>网页</span></button>`
                                : ""
                            }
                          </div>
                          <button class="btn btn-outline-danger btn-sm" data-ask-stop="${escapeHtml(a.endpoint)}">
                            ${ICONS.stop}<span>停止</span>
                          </button>
                        `
                    }
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>`;

  const pm = cloud.pricing_meta;
  const pricingSourceLabel =
    pm?.source === "remote" ? "远端同步" : "内置参考";
  const observedNote =
    pm?.observed_count && pm.observed_count > 0
      ? ` · ${pm.observed_count} 项实测`
      : "";
  const syncedLabel = pm?.models_synced_at
    ? formatLocalTime(pm.models_synced_at)
    : formatLocalTime(snap.updated_at);

  const ineligibleHtml =
    cloud.ineligible_gpus && cloud.ineligible_gpus.length > 0
      ? `<div class="ineligible-row tiny-label">当前套餐暂不可用：${cloud.ineligible_gpus
          .map((g) => {
            const r = getHardwareRef(snap, g);
            const rt = formatModelRate(r, false);
            return `${escapeHtml(g)}${rt.rate !== null ? ` (${rt.text})` : ""}`;
          })
          .join(" · ")}</div>`
      : "";

  const pricingSection = `
    <div class="pricing-section">
      <div class="pricing-head">
        <div class="item-top">
          <span class="pricing-title">可用机型与计费</span>
          <span class="tiny-label">${escapeHtml(pricingSourceLabel)}${escapeHtml(observedNote)} · 自动刷新 (${pm?.auto_refresh_hours ?? 12}h) · ${escapeHtml(syncedLabel)}</span>
        </div>
        <button id="btn-refresh-pricing" class="btn btn-ghost btn-sm ${isRefreshingPricing ? "is-spinning" : ""}" ${isRefreshingPricing ? "disabled" : ""} title="立即从 Colab 与远端同步最新机型及计费速率">
          ${ICONS.refresh}<span>${isRefreshingPricing ? "刷新中..." : "刷新机型与费率"}</span>
        </button>
      </div>
      <div class="pricing-grid">
        ${hwOpts
          .map((o) => {
            const ref = getHardwareRef(snap, o.value);
            const stdInfo = formatModelRate(ref, false);
            const hmInfo = formatModelRate(ref, true);
            const hasDistinctHm =
              ref.supports_high_mem &&
              ref.rate_high_mem != null &&
              ref.rate_standard != null &&
              Math.abs(ref.rate_high_mem - ref.rate_standard) >= 0.01;
            const mainRateHtml =
              stdInfo.rate === null
                ? `<div class="pricing-rate">待实测</div>`
                : hasDistinctHm
                ? `<div class="pricing-rate"><span class="rate-tier-lbl">标准</span> ${escapeHtml(stdInfo.text)}</div>
                   <div class="pricing-rate-hm"><span class="rate-tier-lbl">高内存</span> ${escapeHtml(hmInfo.text)}</div>`
                : `<div class="pricing-rate">${escapeHtml(stdInfo.text)}</div>`;
            const estH =
              balance !== null && stdInfo.rate !== null && stdInfo.rate > 0
                ? `约 ${(balance / stdInfo.rate).toFixed(0)}h`
                : "";
            const isAnyLive =
              ref.rate_standard_source === "live" || ref.rate_high_mem_source === "live";
            const srcTip = isAnyLive
              ? "已按本账号实际运行记录校准"
              : "~ 表示参考估算值，实际运行该机型后会自动校准为实测费率";
            return `
              <button type="button" class="pricing-tile" data-open-create-hw="${escapeHtml(o.value)}" title="${escapeHtml(`${o.label}: ${ref.note}；${srcTip}（点击打开新建配置）`)}">
                <div class="pricing-tile-top">
                  <span class="hw-badge ${hardwareBadgeClass(o.value)}">${escapeHtml(o.label)}</span>
                  <span class="rate-src-tag ${isAnyLive ? "rate-src-live" : ""}">${isAnyLive ? "实测" : "参考"}</span>
                </div>
                <div class="pricing-rates">${mainRateHtml}</div>
                <div class="pricing-sub">${escapeHtml(ref.vram)}${estH ? ` · ${escapeHtml(estH)}` : ""}</div>
              </button>
            `;
          })
          .join("")}
      </div>
      ${ineligibleHtml}
    </div>
  `;

  const nextExp = cloud.renewal?.next_expiring || null;
  let expiryInlineHtml = "";
  if (nextExp && nextExp.units > 0) {
    const expTone =
      nextExp.days_until_expiry <= 7
        ? "expiry-danger"
        : nextExp.days_until_expiry <= 14
        ? "expiry-warn"
        : "expiry-normal";
    const shortDate = nextExp.expires_at.slice(5); // MM-DD
    const srcWord = nextExp.source === "recorded" ? "实录" : "90天推算";
    const tip = `该批次于 ${nextExp.granted_at} 发放，90 天后（${nextExp.expires_at}）过期；Colab 按先进先出（FIFO）优先消耗较早批次（${srcWord}）`;
    expiryInlineHtml = `
      <span class="expiry-inline ${expTone}" title="${escapeHtml(tip)}">
        最近过期 ${nextExp.units.toFixed(2)} CU · ${escapeHtml(shortDate)} (${nextExp.days_until_expiry}天后${nextExp.source === "estimated" ? "·推算" : ""})
      </span>
    `;
  } else if (balance !== null && balance > 0) {
    expiryInlineHtml = `<button id="btn-inline-set-billing" class="expiry-inline expiry-link">设置发放日以估算过期</button>`;
  }

  return `
    <section class="card">
      <div class="card-head">
        <div class="account-chip">
          <span class="avatar">${escapeHtml(avatarLetter)}</span>
          <div>
            <div class="card-title">算力配额概览</div>
            <div class="tiny-label">${escapeHtml(email)}</div>
          </div>
        </div>
        <span class="tiny-label">${pollIntervalSeconds > 0 ? `自动 ${pollIntervalSeconds}s` : "手动刷新"}</span>
      </div>

      ${cloud.error ? `<div class="inline-error">${escapeHtml(cloud.error)}</div>` : ""}

      <div class="kpi-grid kpi-grid-hero">
        <div class="kpi kpi-balance-hero">
          <div class="kpi-label-row">
            <span class="kpi-label">可用余额</span>
            <span class="kpi-sub">${est !== null && est !== undefined ? `按当前速率约可用 ${est} 小时` : "无持续扣费 · 90 天有效期"}</span>
          </div>
          <div class="kpi-balance-main">
            <div class="kpi-value ${balanceTone}">
              ${balance !== null ? `${balance.toFixed(2)}<span class="kpi-unit"> CU</span>` : "--"}
            </div>
            ${expiryInlineHtml}
          </div>
          <div class="progress-track" aria-hidden="true">
            <div class="progress-fill ${balanceTone}" style="width: ${balancePct.toFixed(1)}%"></div>
          </div>
        </div>

        <div class="kpi ${rate && rate > 0 ? "kpi-burning" : ""}">
          <div class="kpi-label">消耗速率</div>
          <div class="kpi-value ${rateTone}">
            ${rate !== null ? `${rate.toFixed(2)}<span class="kpi-unit"> /hr</span>` : "--"}
          </div>
          <div class="kpi-sub">${rate && rate > 0 ? "闲置期间也会按时计费" : "零消耗待机"}</div>
        </div>

        <div class="kpi">
          <div class="kpi-label">活跃实例</div>
          <div class="kpi-value">${count}</div>
          <div class="kpi-sub">${escapeHtml(activeHwSummary)}</div>
        </div>
      </div>

      ${renderRenewalBar(snap)}
      ${pricingSection}
    </section>

    <section class="card">
      <div class="card-head">
        <div class="item-top">
          <span class="card-title">云端服务器</span>
          <span class="count-badge">${cloud.assignments.length}</span>
        </div>
        <button id="btn-toggle-create" class="btn btn-primary btn-sm" ${creatingRuntime ? "disabled" : ""}>
          ${showCreateForm ? "收起配置" : `${ICONS.plus}<span>新建服务器</span>`}
        </button>
      </div>
      ${createFormHtml}
      ${runtimesHtml}
    </section>
  `;
}

function renderConsoleOutput(): string {
  if (lastExecError) {
    return `<div class="inline-error">${escapeHtml(lastExecError)}</div>`;
  }
  if (!lastExecResult) {
    return `
      <div class="terminal-empty">
        运行结果、标准输出与 Matplotlib 图表将显示在这里。同一会话内的变量与导入会持续保留。
      </div>
    `;
  }

  const r = lastExecResult;
  const combined = buildCombinedOutput(r);

  const imgsHtml =
    r.image_previews && r.image_previews.length > 0
      ? `<div class="output-images">${r.image_previews
          .map(
            (im) =>
              `<img class="output-img" src="data:${escapeHtml(im.mime)};base64,${escapeHtml(im.data)}" alt="plot output" />`
          )
          .join("")}</div>`
      : "";

  return `
    <div class="console-output">
      <div class="console-output-head">
        <div class="item-top">
          <span class="pill ${r.ok ? "pill-ok" : "pill-danger"}">${r.ok ? "执行成功" : "执行出错"}</span>
          <span class="hw-badge ${hardwareBadgeClass(r.hardware)}">${escapeHtml(r.hardware)}</span>
          <span class="tiny-label">${escapeHtml(r.session)} · ${r.elapsed_seconds ?? 0}s</span>
          ${r.auto_created ? `<span class="tag">已自动建机</span>` : ""}
        </div>
        <div class="controls">
          <button id="btn-copy-output" class="link-btn">${copiedKey === "console_out" ? "已复制" : "复制"}</button>
          <button id="btn-clear-output" class="link-btn">清空</button>
        </div>
      </div>
      <pre class="console-pre">${escapeHtml(combined)}</pre>
      ${imgsHtml}
    </div>
  `;
}

function renderConsoleTab(snap: Snapshot): string {
  const assignments = snap.cloud.assignments || [];
  const hwOpts = buildHardwareOptions(snap);

  const targetOptions: string[] = [];
  if (assignments.length > 0) {
    targetOptions.push(
      `<optgroup label="复用运行中的服务器">${assignments
        .map((a) => {
          const val = `session:${a.name || a.endpoint}`;
          const vram = a.specs?.gpu_vram_total_gb
            ? ` · ${a.specs.gpu_vram_total_gb}G VRAM`
            : "";
          const label = `${a.name || a.endpoint} (${a.hardware}${vram})`;
          return `<option value="${escapeHtml(val)}" ${consoleTarget === val ? "selected" : ""}>${escapeHtml(label)}</option>`;
        })
        .join("")}</optgroup>`
    );
  }
  targetOptions.push(
    `<optgroup label="无匹配实例时自动新建">${hwOpts
      .map((o) => {
        const val = `auto:${o.value}`;
        const ref = getHardwareRef(snap, o.value);
        return `<option value="${escapeHtml(val)}" ${consoleTarget === val ? "selected" : ""}>自动新建 ${escapeHtml(o.label)} (${escapeHtml(ref.vram)})</option>`;
      })
      .join("")}</optgroup>`
  );

  const isAutoTarget = consoleTarget.startsWith("auto:");

  return `
    <section class="card console-card">
      <div class="console-target-bar">
        <div class="console-target-left">
          <span class="tiny-label">执行目标</span>
          <select id="console-target-select" class="select-input select-grow" ${consoleRunning ? "disabled" : ""}>
            ${targetOptions.join("")}
          </select>
        </div>
        <span class="pill ${isAutoTarget ? "pill-warn" : "pill-ok"}">
          ${isAutoTarget ? "将自动建机" : "直连复用"}
        </span>
      </div>

      <div class="preset-row">
        <span class="tiny-label">快捷片段</span>
        <button class="preset-chip" data-preset="gpu">GPU (nvidia-smi)</button>
        <button class="preset-chip" data-preset="env">PyTorch / CUDA</button>
        <button class="preset-chip" data-preset="ls">列 /content</button>
        <button class="preset-chip" data-preset="sys">磁盘 / 内存</button>
      </div>

      <div class="editor-box">
        <div class="editor-bar">
          <span class="tiny-label">Python / IPython (!shell, %%bash)</span>
          <span class="tiny-label">Ctrl+Enter 运行</span>
        </div>
        <textarea
          id="console-code-input"
          class="console-textarea"
          rows="6"
          spellcheck="false"
          placeholder="输入 Python 代码或 !nvidia-smi..."
        >${escapeHtml(consoleCode)}</textarea>
      </div>

      <div class="create-row create-footer">
        <button id="btn-clear-code" class="btn btn-ghost btn-sm" ${consoleRunning ? "disabled" : ""}>清空代码</button>
        <button id="btn-run-console" class="btn btn-primary btn-sm" ${consoleRunning ? "disabled" : ""}>
          ${consoleRunning ? "正在云端执行..." : `${ICONS.play}<span>运行代码</span>`}
        </button>
      </div>

      ${renderConsoleOutput()}
    </section>
  `;
}

function renderSettingsPanel(snap: Snapshot): string {
  const hwOpts = buildHardwareOptions(snap);
  const upd = snap.update;
  const dayOpts = [
    `<option value="0" ${settingsBillingDayDraft === 0 ? "selected" : ""}>自动检测（下次到账记录）</option>`,
    ...Array.from({ length: 31 }, (_, i) => i + 1).map(
      (d) =>
        `<option value="${d}" ${settingsBillingDayDraft === d ? "selected" : ""}>每月 ${d} 日</option>`
    ),
  ].join("");

  const grantPresets = [100, 200, 500];
  if (!grantPresets.includes(settingsMonthlyGrantDraft)) {
    grantPresets.push(settingsMonthlyGrantDraft);
  }
  grantPresets.sort((a, b) => a - b);

  const pollOptions = [
    { val: 15, label: "每 15 秒" },
    { val: 30, label: "每 30 秒" },
    { val: 60, label: "每 60 秒" },
    { val: 0, label: "关闭（仅手动）" },
  ];

  const updateStatusHtml = upd?.has_update
    ? `<span class="pill pill-warn">有新版本 v${escapeHtml(upd.latest_version)}</span>`
    : upd?.latest_version
    ? `<span class="pill pill-ok">已是最新</span>`
    : `<span class="tiny-label">尚未检查</span>`;

  return `
    <section class="card settings-card">
      <div class="card-head">
        <div class="item-top">
          ${ICONS.gear}
          <span class="card-title">插件设置</span>
        </div>
        <button id="btn-close-settings" class="btn btn-ghost btn-sm">返回面板</button>
      </div>

      <div class="settings-group">
        <div class="settings-group-title">刷新与默认机型</div>
        <div class="settings-grid">
          <div class="field-col">
            <label class="field-label" for="set-poll-select">自动刷新间隔</label>
            <select id="set-poll-select" class="select-input" ${savingSettings ? "disabled" : ""}>
              ${pollOptions
                .map(
                  (p) =>
                    `<option value="${p.val}" ${settingsPollDraft === p.val ? "selected" : ""}>${escapeHtml(p.label)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field-col">
            <label class="field-label" for="set-hw-select">默认新建机型</label>
            <select id="set-hw-select" class="select-input" ${savingSettings ? "disabled" : ""}>
              ${hwOpts
                .map(
                  (o) =>
                    `<option value="${escapeHtml(o.value)}" ${settingsDefaultHwDraft === o.value ? "selected" : ""}>${escapeHtml(o.label)}</option>`
                )
                .join("")}
            </select>
          </div>
        </div>
      </div>

      <div class="settings-group">
        <div class="settings-group-title">计算单元发放周期（用于 90 天过期推算）</div>
        <div class="settings-grid">
          <div class="field-col">
            <label class="field-label" for="set-billing-day">每月发放日</label>
            <select id="set-billing-day" class="select-input" ${savingSettings ? "disabled" : ""}>
              ${dayOpts}
            </select>
          </div>
          <div class="field-col">
            <label class="field-label" for="set-monthly-grant">每月发放额度</label>
            <select id="set-monthly-grant" class="select-input" ${savingSettings ? "disabled" : ""}>
              ${grantPresets
                .map(
                  (u) =>
                    `<option value="${u}" ${settingsMonthlyGrantDraft === u ? "selected" : ""}>+${u} CU / 月</option>`
                )
                .join("")}
            </select>
          </div>
        </div>
      </div>

      <div class="settings-group">
        <div class="settings-group-title">远端费率源（高级）</div>
        <input
          id="set-pricing-url"
          class="code-input"
          type="text"
          placeholder="留空使用默认 GitHub 源；填 off 禁用远端同步；或填自定义 JSON 镜像链接"
          value="${escapeHtml(settingsPricingUrlDraft)}"
          ${savingSettings ? "disabled" : ""}
        />
      </div>

      <div class="settings-group">
        <div class="card-head">
          <div class="item-top">
            <span class="settings-group-title">版本与更新</span>
            <span class="tag">v${escapeHtml(upd?.current_version || "0.4.0")}</span>
            ${updateStatusHtml}
          </div>
          <button id="btn-check-update" class="btn btn-secondary btn-sm" ${checkingUpdate ? "disabled" : ""}>
            ${checkingUpdate ? "检查中..." : "立即检查更新"}
          </button>
        </div>
        <label class="checkbox-label">
          <input id="set-auto-update" type="checkbox" ${settingsAutoUpdateDraft ? "checked" : ""} ${savingSettings ? "disabled" : ""} />
          <span>后台自动检查插件更新（每 12 小时，有新版本时在右下角提示）</span>
        </label>
        ${
          upd?.has_update
            ? `<div class="tiny-label">最新版本 <strong>v${escapeHtml(upd.latest_version)}</strong> 已发布 · <button id="btn-settings-open-release" class="link-btn">前往 GitHub 查看</button></div>`
            : upd?.checked_at
            ? `<div class="tiny-label">上次检查：${escapeHtml(formatLocalTime(upd.checked_at))}</div>`
            : ""
        }
      </div>

      ${
        snap.cloud.authenticated
          ? `
        <div class="settings-group settings-danger-group">
          <div class="settings-group-title">账号与本地缓存</div>
          <div class="create-row create-footer">
            <button id="btn-reset-observed" class="btn btn-ghost btn-sm" ${savingSettings ? "disabled" : ""}>
              重置实测费率缓存
            </button>
            ${
              confirmingSignOut
                ? `
                  <div class="controls">
                    <button id="btn-confirm-sign-out" class="btn btn-danger btn-sm">确认退出授权</button>
                    <button id="btn-cancel-sign-out" class="btn btn-ghost btn-sm">取消</button>
                  </div>
                `
                : `<button id="btn-ask-sign-out" class="btn btn-outline-danger btn-sm">退出 Google 授权</button>`
            }
          </div>
        </div>
      `
          : ""
      }

      <div class="create-row create-footer">
        <button id="btn-cancel-settings" class="btn btn-ghost btn-sm" ${savingSettings ? "disabled" : ""}>取消</button>
        <button id="btn-save-settings" class="btn btn-primary btn-sm" ${savingSettings ? "disabled" : ""}>
          ${savingSettings ? "保存中..." : "保存设置"}
        </button>
      </div>
    </section>
  `;
}

function renderUpdatePopup(snap: Snapshot | null): string {
  const upd = snap?.update;
  if (!upd || !upd.has_update || upd.dismissed || !upd.latest_version) {
    return "";
  }
  const latest = upd.latest_version;
  return `
    <aside class="update-popup" role="status" aria-live="polite">
      <div class="update-popup-head">
        <div class="item-top">
          <span class="update-badge">${ICONS.sparkle} 发现新版本</span>
          <strong class="update-ver">v${escapeHtml(latest)}</strong>
        </div>
        <button
          id="btn-popup-close"
          class="icon-inline-btn"
          data-dismiss-ver="${escapeHtml(latest)}"
          title="忽略此版本更新提醒"
          ${dismissingUpdate ? "disabled" : ""}
        >
          ${ICONS.close}
        </button>
      </div>
      <div class="update-popup-body">
        当前版本 <code>v${escapeHtml(upd.current_version)}</code> → 最新 <code>v${escapeHtml(latest)}</code>${
          upd.release_title && !upd.release_title.includes(latest)
            ? ` · ${escapeHtml(upd.release_title)}`
            : ""
        }
      </div>
      <div class="update-popup-actions">
        <button id="btn-popup-open" class="btn btn-primary btn-sm" data-release-url="${escapeHtml(upd.release_url)}">
          ${ICONS.external}<span>前往更新</span>
        </button>
        <button id="btn-popup-copy-cmd" class="btn btn-secondary btn-sm">
          ${copiedKey === "update_cmd" ? "已复制命令 ✓" : "复制更新命令"}
        </button>
        <button id="btn-popup-dismiss" class="link-btn" data-dismiss-ver="${escapeHtml(latest)}" ${dismissingUpdate ? "disabled" : ""}>
          忽略
        </button>
      </div>
    </aside>
  `;
}

function render() {
  const root = document.getElementById("app");
  if (!root) return;

  const snap = currentSnapshot;
  const auth = Boolean(snap?.cloud.authenticated);
  const rate = snap?.cloud.usage?.rate_hourly ?? 0;
  const activeCount = snap?.cloud.assignments.length ?? 0;
  const hasVisibleUpdate = Boolean(snap?.update?.has_update && !snap?.update?.dismissed);

  let headerStatusHtml = `<span class="pill pill-muted">连接中...</span>`;
  if (snap) {
    if (!auth) {
      headerStatusHtml = `<span class="pill pill-warn">未授权</span>`;
    } else if (rate > 0 || activeCount > 0) {
      headerStatusHtml = `<span class="pill pill-warn"><span class="pulse-dot pulse-warn"></span>${activeCount} 台运行 · ${rate.toFixed(2)}/hr</span>`;
    } else {
      headerStatusHtml = `<span class="pill pill-ok"><span class="pulse-dot pulse-ok"></span>直连就绪</span>`;
    }
  }

  const tabsHtml =
    auth && !showSettings
      ? `
      <nav class="tab-bar" role="tablist">
        <button
          id="tab-overview"
          role="tab"
          aria-selected="${activeTab === "overview"}"
          class="tab-btn ${activeTab === "overview" ? "tab-active" : ""}"
        >
          ${ICONS.server}
          <span>监控与实例</span>
          ${activeCount > 0 ? `<span class="tab-badge">${activeCount}</span>` : ""}
        </button>
        <button
          id="tab-console"
          role="tab"
          aria-selected="${activeTab === "console"}"
          class="tab-btn ${activeTab === "console" ? "tab-active" : ""}"
        >
          ${ICONS.terminal}
          <span>直连控制台</span>
          ${consoleRunning ? `<span class="pulse-dot pulse-warn"></span>` : ""}
        </button>
      </nav>
    `
      : "";

  let bodyHtml = `<div class="card"><div class="empty-desc">正在读取 Google Colab 云端状态...</div></div>`;
  if (snap) {
    if (showSettings) {
      bodyHtml = renderSettingsPanel(snap);
    } else if (!auth) {
      bodyHtml = renderOnboarding();
    } else if (activeTab === "console") {
      bodyHtml = renderConsoleTab(snap);
    } else {
      bodyHtml = renderOverviewTab(snap);
    }
  }

  root.innerHTML = `
    <div class="shell">
      <header class="topbar">
        <div class="brand">
          ${ICONS.logo}
          <div>
            <div class="brand-row">
              <span class="brand-title">Colab Monitor</span>
              ${headerStatusHtml}
            </div>
            <div class="brand-sub">同步于 <span id="sync-time-label">${formatLocalTime(snap?.updated_at)}</span></div>
          </div>
        </div>
        <div class="controls">
          <button id="btn-refresh" class="btn btn-secondary btn-sm ${isRefreshing ? "is-spinning" : ""}" ${isRefreshing ? "disabled" : ""} title="立即刷新">
            ${ICONS.refresh}
          </button>
          <button id="btn-settings" class="btn btn-secondary btn-sm btn-icon-rel ${showSettings ? "btn-settings-active" : ""}" title="插件设置与更新检查">
            ${ICONS.gear}
            ${hasVisibleUpdate ? `<span class="update-dot" aria-label="有新版本"></span>` : ""}
          </button>
        </div>
      </header>

      ${tabsHtml}

      ${
        toastMessage
          ? `<div class="toast toast-${toastType}">${escapeHtml(toastMessage)}</div>`
          : ""
      }

      ${bodyHtml}
    </div>
    ${renderUpdatePopup(snap)}
  `;

  bindEvents();
}

function bindEvents() {
  const root = document.getElementById("app");
  if (!root) return;

  document.getElementById("btn-refresh")?.addEventListener("click", () => {
    void refreshNow(false);
  });
  document.getElementById("btn-settings")?.addEventListener("click", () => {
    if (showSettings) {
      showSettings = false;
      render();
    } else {
      openSettingsDrawer();
    }
  });
  document.getElementById("btn-close-settings")?.addEventListener("click", () => {
    showSettings = false;
    render();
  });
  document.getElementById("btn-cancel-settings")?.addEventListener("click", () => {
    showSettings = false;
    render();
  });
  document.getElementById("btn-save-settings")?.addEventListener("click", () => {
    void handleSaveSettings(false);
  });
  document.getElementById("btn-reset-observed")?.addEventListener("click", () => {
    void handleSaveSettings(true);
  });
  document.getElementById("btn-check-update")?.addEventListener("click", () => {
    void handleCheckUpdate();
  });
  document.getElementById("btn-settings-open-release")?.addEventListener("click", () => {
    const url = currentSnapshot?.update?.release_url;
    if (url) void app.openLink({ url });
  });
  document.getElementById("set-poll-select")?.addEventListener("change", (e) => {
    settingsPollDraft = Number((e.target as HTMLSelectElement).value);
  });
  document.getElementById("set-hw-select")?.addEventListener("change", (e) => {
    settingsDefaultHwDraft = (e.target as HTMLSelectElement).value;
  });
  document.getElementById("set-billing-day")?.addEventListener("change", (e) => {
    settingsBillingDayDraft = Number((e.target as HTMLSelectElement).value);
  });
  document.getElementById("set-monthly-grant")?.addEventListener("change", (e) => {
    settingsMonthlyGrantDraft = Number((e.target as HTMLSelectElement).value);
  });
  document.getElementById("set-pricing-url")?.addEventListener("input", (e) => {
    settingsPricingUrlDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("set-auto-update")?.addEventListener("change", (e) => {
    settingsAutoUpdateDraft = (e.target as HTMLInputElement).checked;
  });
  document.getElementById("btn-ask-sign-out")?.addEventListener("click", () => {
    confirmingSignOut = true;
    render();
  });
  document.getElementById("btn-cancel-sign-out")?.addEventListener("click", () => {
    confirmingSignOut = false;
    render();
  });
  document.getElementById("btn-confirm-sign-out")?.addEventListener("click", () => {
    confirmingSignOut = false;
    showSettings = false;
    void handleSignOut();
  });

  // Update popup events
  document.getElementById("btn-popup-open")?.addEventListener("click", (e) => {
    const url = (e.currentTarget as HTMLButtonElement).dataset.releaseUrl;
    if (url) void app.openLink({ url });
  });
  document.getElementById("btn-popup-copy-cmd")?.addEventListener("click", () => {
    void copyText(
      "git -C ~/.gemini/config/plugins/colab-monitor pull",
      "update_cmd"
    );
  });
  document.querySelectorAll<HTMLButtonElement>("[data-dismiss-ver]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ver = btn.dataset.dismissVer;
      if (ver) void handleDismissUpdate(ver);
    });
  });

  document.getElementById("btn-refresh-pricing")?.addEventListener("click", () => {
    void refreshPricingNow();
  });

  document.getElementById("tab-overview")?.addEventListener("click", () => {
    if (activeTab !== "overview") {
      activeTab = "overview";
      render();
    }
  });
  document.getElementById("tab-console")?.addEventListener("click", () => {
    if (activeTab !== "console") {
      activeTab = "console";
      render();
    }
  });
  document.getElementById("btn-goto-console")?.addEventListener("click", () => {
    activeTab = "console";
    render();
  });

  document.getElementById("btn-begin-auth")?.addEventListener("click", () => {
    void handleBeginAuth();
  });
  document.getElementById("btn-reopen-auth")?.addEventListener("click", () => {
    if (authUrl) void app.openLink({ url: authUrl });
  });
  document.getElementById("btn-copy-auth-url")?.addEventListener("click", () => {
    if (authUrl) void copyText(authUrl, "auth_url");
  });
  document.getElementById("btn-complete-auth")?.addEventListener("click", () => {
    void handleCompleteAuth();
  });
  document.getElementById("auth-code-input")?.addEventListener("keydown", (e) => {
    if ((e as KeyboardEvent).key === "Enter") {
      void handleCompleteAuth();
    }
  });
  document.getElementById("btn-sign-out")?.addEventListener("click", () => {
    void handleSignOut();
  });

  document.getElementById("btn-toggle-create")?.addEventListener("click", () => {
    showCreateForm = !showCreateForm;
    render();
  });
  document.getElementById("btn-cancel-create")?.addEventListener("click", () => {
    showCreateForm = false;
    render();
  });
  document.getElementById("btn-submit-create")?.addEventListener("click", () => {
    void handleCreateRuntime();
  });
  document.getElementById("btn-toggle-advanced")?.addEventListener("click", () => {
    showAdvancedCreate = !showAdvancedCreate;
    render();
  });

  document.getElementById("create-name-input")?.addEventListener("input", (e) => {
    createNameDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-hm-check")?.addEventListener("change", (e) => {
    createHighMemDraft = (e.target as HTMLInputElement).checked;
    render();
  });
  document.getElementById("create-init-check")?.addEventListener("change", (e) => {
    createInitKernelDraft = (e.target as HTMLInputElement).checked;
  });
  document.getElementById("create-workdir-input")?.addEventListener("input", (e) => {
    createWorkDirDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-pkgs-input")?.addEventListener("input", (e) => {
    createPackagesDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-env-input")?.addEventListener("input", (e) => {
    createEnvDraft = (e.target as HTMLTextAreaElement).value;
  });
  document.getElementById("create-startup-input")?.addEventListener("input", (e) => {
    createStartupCodeDraft = (e.target as HTMLTextAreaElement).value;
  });

  root.querySelectorAll<HTMLButtonElement>("[data-pick-hw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const hw = btn.dataset.pickHw;
      if (hw) {
        createHwDraft = hw;
        const ref = getHardwareRef(currentSnapshot, hw);
        if (!ref.supports_high_mem) createHighMemDraft = false;
        render();
      }
    });
  });

  // Empty-state hardware buttons open the config drawer pre-selected (never instant-create!)
  root.querySelectorAll<HTMLButtonElement>("[data-open-create-hw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const hw = btn.dataset.openCreateHw;
      if (hw) {
        createHwDraft = hw;
        const ref = getHardwareRef(currentSnapshot, hw);
        if (!ref.supports_high_mem) createHighMemDraft = false;
        showCreateForm = true;
        render();
        document.getElementById("create-name-input")?.focus();
      }
    });
  });

  document.getElementById("btn-open-billing")?.addEventListener("click", () => {
    void app.openLink({
      url: "https://pay.google.com/gp/w/u/0/home/subscriptionsandservices",
    });
  });
  document.getElementById("btn-edit-billing")?.addEventListener("click", () => {
    showBillingEditor = true;
    render();
  });
  document.getElementById("btn-inline-set-billing")?.addEventListener("click", () => {
    showBillingEditor = true;
    render();
  });
  document.getElementById("btn-cancel-billing")?.addEventListener("click", () => {
    showBillingEditor = false;
    render();
  });
  document.getElementById("btn-save-billing")?.addEventListener("click", () => {
    const sel = document.getElementById(
      "billing-day-select"
    ) as HTMLSelectElement | null;
    const grantSel = document.getElementById(
      "billing-grant-select"
    ) as HTMLSelectElement | null;
    const val = Number(sel?.value || 0);
    const grantVal = Number(grantSel?.value || 0);
    if (val >= 1 && val <= 31) void handleSaveBillingDay(val, grantVal);
  });
  document.getElementById("btn-clear-billing")?.addEventListener("click", () => {
    void handleSaveBillingDay(0);
  });

  document.getElementById("console-target-select")?.addEventListener("change", (e) => {
    consoleTarget = (e.target as HTMLSelectElement).value;
    render();
  });
  document.getElementById("console-code-input")?.addEventListener("input", (e) => {
    consoleCode = (e.target as HTMLTextAreaElement).value;
  });
  document.getElementById("console-code-input")?.addEventListener("keydown", (e) => {
    const ke = e as KeyboardEvent;
    if ((ke.ctrlKey || ke.metaKey) && ke.key === "Enter") {
      ke.preventDefault();
      void handleRunConsoleCode();
    }
  });
  document.getElementById("btn-clear-code")?.addEventListener("click", () => {
    consoleCode = "";
    render();
    document.getElementById("console-code-input")?.focus();
  });
  document.getElementById("btn-run-console")?.addEventListener("click", () => {
    void handleRunConsoleCode();
  });
  document.getElementById("btn-clear-output")?.addEventListener("click", () => {
    lastExecResult = null;
    lastExecError = null;
    render();
  });
  document.getElementById("btn-copy-output")?.addEventListener("click", () => {
    if (lastExecResult) {
      void copyText(buildCombinedOutput(lastExecResult), "console_out");
    }
  });

  root.querySelectorAll<HTMLButtonElement>("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.preset;
      if (kind === "gpu") {
        consoleCode = "!nvidia-smi";
      } else if (kind === "env") {
        consoleCode =
          "import sys, platform\nprint('Python:', sys.version.split()[0], '| OS:', platform.platform())\ntry:\n    import torch\n    print('PyTorch:', torch.__version__, '| CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')\nexcept ImportError:\n    print('PyTorch not installed')";
      } else if (kind === "ls") {
        consoleCode = "!ls -lah /content";
      } else if (kind === "sys") {
        consoleCode = "!df -h /content && echo '---' && free -h";
      }
      render();
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-copy-ep]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ep = btn.dataset.copyEp;
      if (ep) void copyText(ep, ep);
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-inspect-runtime]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.inspectRuntime;
      if (key) void handleInspectRuntime(key);
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-use-console]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.useConsole;
      if (key) {
        consoleTarget = `session:${key}`;
        activeTab = "console";
        render();
        document.getElementById("console-code-input")?.focus();
      }
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-restart-kernel]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.restartKernel;
      if (key) void handleRestartKernel(key);
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-open-web]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const url = btn.dataset.openWeb;
      if (url) void app.openLink({ url });
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-ask-stop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      confirmingStopEndpoint = btn.dataset.askStop || null;
      render();
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-cancel-stop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      confirmingStopEndpoint = null;
      render();
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-confirm-stop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ep = btn.dataset.confirmStop;
      if (ep) void handleStopAssignment(ep);
    });
  });
}

// Register handlers BEFORE connecting so no notification is missed.
app.ontoolinput = () => {
  render();
};

app.ontoolresult = (result) => {
  applySnapshotFromResult(result);
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init() {
  render();
  await app.connect();
  const ctx = app.getHostContext();
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  syncPolling();
}

void init();
