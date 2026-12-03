import { ICONS } from "../constants.js";
import {
  buildCombinedOutput,
  buildHardwareOptions,
  escapeHtml,
  getHardwareRef,
  hardwareBadgeClass,
  state,
} from "../store.js";
import type { Snapshot } from "../types.js";

function renderConsoleOutput(): string {
  if (state.lastExecError) {
    return `<div class="inline-error">${escapeHtml(state.lastExecError)}</div>`;
  }
  if (!state.lastExecResult) {
    return `
      <div class="terminal-empty">
        运行结果、标准输出与 Matplotlib 图表将显示在这里。同一会话内的变量与导入会持续保留。
      </div>
    `;
  }

  const r = state.lastExecResult;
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
          <button id="btn-copy-output" class="link-btn">${state.copiedKey === "console_out" ? "已复制" : "复制"}</button>
          <button id="btn-clear-output" class="link-btn">清空</button>
        </div>
      </div>
      <pre class="console-pre">${escapeHtml(combined)}</pre>
      ${imgsHtml}
    </div>
  `;
}

export function renderConsoleTab(snap: Snapshot): string {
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
          return `<option value="${escapeHtml(val)}" ${state.consoleTarget === val ? "selected" : ""}>${escapeHtml(label)}</option>`;
        })
        .join("")}</optgroup>`
    );
  }
  targetOptions.push(
    `<optgroup label="无匹配实例时自动新建">${hwOpts
      .map((o) => {
        const val = `auto:${o.value}`;
        const ref = getHardwareRef(snap, o.value);
        return `<option value="${escapeHtml(val)}" ${state.consoleTarget === val ? "selected" : ""}>自动新建 ${escapeHtml(o.label)} (${escapeHtml(ref.vram)})</option>`;
      })
      .join("")}</optgroup>`
  );

  const isAutoTarget = state.consoleTarget.startsWith("auto:");

  return `
    <section class="card console-card">
      <div class="console-target-bar">
        <div class="console-target-left">
          <span class="tiny-label">执行目标</span>
          <select id="console-target-select" class="select-input select-grow" ${state.consoleRunning ? "disabled" : ""}>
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
        >${escapeHtml(state.consoleCode)}</textarea>
      </div>

      <div class="create-row create-footer">
        <button id="btn-clear-code" class="btn btn-ghost btn-sm" ${state.consoleRunning ? "disabled" : ""}>清空代码</button>
        <button id="btn-run-console" class="btn btn-primary btn-sm" ${state.consoleRunning ? "disabled" : ""}>
          ${state.consoleRunning ? "正在云端执行..." : `${ICONS.play}<span>运行代码</span>`}
        </button>
      </div>

      ${renderConsoleOutput()}
    </section>
  `;
}
