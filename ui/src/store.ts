import { FALLBACK_CATALOG } from "./constants.js";
import type {
  AppState,
  ExecResult,
  HardwareOption,
  HardwareSpecRef,
  Snapshot,
} from "./types.js";

export const state: AppState = {
  currentSnapshot: null,
  activeTab: "overview",
  isRefreshing: false,
  isRefreshingPricing: false,
  pollIntervalSeconds: 15,
  pollTimer: null,
  prefsInitialized: false,

  showSettings: false,
  savingSettings: false,
  checkingUpdate: false,
  dismissingUpdate: false,
  confirmingSignOut: false,
  settingsPollDraft: 15,
  settingsDefaultHwDraft: "CPU",
  settingsAutoUpdateDraft: true,
  settingsBillingDayDraft: 0,
  settingsMonthlyGrantDraft: 200,
  settingsPricingUrlDraft: "",
  settingsIdleAlertDraft: 20,
  settingsLowBalanceDraft: 20,
  settingsHistoryLimitDraft: 10,

  authUrl: null,
  authBusy: false,
  authError: null,

  showAccountDrawer: false,
  showAddAccountForm: false,
  addAccountLabelDraft: "",
  addAccountCodeDraft: "",
  switchingAccountId: null,
  renamingAccountId: null,
  renameAccountDraft: "",
  confirmingRemoveAccountId: null,
  removingAccountId: null,

  toastMessage: null,
  toastType: "info",
  toastTimer: null,

  confirmingStopEndpoint: null,
  stoppingEndpoint: null,
  restartingEndpoint: null,
  probingEndpoint: null,
  driveMountBusyEndpoint: null,
  driveMountJobs: {},
  copiedKey: null,
  copyTimer: null,

  showCreateForm: false,
  showAdvancedCreate: false,
  creatingRuntime: false,
  createNameDraft: "",
  createHwDraft: "CPU",
  createHighMemDraft: false,
  createInitKernelDraft: true,
  createWorkDirDraft: "/content",
  createPackagesDraft: "",
  createEnvDraft: "",
  createStartupCodeDraft: "",

  showBillingEditor: false,
  savingBillingDay: false,

  consoleTarget: "auto:CPU",
  consoleCode:
    "import platform, os\nprint('Host:', platform.node(), '| CWD:', os.getcwd())",
  consoleRunning: false,
  consoleJobId: null,
  consoleJobStatus: "idle",
  consoleJobElapsed: 0,
  consoleInterrupting: false,
  consolePollTimer: null,
  lastExecResult: null,
  lastExecError: null,
  showConsoleHistory: true,
  consolePinBottom: true,
  consoleScrollTop: null,

  showFileBrowser: false,
  filesPath: "/content",
  filesSession: null,
  filesEntries: [],
  filesLoading: false,
  filesError: null,
  filesUploading: false,
  filesDownloadingPath: null,
  filesShowPathUpload: false,
  filesLocalUploadDraft: "",
  filesDownloadDirDraft: "",
  filesLastDownloaded: null,
  confirmingDeleteFile: null,
  deletingFile: null,
};

export function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function isUserTyping(): boolean {
  const el = document.activeElement;
  if (!el) return false;
  const tag = el.tagName.toUpperCase();
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

export function formatLocalTime(iso: string | undefined | null): string {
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

export function formatTtl(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "即将刷新";
  const mins = Math.floor(sec / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return rem > 0 ? `${hrs}h ${rem}m` : `${hrs}h`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function getUpdateCommand(): string {
  const ua = (navigator.userAgent || "").toLowerCase();
  const plat = (
    ((navigator as unknown as { userAgentData?: { platform?: string } }).userAgentData?.platform) ||
    navigator.platform ||
    ""
  ).toLowerCase();
  const isWin = plat.includes("win") || ua.includes("windows");
  if (isWin) {
    return 'git -C "$HOME\\.gemini\\config\\plugins\\colab-monitor" pull';
  }
  return "git -C ~/.gemini/config/plugins/colab-monitor pull";
}

export function getHardwareRef(snap: Snapshot | null, hw: string): HardwareSpecRef {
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

export function hardwareTier(hw: string): "cpu" | "t4" | "mid" | "high" | "tpu" {
  const upper = (hw || "CPU").toUpperCase();
  if (upper === "CPU" || upper === "NONE") return "cpu";
  if (upper.includes("A100") || upper.includes("H100")) return "high";
  if (upper.includes("L4") || upper.includes("G4")) return "mid";
  if (upper.includes("V5") || upper.includes("V6") || upper.includes("TPU")) {
    return "tpu";
  }
  return "t4";
}

export function hardwareBadgeClass(hw: string): string {
  const tier = hardwareTier(hw);
  if (tier === "cpu") return "badge-cpu";
  if (tier === "high") return "badge-high-gpu";
  if (tier === "mid") return "badge-mid-gpu";
  if (tier === "tpu") return "badge-tpu";
  return "badge-t4";
}

export function hardwareAccentClass(hw: string): string {
  return `accent-${hardwareTier(hw)}`;
}

export function pctTone(pct: number): string {
  if (pct >= 88) return "tone-danger";
  if (pct >= 68) return "tone-warn";
  return "tone-ok";
}

export function formatModelRate(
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

export function buildHardwareOptions(snap: Snapshot): HardwareOption[] {
  const opts: HardwareOption[] = [{ value: "CPU", label: "CPU", group: "cpu" }];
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

export function buildCombinedOutput(r: ExecResult): string {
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

export function parseEnvDraft(
  raw: string
): { env: Record<string, string> | null; error?: string } {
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

export function parsePackagesDraft(raw: string): string[] | null {
  const parts = raw
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
  return parts.length > 0 ? parts : null;
}
