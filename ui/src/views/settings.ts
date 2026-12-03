import { ICONS } from "../constants.js";
import {
  buildHardwareOptions,
  escapeHtml,
  formatLocalTime,
  state,
} from "../store.js";
import type { Snapshot } from "../types.js";

export function renderSettingsPanel(snap: Snapshot): string {
  const hwOpts = buildHardwareOptions(snap);
  const upd = snap.update;
  const dayOpts = [
    `<option value="0" ${state.settingsBillingDayDraft === 0 ? "selected" : ""}>自动检测（下次到账记录）</option>`,
    ...Array.from({ length: 31 }, (_, i) => i + 1).map(
      (d) =>
        `<option value="${d}" ${state.settingsBillingDayDraft === d ? "selected" : ""}>每月 ${d} 日</option>`
    ),
  ].join("");

  const grantPresets = [100, 200, 500];
  if (!grantPresets.includes(state.settingsMonthlyGrantDraft)) {
    grantPresets.push(state.settingsMonthlyGrantDraft);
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
            <select id="set-poll-select" class="select-input" ${state.savingSettings ? "disabled" : ""}>
              ${pollOptions
                .map(
                  (p) =>
                    `<option value="${p.val}" ${state.settingsPollDraft === p.val ? "selected" : ""}>${escapeHtml(p.label)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field-col">
            <label class="field-label" for="set-hw-select">默认新建机型</label>
            <select id="set-hw-select" class="select-input" ${state.savingSettings ? "disabled" : ""}>
              ${hwOpts
                .map(
                  (o) =>
                    `<option value="${escapeHtml(o.value)}" ${state.settingsDefaultHwDraft === o.value ? "selected" : ""}>${escapeHtml(o.label)}</option>`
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
            <select id="set-billing-day" class="select-input" ${state.savingSettings ? "disabled" : ""}>
              ${dayOpts}
            </select>
          </div>
          <div class="field-col">
            <label class="field-label" for="set-monthly-grant">每月发放额度</label>
            <select id="set-monthly-grant" class="select-input" ${state.savingSettings ? "disabled" : ""}>
              ${grantPresets
                .map(
                  (u) =>
                    `<option value="${u}" ${state.settingsMonthlyGrantDraft === u ? "selected" : ""}>+${u} CU / 月</option>`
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
          placeholder="留空使用默认 GitHub 源；填 off 禁用远端同步；或填 https:// 自定义 JSON 镜像"
          value="${escapeHtml(state.settingsPricingUrlDraft)}"
          ${state.savingSettings ? "disabled" : ""}
        />
      </div>

      <div class="settings-group">
        <div class="card-head">
          <div class="item-top">
            <span class="settings-group-title">版本与更新</span>
            <span class="tag">v${escapeHtml(upd?.current_version || "0.4.0")}</span>
            ${updateStatusHtml}
          </div>
          <button id="btn-check-update" class="btn btn-secondary btn-sm" ${state.checkingUpdate ? "disabled" : ""}>
            ${state.checkingUpdate ? "检查中..." : "立即检查更新"}
          </button>
        </div>
        <label class="checkbox-label">
          <input id="set-auto-update" type="checkbox" ${state.settingsAutoUpdateDraft ? "checked" : ""} ${state.savingSettings ? "disabled" : ""} />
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
            <button id="btn-reset-observed" class="btn btn-ghost btn-sm" ${state.savingSettings ? "disabled" : ""}>
              重置实测费率缓存
            </button>
            ${
              state.confirmingSignOut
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
        <button id="btn-cancel-settings" class="btn btn-ghost btn-sm" ${state.savingSettings ? "disabled" : ""}>取消</button>
        <button id="btn-save-settings" class="btn btn-primary btn-sm" ${state.savingSettings ? "disabled" : ""}>
          ${state.savingSettings ? "保存中..." : "保存设置"}
        </button>
      </div>
    </section>
  `;
}

export function renderUpdatePopup(snap: Snapshot | null): string {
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
          ${state.dismissingUpdate ? "disabled" : ""}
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
          ${state.copiedKey === "update_cmd" ? "已复制命令 ✓" : "复制更新命令"}
        </button>
        <button id="btn-popup-dismiss" class="link-btn" data-dismiss-ver="${escapeHtml(latest)}" ${state.dismissingUpdate ? "disabled" : ""}>
          忽略
        </button>
      </div>
    </aside>
  `;
}
