import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

import { ICONS } from "./constants.js";
import {
  buildCombinedOutput,
  escapeHtml,
  formatLocalTime,
  getHardwareRef,
  getUpdateCommand,
  isUserTyping,
  parseEnvDraft,
  parsePackagesDraft,
  state,
} from "./store.js";
import type { ExecResult, Snapshot } from "./types.js";
import {
  renderAccountDrawer,
  renderAccountTrigger,
  renderOtherAccountsBurnBanner,
} from "./views/accounts.js";
import { renderConsoleTab } from "./views/console.js";
import { renderOnboarding } from "./views/onboarding.js";
import { renderOverviewTab } from "./views/overview.js";
import { renderSettingsPanel, renderUpdatePopup } from "./views/settings.js";

const app = new App({ name: "Colab Monitor", version: "0.8.2" }, {});

function renderToast() {
  const host = document.getElementById("toast-root");
  if (!host) return;
  if (!state.toastMessage) {
    host.innerHTML = "";
    return;
  }
  const role = state.toastType === "error" ? "alert" : "status";
  host.innerHTML = `
    <div class="toast toast-${state.toastType}" role="${role}">
      <span class="toast-text">${escapeHtml(state.toastMessage)}</span>
      <button type="button" id="btn-close-toast" class="toast-close" title="关闭提示" aria-label="关闭提示">${ICONS.close}</button>
    </div>
  `;
  document.getElementById("btn-close-toast")?.addEventListener("click", () => {
    dismissToast();
  });
}

function dismissToast() {
  if (state.toastTimer !== null) {
    window.clearTimeout(state.toastTimer);
    state.toastTimer = null;
  }
  state.toastMessage = null;
  renderToast();
}

function showToast(msg: string, type: "info" | "error" | "success" = "info") {
  state.toastMessage = msg;
  state.toastType = type;
  if (state.toastTimer !== null) {
    window.clearTimeout(state.toastTimer);
    state.toastTimer = null;
  }
  if (type !== "error") {
    state.toastTimer = window.setTimeout(() => {
      state.toastTimer = null;
      state.toastMessage = null;
      renderToast();
    }, 5000);
  }
  renderToast();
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
    state.copiedKey = key;
    if (state.copyTimer !== null) window.clearTimeout(state.copyTimer);
    state.copyTimer = window.setTimeout(() => {
      state.copiedKey = null;
      if (!isUserTyping()) render();
    }, 1800);
    render();
  } catch {
    showToast("复制失败，请手动选择复制", "error");
  }
}

function syncConsoleTarget(snap: Snapshot) {
  const assignments = snap.cloud.assignments || [];
  if (state.consoleTarget.startsWith("session:")) {
    const key = state.consoleTarget.slice("session:".length);
    const exists = assignments.some(
      (a) => (a.name || a.endpoint) === key || a.endpoint === key
    );
    if (!exists) {
      state.consoleTarget =
        assignments.length > 0
          ? `session:${assignments[0].name || assignments[0].endpoint}`
          : "auto:CPU";
    }
  } else if (state.consoleTarget.startsWith("auto:") && assignments.length > 0) {
    state.consoleTarget = `session:${assignments[0].name || assignments[0].endpoint}`;
  }
}

function syncPolling() {
  if (state.pollTimer !== null) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
  if (state.pollIntervalSeconds > 0) {
    state.pollTimer = window.setInterval(() => {
      void refreshNow(true);
    }, state.pollIntervalSeconds * 1000);
  }
}

function syncPreferencesFromSnapshot(snap: Snapshot) {
  const prefs = snap.preferences;
  if (!prefs) return;
  if (prefs.poll_interval_seconds !== state.pollIntervalSeconds) {
    state.pollIntervalSeconds = prefs.poll_interval_seconds;
    syncPolling();
  }
  if (!state.prefsInitialized) {
    state.prefsInitialized = true;
    state.createHwDraft = prefs.default_accelerator || "CPU";
    if (state.consoleTarget.startsWith("auto:")) {
      state.consoleTarget = `auto:${prefs.default_accelerator || "CPU"}`;
    }
  }
}

function openSettingsDrawer() {
  const snap = state.currentSnapshot;
  const prefs = snap?.preferences;
  const renewal = snap?.cloud.renewal;
  state.settingsPollDraft = prefs?.poll_interval_seconds ?? state.pollIntervalSeconds;
  state.settingsDefaultHwDraft = prefs?.default_accelerator || "CPU";
  state.settingsAutoUpdateDraft = prefs?.auto_check_updates ?? true;
  state.settingsBillingDayDraft = renewal?.billing_day ?? 0;
  state.settingsMonthlyGrantDraft = renewal?.monthly_grant_units ?? 200;
  state.settingsPricingUrlDraft = prefs?.pricing_url || "";
  state.settingsIdleAlertDraft = prefs?.idle_alert_minutes ?? 20;
  state.settingsLowBalanceDraft = prefs?.low_balance_threshold ?? 20;
  state.settingsHistoryLimitDraft = prefs?.console_history_limit ?? 10;
  state.confirmingSignOut = false;
  state.showSettings = true;
  render();
}

function shouldSkipSilentRender(): boolean {
  if (!state.currentSnapshot?.cloud.authenticated) return false;
  return (
    isUserTyping() ||
    state.showSettings ||
    state.showAccountDrawer ||
    state.activeTab === "console"
  );
}

function updateSyncTimeLabel() {
  const sub = document.getElementById("sync-time-label");
  if (sub && state.currentSnapshot) {
    sub.textContent = formatLocalTime(state.currentSnapshot.updated_at);
  }
}

function syncJumpBottomButtonUI() {
  const btn = document.getElementById("btn-jump-bottom");
  if (!btn) return;
  btn.hidden = state.consolePinBottom;
}

function applySnapshotFromResult(result: any, silent = false) {
  const sc = result?.structuredContent;
  const snap = sc?.snapshot || (sc?.cloud ? sc : null);
  if (!snap) return;

  state.currentSnapshot = snap as Snapshot;
  syncPreferencesFromSnapshot(state.currentSnapshot);
  if (state.currentSnapshot.notice) {
    showToast(state.currentSnapshot.notice, "success");
    state.currentSnapshot.notice = null;
  }
  if (state.currentSnapshot.cloud.authenticated && !state.showAddAccountForm) {
    state.authUrl = null;
    state.authError = null;
  }
  syncConsoleTarget(state.currentSnapshot);
  const liveEps = new Set(
    (state.currentSnapshot.cloud.assignments || []).map((a) => a.endpoint)
  );
  for (const ep of Object.keys(state.driveMountJobs)) {
    const matched = (state.currentSnapshot.cloud.assignments || []).find(
      (a) => a.endpoint === ep
    );
    if (!liveEps.has(ep) || matched?.drive_mounted || !matched?.drive_mount_job) {
      delete state.driveMountJobs[ep];
    } else if (matched?.drive_mount_job) {
      state.driveMountJobs[ep] = matched.drive_mount_job;
    }
  }
  for (const a of state.currentSnapshot.cloud.assignments || []) {
    if (a.drive_mount_job && !a.drive_mount_job.finished) {
      state.driveMountJobs[a.endpoint] = a.drive_mount_job;
    }
  }

  if (silent && shouldSkipSilentRender()) {
    updateSyncTimeLabel();
    return;
  }
  render();
}

async function refreshNow(silent = false) {
  if (state.isRefreshing) return;
  state.isRefreshing = true;
  if (!silent) render();
  try {
    const res = await app.callServerTool({
      name: "get_colab_status",
      arguments: silent ? {} : { all_accounts: true },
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
    state.isRefreshing = false;
    if (silent && shouldSkipSilentRender()) {
      updateSyncTimeLabel();
    } else {
      render();
    }
  }
}

async function handleSaveSettings(
  opts: { resetObserved?: boolean; clearHistory?: boolean } = {}
) {
  if (state.savingSettings) return;
  const { resetObserved = false, clearHistory = false } = opts;

  if (!resetObserved && !clearHistory) {
    if (
      !Number.isFinite(state.settingsMonthlyGrantDraft) ||
      state.settingsMonthlyGrantDraft < 1 ||
      state.settingsMonthlyGrantDraft > 100000
    ) {
      showToast("每月发放额度需为 1 ~ 100000 之间的正整数", "error");
      return;
    }
    if (
      !Number.isFinite(state.settingsIdleAlertDraft) ||
      state.settingsIdleAlertDraft < 0 ||
      state.settingsIdleAlertDraft > 1440
    ) {
      showToast("闲置预警时长需在 0 ~ 1440 分钟之间", "error");
      return;
    }
    if (
      !Number.isFinite(state.settingsLowBalanceDraft) ||
      state.settingsLowBalanceDraft < 0 ||
      state.settingsLowBalanceDraft > 100000
    ) {
      showToast("低余额预警阈值需在 0 ~ 100000 CU 之间", "error");
      return;
    }
    if (
      !Number.isFinite(state.settingsHistoryLimitDraft) ||
      state.settingsHistoryLimitDraft < 1 ||
      state.settingsHistoryLimitDraft > 50
    ) {
      showToast("控制台历史条数需在 1 ~ 50 之间", "error");
      return;
    }
  }

  state.savingSettings = true;
  render();
  try {
    const args: Record<string, unknown> = {
      reset_observed_rates: resetObserved,
      clear_console_history: clearHistory,
    };
    if (!resetObserved && !clearHistory) {
      args.poll_interval_seconds = state.settingsPollDraft;
      args.default_accelerator = state.settingsDefaultHwDraft;
      args.auto_check_updates = state.settingsAutoUpdateDraft;
      args.billing_day = state.settingsBillingDayDraft;
      args.monthly_grant_units = Math.round(state.settingsMonthlyGrantDraft);
      args.pricing_url = state.settingsPricingUrlDraft.trim();
      args.idle_alert_minutes = Math.round(state.settingsIdleAlertDraft);
      args.low_balance_threshold = state.settingsLowBalanceDraft;
      args.console_history_limit = Math.round(state.settingsHistoryLimitDraft);
    }

    const res = await app.callServerTool({
      name: "app_update_settings",
      arguments: args,
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "保存设置失败", "error");
    } else {
      if (!resetObserved && !clearHistory) {
        state.createHwDraft = state.settingsDefaultHwDraft || "CPU";
        state.showSettings = false;
      }
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`保存设置失败: ${err?.message || err}`, "error");
  } finally {
    state.savingSettings = false;
    render();
  }
}

function getActiveFileSession(): string {
  if (state.consoleTarget.startsWith("session:")) {
    return state.consoleTarget.slice("session:".length);
  }
  const first = state.currentSnapshot?.cloud.assignments?.[0];
  return first ? first.name || first.endpoint : "";
}

async function handleLoadFiles(path?: string, sessionOverride?: string) {
  const targetSession = sessionOverride ?? getActiveFileSession();
  if (!targetSession) {
    state.filesEntries = [];
    state.filesSession = null;
    state.filesError = "当前没有运行中的云端服务器";
    render();
    return;
  }
  const nextPath = path || state.filesPath || "/content";
  state.filesLoading = true;
  state.filesError = null;
  state.confirmingDeleteFile = null;
  state.filesPath = nextPath;
  state.filesSession = targetSession;
  render();
  try {
    const res = await app.callServerTool({
      name: "colab_list_files",
      arguments: { path: nextPath, session: targetSession },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      state.filesError = sc?.error || "读取云端文件列表失败";
      state.filesEntries = [];
    } else {
      state.filesPath = sc?.path || nextPath;
      state.filesEntries = Array.isArray(sc?.entries) ? sc.entries : [];
    }
  } catch (err: any) {
    state.filesError = `读取云端文件列表失败: ${err?.message || err}`;
    state.filesEntries = [];
  } finally {
    state.filesLoading = false;
    render();
  }
}

async function handleDeleteFile(remotePath: string) {
  if (state.deletingFile) return;
  const targetSession = state.filesSession || getActiveFileSession();
  if (!targetSession) return;
  state.deletingFile = remotePath;
  state.confirmingDeleteFile = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "colab_delete_file",
      arguments: { remote_path: remotePath, session: targetSession },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "删除云端文件失败", "error");
    } else {
      showToast(`已删除 ${remotePath}`, "success");
      state.deletingFile = null;
      await handleLoadFiles(state.filesPath, targetSession);
      return;
    }
  } catch (err: any) {
    showToast(`删除云端文件失败: ${err?.message || err}`, "error");
  } finally {
    state.deletingFile = null;
    render();
  }
}

async function handleCheckUpdate() {
  if (state.checkingUpdate) return;
  state.checkingUpdate = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "get_colab_status",
      arguments: { check_update: true },
    });
    if (res.isError) {
      showToast("检查更新失败，请稍后重试", "error");
    } else {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`检查更新失败: ${err?.message || err}`, "error");
  } finally {
    state.checkingUpdate = false;
    render();
  }
}

async function handleDismissUpdate(version: string) {
  if (state.dismissingUpdate) return;
  state.dismissingUpdate = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_update_settings",
      arguments: { dismiss_update_version: version },
    });
    if (!res.isError) {
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`操作失败: ${err?.message || err}`, "error");
  } finally {
    state.dismissingUpdate = false;
    render();
  }
}

function resetAccountTransientState() {
  stopConsolePolling();
  state.driveMountBusyEndpoint = null;
  state.driveMountJobs = {};
  state.consoleRunning = false;
  state.consoleJobId = null;
  state.consoleJobStatus = "idle";
  state.consoleInterrupting = false;
  state.lastExecResult = null;
  state.lastExecError = null;
  state.consoleTarget = "auto:CPU";
  state.filesEntries = [];
  state.filesSession = null;
  state.filesPath = "/content";
  state.filesError = null;
  state.confirmingStopEndpoint = null;
  state.confirmingDeleteFile = null;
  state.showCreateForm = false;
  state.showBillingEditor = false;
}

async function handleBeginAuth(fromAddPanel = false) {
  if (state.authBusy) return;
  state.authBusy = true;
  state.authError = null;
  const label = fromAddPanel ? state.addAccountLabelDraft.trim() : "";
  render();
  try {
    const res = await app.callServerTool({
      name: "app_colab_auth",
      arguments: { action: "begin", label },
    });
    const sc: any = res.structuredContent;
    if (res.isError || !sc?.ok || !sc?.auth_url) {
      state.authError = sc?.error || "生成 Google 授权链接失败";
    } else {
      state.authUrl = sc.auth_url;
      const caps = app.getHostCapabilities();
      if (caps?.openLinks && state.authUrl) {
        try {
          await app.openLink({ url: state.authUrl });
        } catch {
          // User can copy URL manually
        }
      }
    }
  } catch (err: any) {
    state.authError = `启动授权失败: ${err?.message || err}`;
  } finally {
    state.authBusy = false;
    render();
  }
}

async function handleCompleteAuth(fromAddPanel = false) {
  const inputId = fromAddPanel ? "add-auth-code-input" : "auth-code-input";
  const input = document.getElementById(inputId) as HTMLInputElement | null;
  const code = (input ? input.value : fromAddPanel ? state.addAccountCodeDraft : "").trim();
  if (!code) {
    state.authError = "请先粘贴浏览器中 Google 返回的授权码";
    render();
    return;
  }
  const label = fromAddPanel ? state.addAccountLabelDraft.trim() : "";
  state.authBusy = true;
  state.authError = null;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_colab_auth",
      arguments: { action: "complete", code, label },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      state.authError = sc?.error || "授权码验证失败，请重新点击第一步生成链接";
    } else {
      resetAccountTransientState();
      state.authUrl = null;
      state.authError = null;
      state.addAccountLabelDraft = "";
      state.addAccountCodeDraft = "";
      state.showAddAccountForm = false;
      state.showAccountDrawer = false;
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    state.authError = `提交授权码失败: ${err?.message || err}`;
  } finally {
    state.authBusy = false;
    render();
  }
}

async function handleSwitchAccount(accountId: string) {
  if (!accountId || state.switchingAccountId) return;
  state.switchingAccountId = accountId;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_colab_auth",
      arguments: { action: "switch", account: accountId },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "切换账号失败", "error");
    } else {
      resetAccountTransientState();
      state.showAccountDrawer = false;
      state.showAddAccountForm = false;
      state.renamingAccountId = null;
      state.confirmingRemoveAccountId = null;
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`切换账号失败: ${err?.message || err}`, "error");
  } finally {
    state.switchingAccountId = null;
    render();
  }
}

async function handleRenameAccount(accountId: string) {
  const inp = document.getElementById("rename-account-input") as HTMLInputElement | null;
  const label = (inp ? inp.value : state.renameAccountDraft).trim();
  try {
    const res = await app.callServerTool({
      name: "app_colab_auth",
      arguments: { action: "rename", account: accountId, label },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "更新备注失败", "error");
    } else {
      state.renamingAccountId = null;
      state.renameAccountDraft = "";
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`更新备注失败: ${err?.message || err}`, "error");
  } finally {
    render();
  }
}

async function handleSignOut(accountId = "") {
  if (accountId) state.removingAccountId = accountId;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_colab_auth",
      arguments: { action: "sign_out", account: accountId },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "退出失败", "error");
    } else {
      resetAccountTransientState();
      state.confirmingRemoveAccountId = null;
      state.activeTab = "overview";
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`退出失败: ${err?.message || err}`, "error");
  } finally {
    state.removingAccountId = null;
    render();
  }
}

async function handleCreateRuntime() {
  if (state.creatingRuntime) return;

  const hwToUse = state.createHwDraft || "CPU";
  const ref = getHardwareRef(state.currentSnapshot, hwToUse);
  const effectiveHighMem = ref.supports_high_mem ? state.createHighMemDraft : false;

  const envParsed = parseEnvDraft(state.createEnvDraft);
  if (envParsed.error) {
    showToast(envParsed.error, "error");
    return;
  }
  const pkgs = parsePackagesDraft(state.createPackagesDraft);

  state.creatingRuntime = true;
  render();
  try {
    const args: Record<string, unknown> = {
      accelerator: hwToUse,
      name: state.createNameDraft.trim(),
      high_mem: effectiveHighMem,
      init_kernel: state.createInitKernelDraft,
    };
    const wd = state.createWorkDirDraft.trim();
    if (wd && wd !== "/content") args.work_dir = wd;
    if (pkgs) args.packages = pkgs;
    if (envParsed.env) args.env = envParsed.env;
    if (state.createStartupCodeDraft.trim()) {
      args.startup_code = state.createStartupCodeDraft.trim();
    }

    const res = await app.callServerTool({
      name: "create_colab_runtime",
      arguments: args,
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "创建服务器失败", "error");
    } else {
      state.showCreateForm = false;
      state.createNameDraft = "";
      state.createPackagesDraft = "";
      state.createEnvDraft = "";
      state.createStartupCodeDraft = "";
      state.createWorkDirDraft = "/content";
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`创建服务器失败: ${err?.message || err}`, "error");
  } finally {
    state.creatingRuntime = false;
    render();
  }
}

async function handleInspectRuntime(endpointOrName: string) {
  if (state.probingEndpoint) return;
  state.probingEndpoint = endpointOrName;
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
    state.probingEndpoint = null;
    render();
  }
}

async function handleStartDriveMount(sessionKey: string, endpoint: string) {
  if (state.driveMountBusyEndpoint) return;
  state.driveMountBusyEndpoint = endpoint;
  render();
  try {
    const res = await app.callServerTool({
      name: "mount_colab_drive",
      arguments: { action: "start", session: sessionKey },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "启动 Google Drive 挂载失败", "error");
    } else {
      const job = sc?.drive_job;
      if (job && !job.finished) {
        state.driveMountJobs[endpoint] = job;
        if (job.status === "awaiting_auth" && job.auth_url) {
          void app.openLink({ url: job.auth_url });
          showToast("已打开 Google 授权页，点「Continue / 允许」后回面板点确认即可", "info");
        }
      } else {
        delete state.driveMountJobs[endpoint];
      }
      if (sc?.snapshot) {
        applySnapshotFromResult(res);
      }
    }
  } catch (err: any) {
    showToast(`启动 Google Drive 挂载失败: ${err?.message || err}`, "error");
  } finally {
    state.driveMountBusyEndpoint = null;
    render();
  }
}

async function handleConfirmDriveMount(jobId: string, endpoint: string) {
  if (state.driveMountBusyEndpoint) return;
  state.driveMountBusyEndpoint = endpoint;
  render();
  try {
    const res = await app.callServerTool({
      name: "mount_colab_drive",
      arguments: { action: "confirm", job_id: jobId },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      delete state.driveMountJobs[endpoint];
      showToast(sc?.error || "Google Drive 挂载失败", "error");
    } else {
      delete state.driveMountJobs[endpoint];
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    delete state.driveMountJobs[endpoint];
    showToast(`Google Drive 挂载失败: ${err?.message || err}`, "error");
  } finally {
    state.driveMountBusyEndpoint = null;
    render();
  }
}

async function handleCancelDriveMount(jobId: string, endpoint: string) {
  if (state.driveMountBusyEndpoint) return;
  state.driveMountBusyEndpoint = endpoint;
  render();
  try {
    const res = await app.callServerTool({
      name: "mount_colab_drive",
      arguments: { action: "cancel", job_id: jobId, session: endpoint },
    });
    delete state.driveMountJobs[endpoint];
    if (!res.isError && (res.structuredContent as any)?.snapshot) {
      applySnapshotFromResult(res);
    } else {
      showToast("已取消挂载 Google Drive", "info");
    }
  } catch (err: any) {
    delete state.driveMountJobs[endpoint];
    showToast(`取消挂载失败: ${err?.message || err}`, "error");
  } finally {
    state.driveMountBusyEndpoint = null;
    render();
  }
}

async function handleStopAssignment(endpoint: string) {
  if (state.stoppingEndpoint) return;
  state.stoppingEndpoint = endpoint;
  state.confirmingStopEndpoint = null;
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
    state.stoppingEndpoint = null;
    render();
  }
}

async function handleRestartKernel(endpointOrName: string) {
  if (state.restartingEndpoint) return;
  state.restartingEndpoint = endpointOrName;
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
    state.restartingEndpoint = null;
    render();
  }
}

function stopConsolePolling() {
  if (state.consolePollTimer !== null) {
    window.clearTimeout(state.consolePollTimer);
    state.consolePollTimer = null;
  }
}

async function pollConsoleJob(jobId: string) {
  if (!state.consoleRunning || state.consoleJobId !== jobId) return;
  try {
    const res = await app.callServerTool({
      name: "app_console_job",
      arguments: { action: "poll", job_id: jobId },
    });
    if (state.consoleJobId !== jobId) return;
    const sc: any = res.structuredContent;
    if (res.isError || !sc) {
      stopConsolePolling();
      state.consoleRunning = false;
      state.consoleInterrupting = false;
      state.consoleJobStatus = "error";
      state.lastExecError = sc?.error || "获取执行进度失败";
      showToast(state.lastExecError, "error");
      render();
      return;
    }

    const prevStatus = state.consoleJobStatus;
    state.consoleJobStatus = sc.status || "running";
    state.consoleJobElapsed = Number(sc.elapsed_seconds ?? 0);
    if (sc.execution) {
      state.lastExecResult = sc.execution as ExecResult;
    }

    if (sc.finished) {
      stopConsolePolling();
      state.consoleRunning = false;
      state.consoleInterrupting = false;
      state.consoleJobId = null;
      if (sc.error) {
        state.lastExecError = sc.error;
        showToast(sc.error, "error");
      }
      if (sc.snapshot) {
        state.currentSnapshot = sc.snapshot as Snapshot;
        if (state.lastExecResult?.session) {
          state.consoleTarget = `session:${state.lastExecResult.session}`;
        }
      }
      if (state.consoleJobStatus === "interrupted") {
        showToast("已中断当前执行（内核变量已保留）", "info");
      } else if (state.lastExecResult?.auto_created) {
        showToast(
          `已自动创建并连接 ${state.lastExecResult.hardware} 实例 ${state.lastExecResult.session}`,
          "success"
        );
      }
      render();
      return;
    }

    // Update live pre + elapsed in-place if present so focus/selection isn't interrupted
    const preEl = document.getElementById("console-live-pre");
    const metaEl = document.getElementById("console-live-meta");
    if (preEl && metaEl && prevStatus === state.consoleJobStatus && state.lastExecResult) {
      const nextText = buildCombinedOutput(state.lastExecResult);
      const prevTop = preEl.scrollTop;
      preEl.textContent = nextText;
      if (state.consolePinBottom) {
        preEl.scrollTop = preEl.scrollHeight;
      } else {
        preEl.scrollTop = prevTop;
      }
      metaEl.textContent = `${state.lastExecResult.session || "初始化中"} · ${state.consoleJobElapsed.toFixed(1)}s`;
    } else {
      render();
    }

    state.consolePollTimer = window.setTimeout(() => {
      void pollConsoleJob(jobId);
    }, 600);
  } catch (err: any) {
    stopConsolePolling();
    state.consoleRunning = false;
    state.consoleInterrupting = false;
    state.consoleJobStatus = "error";
    state.lastExecError = `轮询执行状态失败: ${err?.message || err}`;
    showToast(state.lastExecError, "error");
    render();
  }
}

async function handleRunConsoleCode() {
  if (state.consoleRunning) return;
  const textarea = document.getElementById(
    "console-code-input"
  ) as HTMLTextAreaElement | null;
  const targetSel = document.getElementById(
    "console-target-select"
  ) as HTMLSelectElement | null;
  if (textarea) state.consoleCode = textarea.value;
  if (targetSel) state.consoleTarget = targetSel.value;

  const trimmed = state.consoleCode.trim();
  if (!trimmed) {
    showToast("请先输入 Python 代码或 !shell 命令", "error");
    return;
  }

  let sessionArg = "";
  let accelArg = "";
  if (state.consoleTarget.startsWith("session:")) {
    sessionArg = state.consoleTarget.slice("session:".length);
  } else if (state.consoleTarget.startsWith("auto:")) {
    accelArg = state.consoleTarget.slice("auto:".length);
  }

  stopConsolePolling();
  state.consoleRunning = true;
  state.consoleInterrupting = false;
  state.consoleJobStatus = "starting";
  state.consoleJobElapsed = 0;
  state.lastExecError = null;
  state.lastExecResult = null;
  state.consolePinBottom = true;
  state.consoleScrollTop = null;
  render();

  try {
    const res = await app.callServerTool({
      name: "app_console_job",
      arguments: {
        action: "start",
        code: trimmed,
        session: sessionArg,
        accelerator: accelArg,
        auto_create: true,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || !sc?.job_id) {
      state.consoleRunning = false;
      state.consoleJobStatus = "error";
      state.lastExecError = sc?.error || "启动执行失败";
      showToast(state.lastExecError, "error");
      render();
      return;
    }
    state.consoleJobId = sc.job_id;
    state.consoleJobStatus = sc.status || "starting";
    if (sc.execution) {
      state.lastExecResult = sc.execution as ExecResult;
    }
    render();
    state.consolePollTimer = window.setTimeout(() => {
      void pollConsoleJob(sc.job_id);
    }, 350);
  } catch (err: any) {
    state.consoleRunning = false;
    state.consoleJobStatus = "error";
    state.lastExecError = `执行失败: ${err?.message || err}`;
    showToast(state.lastExecError, "error");
    render();
  }
}

async function handleInterruptConsole() {
  if (!state.consoleRunning || !state.consoleJobId || state.consoleInterrupting) return;
  state.consoleInterrupting = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "app_console_job",
      arguments: { action: "interrupt", job_id: state.consoleJobId },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      state.consoleInterrupting = false;
      showToast(sc?.error || "中断请求发送失败", "error");
      render();
    } else {
      showToast("已发送中断信号 (KeyboardInterrupt)，等待内核响应…", "info");
    }
  } catch (err: any) {
    state.consoleInterrupting = false;
    showToast(`中断失败: ${err?.message || err}`, "error");
    render();
  }
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  const parts: string[] = [];
  for (let i = 0; i < bytes.length; i += chunkSize) {
    parts.push(String.fromCharCode(...bytes.subarray(i, i + chunkSize)));
  }
  return btoa(parts.join(""));
}

async function handleUploadPickedFile(file: File) {
  if (state.filesUploading) return;
  const targetSession = state.filesSession || getActiveFileSession();
  if (!targetSession) {
    showToast("当前没有运行中的云端服务器", "error");
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showToast("文件超过 20 MB，请点击「大文件/目录」按本机路径上传", "error");
    state.filesShowPathUpload = true;
    render();
    return;
  }

  state.filesUploading = true;
  render();
  try {
    const buf = await file.arrayBuffer();
    const b64 = arrayBufferToBase64(buf);
    const res = await app.callServerTool({
      name: "app_upload_file",
      arguments: {
        filename: file.name,
        content_base64: b64,
        remote_dir: state.filesPath || "/content",
        session: targetSession,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "上传文件失败", "error");
    } else {
      showToast(`已上传至 ${sc?.remote_path || file.name}`, "success");
      state.filesUploading = false;
      await handleLoadFiles(state.filesPath || "/content", targetSession);
      return;
    }
  } catch (err: any) {
    showToast(`上传文件失败: ${err?.message || err}`, "error");
  } finally {
    state.filesUploading = false;
    render();
  }
}

async function handleUploadLocalPath() {
  if (state.filesUploading) return;
  const targetSession = state.filesSession || getActiveFileSession();
  const localPath = state.filesLocalUploadDraft.trim();
  if (!targetSession) {
    showToast("当前没有运行中的云端服务器", "error");
    return;
  }
  if (!localPath) {
    showToast("请先输入本机文件或文件夹路径", "error");
    return;
  }
  const baseName = localPath.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "upload";
  const curDir = (state.filesPath || "/content").replace(/\/+$/, "");
  const remoteTarget = `${curDir}/${baseName}`;

  state.filesUploading = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "colab_upload_file",
      arguments: {
        local_path: localPath,
        remote_path: remoteTarget,
        session: targetSession,
        auto_create: false,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "上传失败", "error");
    } else {
      state.filesLocalUploadDraft = "";
      showToast(`已上传至 ${sc?.remote_path || remoteTarget}`, "success");
      state.filesUploading = false;
      await handleLoadFiles(state.filesPath || "/content", targetSession);
      return;
    }
  } catch (err: any) {
    showToast(`上传失败: ${err?.message || err}`, "error");
  } finally {
    state.filesUploading = false;
    render();
  }
}

async function handleDownloadRemoteFile(remotePath: string) {
  if (state.filesDownloadingPath) return;
  const targetSession = state.filesSession || getActiveFileSession();
  if (!targetSession) return;
  state.filesDownloadingPath = remotePath;
  render();
  try {
    const res = await app.callServerTool({
      name: "colab_download_file",
      arguments: {
        remote_path: remotePath,
        local_path: state.filesDownloadDirDraft.trim(),
        session: targetSession,
      },
    });
    const sc: any = res.structuredContent;
    if (res.isError || sc?.ok === false) {
      showToast(sc?.error || "下载云端文件失败", "error");
    } else {
      state.filesLastDownloaded = sc?.local_path || null;
      showToast(`已下载到 ${sc?.local_path || "本机 Downloads 目录"}`, "success");
    }
  } catch (err: any) {
    showToast(`下载失败: ${err?.message || err}`, "error");
  } finally {
    state.filesDownloadingPath = null;
    render();
  }
}

async function handleSaveBillingDay(dayValue: number, monthlyGrant = 0) {
  if (state.savingBillingDay) return;
  state.savingBillingDay = true;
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
      state.showBillingEditor = false;
      applySnapshotFromResult(res);
    }
  } catch (err: any) {
    showToast(`保存发放日失败: ${err?.message || err}`, "error");
  } finally {
    state.savingBillingDay = false;
    render();
  }
}

async function refreshPricingNow() {
  if (state.isRefreshingPricing) return;
  state.isRefreshingPricing = true;
  render();
  try {
    const res = await app.callServerTool({
      name: "get_colab_status",
      arguments: { refresh_pricing: true },
    });
    if (res.isError) {
      showToast("刷新机型与费率失败，请稍后重试", "error");
    } else {
      applySnapshotFromResult(res, false);
    }
  } catch (err: any) {
    showToast(`刷新机型与费率失败: ${err?.message || err}`, "error");
  } finally {
    state.isRefreshingPricing = false;
    render();
  }
}

function render() {
  const root = document.getElementById("app");
  if (!root) return;

  // Preserve console output scroll state across full re-renders
  const prevPre = document.getElementById("console-live-pre");
  const prevPreScrollTop = prevPre ? prevPre.scrollTop : state.consoleScrollTop;
  if (prevPre && !state.consolePinBottom) {
    state.consoleScrollTop = prevPre.scrollTop;
  }

  const snap = state.currentSnapshot;
  const auth = Boolean(snap?.cloud.authenticated);
  const rate = snap?.cloud.usage?.rate_hourly ?? 0;
  const activeCount = snap?.cloud.assignments.length ?? 0;
  const hasVisibleUpdate = Boolean(
    snap?.update?.has_update && !snap?.update?.dismissed
  );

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
    auth && !state.showSettings
      ? `
      <nav class="tab-bar" role="tablist">
        <button
          id="tab-overview"
          role="tab"
          aria-selected="${state.activeTab === "overview"}"
          class="tab-btn ${state.activeTab === "overview" ? "tab-active" : ""}"
        >
          ${ICONS.server}
          <span>监控与实例</span>
          ${activeCount > 0 ? `<span class="tab-badge">${activeCount}</span>` : ""}
        </button>
        <button
          id="tab-console"
          role="tab"
          aria-selected="${state.activeTab === "console"}"
          class="tab-btn ${state.activeTab === "console" ? "tab-active" : ""}"
        >
          ${ICONS.terminal}
          <span>直连控制台</span>
          ${state.consoleRunning ? `<span class="pulse-dot pulse-warn"></span>` : ""}
        </button>
      </nav>
    `
      : "";

  let bodyHtml = `<div class="card"><div class="empty-desc">正在读取 Google Colab 云端状态...</div></div>`;
  if (snap) {
    if (state.showSettings) {
      bodyHtml = renderSettingsPanel(snap);
    } else if (!auth) {
      bodyHtml = renderOnboarding(snap);
    } else if (state.activeTab === "console") {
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
          ${renderAccountTrigger(snap)}
          <button id="btn-refresh" class="btn btn-secondary btn-sm ${state.isRefreshing ? "is-spinning" : ""}" ${state.isRefreshing ? "disabled" : ""} title="立即刷新">
            ${ICONS.refresh}
          </button>
          <button id="btn-settings" class="btn btn-secondary btn-sm btn-icon-rel ${state.showSettings ? "btn-settings-active" : ""}" title="插件设置与更新检查">
            ${ICONS.gear}
            ${hasVisibleUpdate ? `<span class="update-dot" aria-label="有新版本"></span>` : ""}
          </button>
        </div>
      </header>

      ${renderAccountDrawer(snap)}

      ${tabsHtml}

      ${renderOtherAccountsBurnBanner(snap)}

      ${
        snap?.update?.needs_restart
          ? `<div class="alert-banner alert-warn restart-banner">
              <div class="alert-banner-text">
                ${ICONS.alert}
                <span><strong>插件已更新至 v${escapeHtml(snap.update.disk_version || snap.update.current_version)}</strong>（当前运行 v${escapeHtml(snap.update.running_version || "")}）：直接重启 Antigravity，或在「自定义」管理中<strong>禁用再重新启用</strong>该插件即可生效。</span>
              </div>
            </div>`
          : ""
      }

      ${bodyHtml}
    </div>
    ${renderUpdatePopup(snap)}
  `;

  renderToast();
  bindEvents();

  const nextPre = document.getElementById("console-live-pre");
  if (nextPre) {
    if (state.consolePinBottom) {
      nextPre.scrollTop = nextPre.scrollHeight;
      state.consoleScrollTop = nextPre.scrollTop;
    } else if (prevPreScrollTop !== null) {
      nextPre.scrollTop = prevPreScrollTop;
    }
  }
}

function bindEvents() {
  const root = document.getElementById("app");
  if (!root) return;

  document.getElementById("btn-account-switcher")?.addEventListener("click", () => {
    state.showAccountDrawer = !state.showAccountDrawer;
    if (!state.showAccountDrawer) {
      state.showAddAccountForm = false;
      state.renamingAccountId = null;
      state.confirmingRemoveAccountId = null;
    }
    render();
  });
  document.getElementById("btn-close-account-drawer")?.addEventListener("click", () => {
    state.showAccountDrawer = false;
    state.showAddAccountForm = false;
    state.renamingAccountId = null;
    state.confirmingRemoveAccountId = null;
    render();
  });
  document.getElementById("btn-open-add-account")?.addEventListener("click", () => {
    state.showAddAccountForm = true;
    state.authUrl = null;
    state.authError = null;
    state.addAccountLabelDraft = "";
    state.addAccountCodeDraft = "";
    render();
  });
  document.getElementById("btn-cancel-add-account")?.addEventListener("click", () => {
    state.showAddAccountForm = false;
    state.authUrl = null;
    state.authError = null;
    state.addAccountCodeDraft = "";
    render();
  });
  document.getElementById("add-account-label-input")?.addEventListener("input", (e) => {
    state.addAccountLabelDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("add-auth-code-input")?.addEventListener("input", (e) => {
    state.addAccountCodeDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("btn-add-begin-auth")?.addEventListener("click", () => {
    void handleBeginAuth(true);
  });
  document.getElementById("btn-add-reopen-auth")?.addEventListener("click", () => {
    if (state.authUrl) void app.openLink({ url: state.authUrl });
  });
  document.getElementById("btn-add-complete-auth")?.addEventListener("click", () => {
    void handleCompleteAuth(true);
  });
  document.getElementById("add-auth-code-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") void handleCompleteAuth(true);
  });
  root.querySelectorAll<HTMLButtonElement>("[data-switch-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.switchAccount;
      if (target) void handleSwitchAccount(target);
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-start-rename]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.startRename;
      if (target) {
        state.renamingAccountId = target;
        state.renameAccountDraft = btn.dataset.currentLabel || "";
        state.confirmingRemoveAccountId = null;
        render();
        document.getElementById("rename-account-input")?.focus();
      }
    });
  });
  document.getElementById("rename-account-input")?.addEventListener("input", (e) => {
    state.renameAccountDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("rename-account-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && state.renamingAccountId) {
      void handleRenameAccount(state.renamingAccountId);
    }
  });
  root.querySelectorAll<HTMLButtonElement>("[data-save-rename]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.saveRename;
      if (target) void handleRenameAccount(target);
    });
  });
  document.getElementById("btn-cancel-rename-account")?.addEventListener("click", () => {
    state.renamingAccountId = null;
    state.renameAccountDraft = "";
    render();
  });
  root.querySelectorAll<HTMLButtonElement>("[data-ask-remove-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.confirmingRemoveAccountId = btn.dataset.askRemoveAccount || null;
      state.renamingAccountId = null;
      render();
    });
  });
  document.getElementById("btn-cancel-remove-account")?.addEventListener("click", () => {
    state.confirmingRemoveAccountId = null;
    render();
  });
  root.querySelectorAll<HTMLButtonElement>("[data-confirm-remove-account]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.confirmRemoveAccount;
      if (target) void handleSignOut(target);
    });
  });

  document.getElementById("btn-refresh")?.addEventListener("click", () => {
    void refreshNow(false);
  });
  document.getElementById("btn-settings")?.addEventListener("click", () => {
    if (state.showSettings) {
      state.showSettings = false;
      render();
    } else {
      openSettingsDrawer();
    }
  });
  document.getElementById("btn-close-settings")?.addEventListener("click", () => {
    state.showSettings = false;
    render();
  });
  document.getElementById("btn-cancel-settings")?.addEventListener("click", () => {
    state.showSettings = false;
    render();
  });
  document.getElementById("btn-save-settings")?.addEventListener("click", () => {
    void handleSaveSettings();
  });
  document.getElementById("btn-reset-observed")?.addEventListener("click", () => {
    void handleSaveSettings({ resetObserved: true });
  });
  document.getElementById("btn-clear-history-settings")?.addEventListener("click", () => {
    void handleSaveSettings({ clearHistory: true });
  });
  document.getElementById("btn-alert-settings")?.addEventListener("click", () => {
    openSettingsDrawer();
  });
  document.getElementById("btn-history-settings")?.addEventListener("click", () => {
    openSettingsDrawer();
  });
  document.getElementById("btn-check-update")?.addEventListener("click", () => {
    void handleCheckUpdate();
  });
  document.getElementById("btn-settings-open-release")?.addEventListener("click", () => {
    const url = state.currentSnapshot?.update?.release_url;
    if (url) void app.openLink({ url });
  });
  document.getElementById("set-poll-select")?.addEventListener("change", (e) => {
    state.settingsPollDraft = Number((e.target as HTMLSelectElement).value);
  });
  document.getElementById("set-hw-select")?.addEventListener("change", (e) => {
    state.settingsDefaultHwDraft = (e.target as HTMLSelectElement).value;
  });
  document.getElementById("set-billing-day")?.addEventListener("change", (e) => {
    state.settingsBillingDayDraft = Number((e.target as HTMLSelectElement).value);
  });
  document.getElementById("set-monthly-grant")?.addEventListener("input", (e) => {
    state.settingsMonthlyGrantDraft = Number((e.target as HTMLInputElement).value);
  });
  root.querySelectorAll<HTMLButtonElement>("[data-preset-grant]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const val = Number(btn.dataset.presetGrant || 0);
      if (val > 0) {
        state.settingsMonthlyGrantDraft = val;
        const inp = document.getElementById("set-monthly-grant") as HTMLInputElement | null;
        if (inp) inp.value = String(val);
      }
    });
  });
  document.getElementById("set-idle-alert")?.addEventListener("input", (e) => {
    state.settingsIdleAlertDraft = Number((e.target as HTMLInputElement).value);
  });
  document.getElementById("set-low-balance")?.addEventListener("input", (e) => {
    state.settingsLowBalanceDraft = Number((e.target as HTMLInputElement).value);
  });
  document.getElementById("set-history-limit")?.addEventListener("input", (e) => {
    state.settingsHistoryLimitDraft = Number((e.target as HTMLInputElement).value);
  });
  document.getElementById("set-pricing-url")?.addEventListener("input", (e) => {
    state.settingsPricingUrlDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("set-auto-update")?.addEventListener("change", (e) => {
    state.settingsAutoUpdateDraft = (e.target as HTMLInputElement).checked;
  });
  document.getElementById("btn-ask-sign-out")?.addEventListener("click", () => {
    state.confirmingSignOut = true;
    render();
  });
  document.getElementById("btn-cancel-sign-out")?.addEventListener("click", () => {
    state.confirmingSignOut = false;
    render();
  });
  document.getElementById("btn-confirm-sign-out")?.addEventListener("click", () => {
    state.confirmingSignOut = false;
    state.showSettings = false;
    void handleSignOut();
  });

  document.getElementById("btn-popup-open")?.addEventListener("click", (e) => {
    const url = (e.currentTarget as HTMLButtonElement).dataset.releaseUrl;
    if (url) void app.openLink({ url });
  });
  document.getElementById("btn-popup-copy-cmd")?.addEventListener("click", () => {
    void copyText(getUpdateCommand(), "update_cmd");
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
    if (state.activeTab !== "overview") {
      state.activeTab = "overview";
      render();
    }
  });
  document.getElementById("tab-console")?.addEventListener("click", () => {
    if (state.activeTab !== "console") {
      state.activeTab = "console";
      render();
    }
  });
  document.getElementById("btn-goto-console")?.addEventListener("click", () => {
    state.activeTab = "console";
    render();
  });

  document.getElementById("btn-begin-auth")?.addEventListener("click", () => {
    void handleBeginAuth();
  });
  document.getElementById("btn-reopen-auth")?.addEventListener("click", () => {
    if (state.authUrl) void app.openLink({ url: state.authUrl });
  });
  document.getElementById("btn-copy-auth-url")?.addEventListener("click", () => {
    if (state.authUrl) void copyText(state.authUrl, "auth_url");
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
    state.showCreateForm = !state.showCreateForm;
    render();
  });
  document.getElementById("btn-cancel-create")?.addEventListener("click", () => {
    state.showCreateForm = false;
    render();
  });
  document.getElementById("btn-submit-create")?.addEventListener("click", () => {
    void handleCreateRuntime();
  });
  document.getElementById("btn-toggle-advanced")?.addEventListener("click", () => {
    state.showAdvancedCreate = !state.showAdvancedCreate;
    render();
  });

  document.getElementById("create-name-input")?.addEventListener("input", (e) => {
    state.createNameDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-hm-check")?.addEventListener("change", (e) => {
    state.createHighMemDraft = (e.target as HTMLInputElement).checked;
    render();
  });
  document.getElementById("create-init-check")?.addEventListener("change", (e) => {
    state.createInitKernelDraft = (e.target as HTMLInputElement).checked;
  });
  document.getElementById("create-workdir-input")?.addEventListener("input", (e) => {
    state.createWorkDirDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-pkgs-input")?.addEventListener("input", (e) => {
    state.createPackagesDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("create-env-input")?.addEventListener("input", (e) => {
    state.createEnvDraft = (e.target as HTMLTextAreaElement).value;
  });
  document.getElementById("create-startup-input")?.addEventListener("input", (e) => {
    state.createStartupCodeDraft = (e.target as HTMLTextAreaElement).value;
  });

  root.querySelectorAll<HTMLButtonElement>("[data-pick-hw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const hw = btn.dataset.pickHw;
      if (hw) {
        state.createHwDraft = hw;
        const ref = getHardwareRef(state.currentSnapshot, hw);
        if (!ref.supports_high_mem) state.createHighMemDraft = false;
        render();
      }
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-open-create-hw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const hw = btn.dataset.openCreateHw;
      if (hw) {
        state.createHwDraft = hw;
        const ref = getHardwareRef(state.currentSnapshot, hw);
        if (!ref.supports_high_mem) state.createHighMemDraft = false;
        state.showCreateForm = true;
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
    state.showBillingEditor = true;
    render();
  });
  document.getElementById("btn-inline-set-billing")?.addEventListener("click", () => {
    state.showBillingEditor = true;
    render();
  });
  document.getElementById("btn-cancel-billing")?.addEventListener("click", () => {
    state.showBillingEditor = false;
    render();
  });
  document.getElementById("btn-save-billing")?.addEventListener("click", () => {
    const sel = document.getElementById(
      "billing-day-select"
    ) as HTMLSelectElement | null;
    const grantInp = document.getElementById(
      "billing-grant-input"
    ) as HTMLInputElement | null;
    const val = Number(sel?.value || 0);
    const grantVal = Math.round(Number(grantInp?.value || 0));
    if (!Number.isFinite(grantVal) || grantVal < 1 || grantVal > 100000) {
      showToast("每月发放额度需为 1 ~ 100000 之间的正整数", "error");
      return;
    }
    if (val >= 1 && val <= 31) void handleSaveBillingDay(val, grantVal);
  });
  document.getElementById("btn-clear-billing")?.addEventListener("click", () => {
    void handleSaveBillingDay(0);
  });

  document.getElementById("console-target-select")?.addEventListener("change", (e) => {
    state.consoleTarget = (e.target as HTMLSelectElement).value;
    state.filesSession = null;
    state.filesEntries = [];
    state.filesError = null;
    render();
    if (state.showFileBrowser && state.consoleTarget.startsWith("session:")) {
      void handleLoadFiles("/content", state.consoleTarget.slice("session:".length));
    }
  });
  document.getElementById("btn-toggle-history")?.addEventListener("click", () => {
    state.showConsoleHistory = !state.showConsoleHistory;
    render();
  });
  document.getElementById("btn-clear-history")?.addEventListener("click", () => {
    void handleSaveSettings({ clearHistory: true });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-load-history]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.loadHistory ?? -1);
      const entry = state.currentSnapshot?.console_history?.[idx];
      if (entry) {
        state.consoleCode = entry.code;
        render();
        document.getElementById("console-code-input")?.focus();
      }
    });
  });

  document.getElementById("btn-toggle-files")?.addEventListener("click", () => {
    state.showFileBrowser = !state.showFileBrowser;
    if (state.showFileBrowser) {
      void handleLoadFiles(state.filesPath || "/content");
    } else {
      render();
    }
  });
  document.getElementById("btn-files-refresh")?.addEventListener("click", () => {
    void handleLoadFiles(state.filesPath || "/content");
  });
  document.getElementById("btn-files-pick-upload")?.addEventListener("click", () => {
    (document.getElementById("files-upload-input") as HTMLInputElement | null)?.click();
  });
  document.getElementById("files-upload-input")?.addEventListener("change", (e) => {
    const input = e.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = "";
    if (file) void handleUploadPickedFile(file);
  });
  document.getElementById("btn-files-toggle-path-upload")?.addEventListener("click", () => {
    state.filesShowPathUpload = !state.filesShowPathUpload;
    render();
  });
  document.getElementById("files-local-path-input")?.addEventListener("input", (e) => {
    state.filesLocalUploadDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("btn-files-submit-path-upload")?.addEventListener("click", () => {
    void handleUploadLocalPath();
  });
  document.getElementById("files-download-dir-input")?.addEventListener("input", (e) => {
    state.filesDownloadDirDraft = (e.target as HTMLInputElement).value;
  });
  document.getElementById("btn-copy-downloaded-path")?.addEventListener("click", () => {
    if (state.filesLastDownloaded) {
      void copyText(state.filesLastDownloaded, "dl_path");
    }
  });
  root.querySelectorAll<HTMLButtonElement>("[data-download-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = btn.dataset.downloadFile;
      if (p) void handleDownloadRemoteFile(p);
    });
  });
  document.getElementById("btn-files-root")?.addEventListener("click", () => {
    void handleLoadFiles("/content");
  });
  document.getElementById("btn-files-up")?.addEventListener("click", () => {
    const cur = (state.filesPath || "/content").replace(/\/+$/, "");
    const idx = cur.lastIndexOf("/");
    const parent = idx > 0 ? cur.slice(0, idx) : "/content";
    void handleLoadFiles(parent);
  });
  root.querySelectorAll<HTMLButtonElement>("[data-open-dir]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dir = btn.dataset.openDir;
      if (dir) void handleLoadFiles(dir);
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-copy-path]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = btn.dataset.copyPath;
      if (p) void copyText(p, `path:${p}`);
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-ask-del-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.confirmingDeleteFile = btn.dataset.askDelFile || null;
      render();
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-cancel-del-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.confirmingDeleteFile = null;
      render();
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-confirm-del-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = btn.dataset.confirmDelFile;
      if (p) void handleDeleteFile(p);
    });
  });
  document.getElementById("console-code-input")?.addEventListener("input", (e) => {
    state.consoleCode = (e.target as HTMLTextAreaElement).value;
  });
  document.getElementById("console-code-input")?.addEventListener("keydown", (e) => {
    const ke = e as KeyboardEvent;
    if ((ke.ctrlKey || ke.metaKey) && ke.key === "Enter") {
      ke.preventDefault();
      void handleRunConsoleCode();
    }
  });
  document.getElementById("btn-clear-code")?.addEventListener("click", () => {
    state.consoleCode = "";
    render();
    document.getElementById("console-code-input")?.focus();
  });
  document.getElementById("btn-run-console")?.addEventListener("click", () => {
    void handleRunConsoleCode();
  });
  document.getElementById("btn-interrupt-console")?.addEventListener("click", () => {
    void handleInterruptConsole();
  });
  document.getElementById("btn-jump-bottom")?.addEventListener("click", () => {
    state.consolePinBottom = true;
    const preEl = document.getElementById("console-live-pre");
    if (preEl) {
      preEl.scrollTop = preEl.scrollHeight;
      state.consoleScrollTop = preEl.scrollTop;
    }
    syncJumpBottomButtonUI();
  });
  document.getElementById("console-live-pre")?.addEventListener("scroll", (e) => {
    const el = e.currentTarget as HTMLElement;
    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (distFromBottom > 40) {
      state.consoleScrollTop = el.scrollTop;
      if (state.consolePinBottom) {
        state.consolePinBottom = false;
        syncJumpBottomButtonUI();
      }
    } else if (distFromBottom <= 24) {
      if (!state.consolePinBottom) {
        state.consolePinBottom = true;
        syncJumpBottomButtonUI();
      }
    }
  });
  document.getElementById("btn-clear-output")?.addEventListener("click", () => {
    state.lastExecResult = null;
    state.lastExecError = null;
    state.consolePinBottom = true;
    state.consoleScrollTop = null;
    render();
  });
  document.getElementById("btn-copy-output")?.addEventListener("click", () => {
    if (state.lastExecResult) {
      void copyText(buildCombinedOutput(state.lastExecResult), "console_out");
    }
  });

  root.querySelectorAll<HTMLButtonElement>("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const kind = btn.dataset.preset;
      if (kind === "gpu") {
        state.consoleCode = "!nvidia-smi";
      } else if (kind === "env") {
        state.consoleCode =
          "import sys, platform\nprint('Python:', sys.version.split()[0], '| OS:', platform.platform())\ntry:\n    import torch\n    print('PyTorch:', torch.__version__, '| CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')\nexcept ImportError:\n    print('PyTorch not installed')";
      } else if (kind === "ls") {
        state.consoleCode = "!ls -lah /content";
      } else if (kind === "sys") {
        state.consoleCode = "!df -h /content && echo '---' && free -h";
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
        state.consoleTarget = `session:${key}`;
        state.activeTab = "console";
        render();
        document.getElementById("console-code-input")?.focus();
      }
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-open-files]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.openFiles;
      if (key) {
        state.consoleTarget = `session:${key}`;
        state.activeTab = "console";
        state.showFileBrowser = true;
        void handleLoadFiles("/content", key);
      }
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-open-drive-files]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.openDriveFiles;
      const drivePath = btn.dataset.drivePath || "/content/drive/MyDrive";
      if (key) {
        state.consoleTarget = `session:${key}`;
        state.activeTab = "console";
        state.showFileBrowser = true;
        void handleLoadFiles(drivePath, key);
      }
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-mount-drive]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.mountDrive;
      const ep = btn.dataset.driveEp || key;
      if (key && ep) void handleStartDriveMount(key, ep);
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-confirm-drive]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const jid = btn.dataset.confirmDrive;
      const ep = btn.dataset.driveEp || "";
      if (jid) void handleConfirmDriveMount(jid, ep);
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-reopen-drive-auth]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const url = btn.dataset.reopenDriveAuth;
      if (url) void app.openLink({ url });
    });
  });

  root.querySelectorAll<HTMLButtonElement>("[data-cancel-drive]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const jid = btn.dataset.cancelDrive || "";
      const ep = btn.dataset.driveEp || "";
      void handleCancelDriveMount(jid, ep);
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
      state.confirmingStopEndpoint = btn.dataset.askStop || null;
      render();
    });
  });
  root.querySelectorAll<HTMLButtonElement>("[data-cancel-stop]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.confirmingStopEndpoint = null;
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
