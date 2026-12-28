import { ICONS } from "../constants.js";
import {
  buildHardwareOptions,
  escapeHtml,
  formatLocalTime,
  formatModelRate,
  formatTtl,
  getHardwareRef,
  hardwareAccentClass,
  hardwareBadgeClass,
  pctTone,
  state,
} from "../store.js";
import type { AssignmentItem, HardwareOption, Snapshot } from "../types.js";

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

  if (state.showBillingEditor) {
    const dayOpts = Array.from({ length: 31 }, (_, i) => i + 1)
      .map(
        (d) =>
          `<option value="${d}" ${r.billing_day === d ? "selected" : ""}>每月 ${d} 日</option>`
      )
      .join("");
    return `
      <div class="renewal-bar">
        <div class="renewal-edit">
          <span class="tiny-label">自然月同号：</span>
          <select id="billing-day-select" class="select-input">
            ${dayOpts}
          </select>
          <div class="inline-num-wrap">
            <span class="tiny-label">+</span>
            <input
              id="billing-grant-input"
              class="code-input num-input-sm"
              type="number"
              min="1"
              max="100000"
              step="10"
              list="billing-grant-presets"
              value="${monthlyUnits}"
              ${state.savingBillingDay ? "disabled" : ""}
            />
            <datalist id="billing-grant-presets">
              <option value="100"></option>
              <option value="200"></option>
              <option value="500"></option>
            </datalist>
            <span class="tiny-label">CU/月</span>
          </div>
          <button id="btn-save-billing" class="btn btn-primary btn-sm" ${state.savingBillingDay ? "disabled" : ""}>保存</button>
          ${
            r.billing_day
              ? `<button id="btn-clear-billing" class="btn btn-ghost btn-sm" ${state.savingBillingDay ? "disabled" : ""}>清除</button>`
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
    const est = a.estimated_specs || getHardwareRef(state.currentSnapshot, a.hardware);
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

function renderCreateDrawer(snap: Snapshot, hwOpts: HardwareOption[]): string {
  const ref = getHardwareRef(snap, state.createHwDraft);
  const effectiveHm = ref.supports_high_mem && state.createHighMemDraft;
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
            const selected = state.createHwDraft === o.value;
            const tierCls = hardwareBadgeClass(o.value);
            const itemRef = getHardwareRef(snap, o.value);
            const itemRate = formatModelRate(itemRef, false);
            return `
              <button
                type="button"
                class="hw-chip ${selected ? "hw-chip-selected" : ""}"
                data-pick-hw="${escapeHtml(o.value)}"
                ${state.creatingRuntime ? "disabled" : ""}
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
            value="${escapeHtml(state.createNameDraft)}"
            ${state.creatingRuntime ? "disabled" : ""}
          />
        </div>

        <div class="toggle-grid">
          <label class="checkbox-label ${!ref.supports_high_mem ? "label-disabled" : ""}">
            <input
              id="create-hm-check"
              type="checkbox"
              ${ref.supports_high_mem && state.createHighMemDraft ? "checked" : ""}
              ${state.creatingRuntime || !ref.supports_high_mem ? "disabled" : ""}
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
              ${state.createInitKernelDraft ? "checked" : ""}
              ${state.creatingRuntime ? "disabled" : ""}
            />
            <span>创建后立即预热内核并自动检测真实显存 / 内存</span>
          </label>
        </div>

        <button
          type="button"
          id="btn-toggle-advanced"
          class="advanced-toggle"
          ${state.creatingRuntime ? "disabled" : ""}
        >
          ${ICONS.sliders}
          <span>${state.showAdvancedCreate ? "收起高级启动配置" : "高级启动配置（工作目录 / 预装依赖 / 环境变量 / 初始化命令）"}</span>
        </button>

        ${
          state.showAdvancedCreate
            ? `
          <div class="advanced-box">
            <div class="field-row">
              <label class="field-label" for="create-workdir-input">工作目录</label>
              <input
                id="create-workdir-input"
                class="code-input"
                type="text"
                placeholder="/content"
                value="${escapeHtml(state.createWorkDirDraft)}"
                ${state.creatingRuntime ? "disabled" : ""}
              />
            </div>

            <div class="field-row">
              <label class="field-label" for="create-pkgs-input">预装依赖</label>
              <input
                id="create-pkgs-input"
                class="code-input"
                type="text"
                placeholder="空格或逗号分隔，如 transformers accelerate"
                value="${escapeHtml(state.createPackagesDraft)}"
                ${state.creatingRuntime ? "disabled" : ""}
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
                ${state.creatingRuntime ? "disabled" : ""}
              >${escapeHtml(state.createEnvDraft)}</textarea>
            </div>

            <div class="field-col">
              <label class="field-label" for="create-startup-input">启动后自动执行（Python 或 !shell）</label>
              <textarea
                id="create-startup-input"
                class="mini-textarea"
                rows="2"
                spellcheck="false"
                placeholder="例如：!git clone https://github.com/..."
                ${state.creatingRuntime ? "disabled" : ""}
              >${escapeHtml(state.createStartupCodeDraft)}</textarea>
            </div>
          </div>
        `
            : ""
        }
      </div>

      <div class="create-row create-footer">
        <button id="btn-cancel-create" class="btn btn-ghost btn-sm" ${state.creatingRuntime ? "disabled" : ""}>取消</button>
        <button id="btn-submit-create" class="btn btn-primary btn-sm" ${state.creatingRuntime ? "disabled" : ""}>
          ${
            state.creatingRuntime
              ? "正在申请实例并检测硬件..."
              : `确认创建 ${escapeHtml(state.createHwDraft)}${ref.supports_high_mem && state.createHighMemDraft ? " · High-RAM" : ""}`
          }
        </button>
      </div>
    </div>
  `;
}

export function renderOverviewTab(snap: Snapshot): string {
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
  if (!hwOpts.some((o) => o.value === state.createHwDraft)) {
    state.createHwDraft = hwOpts[0]?.value || "CPU";
  }

  const email = cloud.email || "Google Colab";
  const avatarLetter = email.slice(0, 1).toUpperCase();

  const activeHwSummary =
    cloud.assignments.length > 0
      ? cloud.assignments.map((a) => a.hardware).join(" / ")
      : "按需自动创建";

  const createFormHtml = state.showCreateForm ? renderCreateDrawer(snap, hwOpts) : "";

  const quickChips = hwOpts.slice(0, 5);
  const runtimesHtml =
    cloud.assignments.length === 0
      ? state.showCreateForm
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
                return `<button class="btn btn-secondary btn-sm" data-open-create-hw="${escapeHtml(o.value)}" ${state.creatingRuntime ? "disabled" : ""}>配置 ${escapeHtml(o.label)} <span class="btn-sub-tag">${escapeHtml(ref.vram)}</span></button>`;
              })
              .join("")}
            <button id="btn-goto-console" class="btn btn-ghost btn-sm">去控制台 →</button>
          </div>
        </div>
      `
      : `<div class="list">
          ${cloud.assignments
            .map((a) => {
              const isConfirming = state.confirmingStopEndpoint === a.endpoint;
              const isStopping = state.stoppingEndpoint === a.endpoint;
              const isRestarting =
                state.restartingEndpoint === a.endpoint ||
                (a.name && state.restartingEndpoint === a.name);
              const isProbing =
                state.probingEndpoint === a.endpoint ||
                (a.name && state.probingEndpoint === a.name);
              const kStatus = a.kernel_status || "ready";
              const idleMins = a.idle_minutes ?? 0;
              const isIdleAlert = Boolean(a.is_idle_alert);
              const kPillClass = isIdleAlert
                ? "pill-danger"
                : kStatus === "busy"
                ? "pill-warn"
                : kStatus === "idle"
                ? "pill-ok"
                : "pill-muted";
              const idleSuffix =
                kStatus !== "busy" && idleMins >= 1 ? ` · ${idleMins}m` : "";
              const kLabel = isIdleAlert
                ? `已空闲 ${idleMins} 分钟 · 建议停机`
                : kStatus === "busy"
                ? `执行中${a.running_task ? ` · ${a.running_task}` : ""}`
                : kStatus === "idle"
                ? `内核空闲${idleSuffix}`
                : `已分配${idleSuffix}`;
              const targetKey = a.name || a.endpoint;
              const isCopied = state.copiedKey === a.endpoint;

              const rtRate =
                a.rate_hourly !== null && a.rate_hourly !== undefined
                  ? `${a.rate_source === "live" ? "" : "~"}${a.rate_hourly.toFixed(2)} CU/hr`
                  : null;
              const driveJob = a.drive_mount_job || state.driveMountJobs[a.endpoint] || null;
              const isDriveBusy = state.driveMountBusyEndpoint === a.endpoint;
              const isAwaitingDriveAuth =
                driveJob && !driveJob.finished && driveJob.status === "awaiting_auth";
              const isDriveMounting =
                driveJob &&
                !driveJob.finished &&
                (driveJob.status === "starting" || driveJob.status === "mounting");
              const driveMountedPath = a.drive_mounted || null;

              return `
                <div class="runtime-card ${hardwareAccentClass(a.hardware)} ${isIdleAlert ? "runtime-card-idle-alert" : ""}">
                  <div class="runtime-head">
                    <div class="item-top">
                      <span class="hw-badge ${hardwareBadgeClass(a.hardware)}">${escapeHtml(a.hardware)}</span>
                      <span class="item-title">${escapeHtml(a.name || a.endpoint)}</span>
                      <span class="tag">${escapeHtml(a.shape)}</span>
                      ${rtRate ? `<span class="tag">${escapeHtml(rtRate)}</span>` : ""}
                      ${driveMountedPath ? `<span class="tag tag-drive-mounted" title="Google Drive 已挂载到 ${escapeHtml(driveMountedPath)}/MyDrive">Drive 已挂载</span>` : ""}
                    </div>
                    <span class="pill ${kPillClass}">${escapeHtml(kLabel)}</span>
                  </div>

                  ${
                    isAwaitingDriveAuth && driveJob
                      ? `
                    <div class="drive-mount-bar">
                      <div class="drive-mount-text">
                        <strong>等待 Google Drive 授权确认</strong>
                        <span>已打开官方授权页，请选择 <code>${escapeHtml(driveJob.account_email || cloud.email || "当前账号")}</code> 点击「Continue / 允许」（无需复制代码），完成后点右侧按钮：</span>
                      </div>
                      <div class="controls">
                        <button type="button" class="btn btn-primary btn-sm" data-confirm-drive="${escapeHtml(driveJob.job_id)}" data-drive-ep="${escapeHtml(a.endpoint)}" ${isDriveBusy ? "disabled" : ""}>
                          ${isDriveBusy ? "正在挂载..." : "我已允许，完成挂载"}
                        </button>
                        ${
                          driveJob.auth_url
                            ? `<button type="button" class="btn btn-secondary btn-sm" data-reopen-drive-auth="${escapeHtml(driveJob.auth_url)}">重新打开授权页</button>`
                            : ""
                        }
                        <button type="button" class="btn btn-ghost btn-sm" data-cancel-drive="${escapeHtml(driveJob.job_id)}" data-drive-ep="${escapeHtml(a.endpoint)}" ${isDriveBusy ? "disabled" : ""}>取消</button>
                      </div>
                    </div>
                  `
                      : isDriveMounting && driveJob
                      ? `
                    <div class="drive-mount-bar">
                      <div class="drive-mount-text">
                        <strong>正在挂载 Google Drive…</strong>
                        <span>${escapeHtml(driveJob.message || `目标路径 ${driveJob.mount_path}`)}</span>
                      </div>
                      <button type="button" class="btn btn-ghost btn-sm" data-cancel-drive="${escapeHtml(driveJob.job_id)}" data-drive-ep="${escapeHtml(a.endpoint)}" ${isDriveBusy ? "disabled" : ""}>取消</button>
                    </div>
                  `
                      : ""
                  }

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
                            <button class="btn btn-ghost btn-sm" data-open-files="${escapeHtml(targetKey)}" title="查看此服务器上的 /content 文件列表">
                              ${ICONS.folder}<span>文件</span>
                            </button>
                            ${
                              driveMountedPath
                                ? `<button class="btn btn-ghost btn-sm" data-open-drive-files="${escapeHtml(targetKey)}" data-drive-path="${escapeHtml(`${driveMountedPath}/MyDrive`)}" title="在文件浏览器打开 Google Drive (${escapeHtml(driveMountedPath)}/MyDrive)">
                                    ${ICONS.drive}<span>云盘</span>
                                  </button>`
                                : `<button class="btn btn-ghost btn-sm" data-mount-drive="${escapeHtml(targetKey)}" data-drive-ep="${escapeHtml(a.endpoint)}" ${isDriveBusy || isAwaitingDriveAuth || isDriveMounting ? "disabled" : ""} title="使用 Colab 官方协议一键挂载 Google Drive 到 /content/drive">
                                    ${ICONS.drive}<span>${isDriveBusy || isDriveMounting ? "挂载中..." : isAwaitingDriveAuth ? "待授权" : "挂载 Drive"}</span>
                                  </button>`
                            }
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
  const pricingSourceLabel = pm?.source === "remote" ? "远端同步" : "内置参考";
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
        <button id="btn-refresh-pricing" class="btn btn-ghost btn-sm ${state.isRefreshingPricing ? "is-spinning" : ""}" ${state.isRefreshingPricing ? "disabled" : ""} title="立即从 Colab 与远端同步最新机型及计费速率">
          ${ICONS.refresh}<span>${state.isRefreshingPricing ? "刷新中..." : "刷新机型与费率"}</span>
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
    const shortDate = nextExp.expires_at.slice(5);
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

  const alerts = snap.alerts;
  const alertItems: string[] = [];
  if (alerts?.low_balance?.active && alerts.low_balance.balance !== null) {
    alertItems.push(`
      <div class="alert-banner alert-danger">
        <div class="alert-banner-text">
          ${ICONS.alert}
          <span><strong>余额预警：</strong>当前仅剩 <strong>${alerts.low_balance.balance.toFixed(2)} CU</strong>（≤ 预警阈值 ${alerts.low_balance.threshold} CU）</span>
        </div>
        <button id="btn-alert-settings" class="link-btn">调整阈值</button>
      </div>
    `);
  }
  for (const idleItem of alerts?.idle_runtimes || []) {
    const lbl = idleItem.name || idleItem.endpoint;
    const rateNote =
      idleItem.rate_hourly != null && idleItem.rate_hourly > 0
        ? `（约 ${idleItem.rate_hourly.toFixed(2)} CU/hr 计费中）`
        : "";
    alertItems.push(`
      <div class="alert-banner alert-warn">
        <div class="alert-banner-text">
          ${ICONS.alert}
          <span><strong>闲置提醒：</strong><code>${escapeHtml(lbl)}</code> (${escapeHtml(idleItem.hardware)}) 已空闲 <strong>${idleItem.idle_minutes} 分钟</strong>${escapeHtml(rateNote)}</span>
        </div>
        <button class="btn btn-outline-danger btn-sm" data-ask-stop="${escapeHtml(idleItem.endpoint)}">停止实例</button>
      </div>
    `);
  }
  const alertsHtml =
    alertItems.length > 0
      ? `<div class="alerts-stack">${alertItems.join("")}</div>`
      : "";

  return `
    <section class="card">
      <div class="card-head">
        <div class="account-chip">
          <span class="avatar">${escapeHtml(avatarLetter)}</span>
          <div>
            <div class="card-title">算力配额概览</div>
            <div class="tiny-label">${escapeHtml(cloud.account_label ? `${cloud.account_label} · ${email}` : email)}</div>
          </div>
        </div>
        <span class="tiny-label">${state.pollIntervalSeconds > 0 ? `自动 ${state.pollIntervalSeconds}s` : "手动刷新"}</span>
      </div>

      ${cloud.error ? `<div class="inline-error">${escapeHtml(cloud.error)}</div>` : ""}
      ${alertsHtml}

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
        <button id="btn-toggle-create" class="btn btn-primary btn-sm" ${state.creatingRuntime ? "disabled" : ""}>
          ${state.showCreateForm ? "收起配置" : `${ICONS.plus}<span>新建服务器</span>`}
        </button>
      </div>
      ${createFormHtml}
      ${runtimesHtml}
    </section>
  `;
}
