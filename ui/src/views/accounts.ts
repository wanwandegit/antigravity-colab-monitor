import { ICONS } from "../constants.js";
import { escapeHtml, state } from "../store.js";
import type { AccountSummaryItem, Snapshot } from "../types.js";

function shortEmail(email: string): string {
  const clean = (email || "").trim();
  const at = clean.indexOf("@");
  if (at > 0 && clean.length > 22) {
    return `${clean.slice(0, Math.min(at, 12))}…${clean.slice(at)}`;
  }
  return clean || "已登录";
}

function accountDisplayName(acc: { label?: string | null; email?: string | null; id?: string | null }): string {
  const lbl = (acc.label || "").trim();
  if (lbl) return lbl;
  return shortEmail(acc.email || acc.id || "");
}

export function renderAccountTrigger(snap: Snapshot | null): string {
  if (!snap) return "";
  const accts = snap.accounts;
  const count = accts?.count ?? 0;
  if (!snap.cloud.authenticated && count === 0) return "";

  const activeItem = accts?.items?.find((a) => a.active);
  const label = activeItem
    ? accountDisplayName(activeItem)
    : accountDisplayName({
        label: snap.cloud.account_label,
        email: snap.cloud.email,
        id: snap.cloud.account_id,
      });

  const otherActive = accts?.other_active_count ?? 0;
  const countBadge = count > 1 ? `<span class="account-count-badge">${count}</span>` : "";
  const burnDot =
    otherActive > 0
      ? `<span class="account-burn-dot" title="其他账号有 ${otherActive} 台运行中实例"></span>`
      : "";

  return `
    <button
      id="btn-account-switcher"
      class="btn btn-secondary btn-sm account-pill ${state.showAccountDrawer ? "account-pill-open" : ""}"
      title="切换或管理已连接的 Google Colab 账号"
    >
      ${ICONS.user}
      <span class="account-pill-label">${escapeHtml(label)}</span>
      ${countBadge}
      ${burnDot}
      ${ICONS.chevronDown}
    </button>
  `;
}

export function renderOtherAccountsBurnBanner(snap: Snapshot | null): string {
  const accts = snap?.accounts;
  if (!accts || accts.other_active_count <= 0) return "";
  const burning = accts.other_burning_accounts || [];
  const first = burning[0];
  const summaryParts = burning.map((b) => {
    const name = b.label ? `${b.label} (${b.email})` : b.email;
    const ratePart = b.rate_hourly > 0 ? ` · ${b.rate_hourly.toFixed(2)} CU/hr` : "";
    return `${name}：${b.assignments_count} 台${ratePart}`;
  });
  const totalRateStr =
    accts.other_rate_hourly > 0
      ? `（合计约 ${accts.other_rate_hourly.toFixed(2)} CU/hr）`
      : "";

  return `
    <div class="alert-banner alert-warn other-burn-banner">
      <div class="alert-banner-text">
        ${ICONS.alert}
        <span>
          <strong>其他账号有 ${accts.other_active_count} 台运行中实例${totalRateStr}</strong>：${escapeHtml(summaryParts.join("；"))}
        </span>
      </div>
      ${
        first
          ? `<button class="btn btn-secondary btn-sm" data-switch-account="${escapeHtml(first.id)}" ${state.switchingAccountId ? "disabled" : ""}>
              ${state.switchingAccountId === first.id ? "切换中..." : "切换过去查看"}
            </button>`
          : ""
      }
    </div>
  `;
}

function renderAccountRow(acc: AccountSummaryItem): string {
  const isRenaming = state.renamingAccountId === acc.id;
  const isConfirmingRemove = state.confirmingRemoveAccountId === acc.id;
  const isBusy =
    state.switchingAccountId === acc.id || state.removingAccountId === acc.id;

  const balText =
    typeof acc.balance === "number" ? `${acc.balance.toFixed(1)} CU` : "-- CU";
  const isBurning = acc.assignments_count > 0 || acc.rate_hourly > 0;
  const statusPill = acc.error
    ? `<span class="pill pill-danger" title="${escapeHtml(acc.error)}">状态异常</span>`
    : isBurning
    ? `<span class="pill pill-warn"><span class="pulse-dot pulse-warn"></span>${acc.assignments_count} 台 · ${acc.rate_hourly.toFixed(2)}/hr</span>`
    : `<span class="pill pill-ok">空闲</span>`;

  if (isRenaming) {
    return `
      <div class="account-row ${acc.active ? "account-row-active" : ""}">
        <div class="account-rename-form">
          <input
            id="rename-account-input"
            class="code-input"
            type="text"
            maxlength="32"
            placeholder="输入账号备注（如：主号 / 工作号 / Pro+，留空清除）"
            value="${escapeHtml(state.renameAccountDraft)}"
          />
          <button class="btn btn-primary btn-sm" data-save-rename="${escapeHtml(acc.id)}">保存</button>
          <button class="btn btn-ghost btn-sm" id="btn-cancel-rename-account">取消</button>
        </div>
      </div>
    `;
  }

  return `
    <div class="account-row ${acc.active ? "account-row-active" : ""}">
      <div class="account-row-main">
        <div class="account-row-title">
          <span class="account-name">${escapeHtml(acc.label || acc.email)}</span>
          ${acc.active ? `<span class="tag tag-active-account">当前</span>` : ""}
          ${statusPill}
        </div>
        <div class="account-row-meta">
          ${acc.label ? `<span>${escapeHtml(acc.email)}</span><span>·</span>` : ""}
          <span>余额 <strong>${balText}</strong></span>
        </div>
      </div>
      <div class="account-row-actions">
        ${
          !acc.active
            ? `<button class="btn btn-primary btn-sm" data-switch-account="${escapeHtml(acc.id)}" ${isBusy ? "disabled" : ""}>
                ${state.switchingAccountId === acc.id ? "切换中..." : "切换"}
              </button>`
            : ""
        }
        <button class="btn btn-ghost btn-sm" data-start-rename="${escapeHtml(acc.id)}" data-current-label="${escapeHtml(acc.label || "")}" ${isBusy ? "disabled" : ""}>
          改备注
        </button>
        ${
          isConfirmingRemove
            ? `
              <button class="btn btn-danger btn-sm" data-confirm-remove-account="${escapeHtml(acc.id)}" ${isBusy ? "disabled" : ""}>
                ${state.removingAccountId === acc.id ? "移除中..." : "确认移除"}
              </button>
              <button class="btn btn-ghost btn-sm" id="btn-cancel-remove-account">取消</button>
            `
            : `<button class="btn btn-outline-danger btn-sm" data-ask-remove-account="${escapeHtml(acc.id)}" ${isBusy ? "disabled" : ""}>
                移除
              </button>`
        }
      </div>
    </div>
  `;
}

export function renderAccountDrawer(snap: Snapshot | null): string {
  if (!state.showAccountDrawer || !snap) return "";
  const items = snap.accounts?.items || [];

  const addPanelHtml = state.showAddAccountForm
    ? `
      <div class="account-add-panel">
        <div class="account-add-head">
          <span class="settings-group-title">添加新的 Google Colab 账号</span>
          <button id="btn-cancel-add-account" class="btn btn-ghost btn-sm">收起</button>
        </div>
        <div class="tiny-label">
          授权页会提示选择 Google 账号；在权限确认页请记得勾选<strong>「全选」</strong>。凭证按账号分槽安全保存在本地系统凭据管理器中。
        </div>
        <div class="field-col">
          <label class="field-label" for="add-account-label-input">账号备注（可选）</label>
          <div class="auth-row">
            <input
              id="add-account-label-input"
              class="code-input"
              type="text"
              maxlength="32"
              placeholder="例如：工作号 / 学校号 / AI Ultra（不填则显示邮箱）"
              value="${escapeHtml(state.addAccountLabelDraft)}"
              ${state.authBusy ? "disabled" : ""}
            />
            <button id="btn-add-begin-auth" class="btn ${state.authUrl ? "btn-secondary" : "btn-primary"} btn-sm" ${state.authBusy ? "disabled" : ""}>
              ${
                state.authBusy && !state.authUrl
                  ? "生成链接中..."
                  : state.authUrl
                  ? "重新生成授权页"
                  : "1. 打开 Google 授权页"
              }
            </button>
            ${
              state.authUrl
                ? `<button id="btn-add-reopen-auth" class="btn btn-ghost btn-sm">重新打开</button>`
                : ""
            }
          </div>
        </div>
        ${
          state.authUrl
            ? `
          <div class="auth-url-box">
            <div class="tiny-label">若浏览器未自动打开，可复制下方链接：</div>
            <div class="auth-row">
              <input class="code-input url-readonly" type="text" readonly value="${escapeHtml(state.authUrl)}" />
              <button id="btn-copy-auth-url" class="btn btn-secondary btn-sm">
                ${state.copiedKey === "auth_url" ? "已复制" : "复制"}
              </button>
            </div>
          </div>
          <div class="field-col">
            <label class="field-label" for="add-auth-code-input">2. 粘贴 Google 返回的授权码</label>
            <div class="auth-row">
              <input
                id="add-auth-code-input"
                class="code-input"
                type="text"
                placeholder="在此粘贴 4/0A... 开头的授权码"
                value="${escapeHtml(state.addAccountCodeDraft)}"
                autocomplete="off"
                ${state.authBusy ? "disabled" : ""}
              />
              <button id="btn-add-complete-auth" class="btn btn-primary btn-sm" ${state.authBusy ? "disabled" : ""}>
                ${state.authBusy ? "验证中..." : "完成添加并切换"}
              </button>
            </div>
          </div>
        `
            : ""
        }
        ${state.authError ? `<div class="inline-error">${escapeHtml(state.authError)}</div>` : ""}
      </div>
    `
    : "";

  return `
    <section class="card account-drawer">
      <div class="card-head">
        <div class="item-top">
          ${ICONS.user}
          <span class="card-title">Google Colab 账号管理</span>
          <span class="tag">${items.length} 个已连接</span>
        </div>
        <div class="controls">
          ${
            !state.showAddAccountForm
              ? `<button id="btn-open-add-account" class="btn btn-primary btn-sm">${ICONS.plus}<span>添加账号</span></button>`
              : ""
          }
          <button id="btn-close-account-drawer" class="btn btn-ghost btn-sm">收起</button>
        </div>
      </div>

      ${
        items.length > 0
          ? `<div class="account-list">${items.map(renderAccountRow).join("")}</div>`
          : `<div class="tiny-label">当前尚未连接 Google 账号。</div>`
      }

      ${addPanelHtml}
    </section>
  `;
}
