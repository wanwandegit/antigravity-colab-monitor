import { ICONS } from "../constants.js";
import { escapeHtml, state } from "../store.js";
import type { Snapshot } from "../types.js";

export function renderOnboarding(snap?: Snapshot | null): string {
  const cloudErr = snap?.cloud?.error || null;
  const hasOtherAccounts = (snap?.accounts?.count ?? 0) > 1;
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
          <button id="btn-begin-auth" class="btn btn-primary" ${state.authBusy ? "disabled" : ""}>
            ${state.authBusy && !state.authUrl ? "正在生成授权链接..." : "1. 打开 Google 授权页"}
          </button>
          ${
            state.authUrl
              ? `<button id="btn-reopen-auth" class="btn btn-ghost">重新打开</button>`
              : ""
          }
        </div>
        ${
          state.authUrl
            ? `
          <div class="auth-url-box">
            <div class="tiny-label">若浏览器未自动打开，可复制下方链接：</div>
            <div class="auth-row">
              <input class="code-input url-readonly" type="text" readonly value="${escapeHtml(state.authUrl)}" id="auth-url-input" />
              <button id="btn-copy-auth-url" class="btn btn-secondary btn-sm">
                ${state.copiedKey === "auth_url" ? "已复制" : "复制"}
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
            <button id="btn-complete-auth" class="btn btn-accent" ${state.authBusy ? "disabled" : ""}>
              ${state.authBusy ? "验证中..." : "完成授权"}
            </button>
          </div>
        `
            : ""
        }
        ${cloudErr ? `<div class="inline-error">${escapeHtml(cloudErr)}${hasOtherAccounts ? "（可在右上角账号切换器切到其他正常账号）" : ""}</div>` : ""}
        ${state.authError ? `<div class="inline-error">${escapeHtml(state.authError)}</div>` : ""}
      </div>
      <div class="tiny-label">在 Google 权限确认页请勾选<strong>「全选」</strong>。凭证通过系统凭据管理器安全存储在本地，不会上传到第三方服务器。</div>
    </section>
  `;
}
