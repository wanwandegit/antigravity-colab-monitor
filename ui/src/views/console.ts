import { ICONS } from "../constants.js";
import {
  buildCombinedOutput,
  buildHardwareOptions,
  escapeHtml,
  formatBytes,
  formatLocalTime,
  getHardwareRef,
  hardwareBadgeClass,
  state,
} from "../store.js";
import type { Snapshot } from "../types.js";

function renderConsoleOutput(): string {
  if (state.lastExecError && !state.consoleRunning) {
    return `<div class="inline-error">${escapeHtml(state.lastExecError)}</div>`;
  }
  if (!state.lastExecResult && !state.consoleRunning) {
    return `
      <div class="terminal-empty">
        运行结果、实时流式日志与 Matplotlib 图表将显示在这里。长任务运行中可随时点击「中断执行」，同一会话内的变量与导入会持续保留。
      </div>
    `;
  }

  const r = state.lastExecResult;
  const combined = r
    ? buildCombinedOutput(r)
    : state.consoleJobStatus === "starting"
    ? "正在连接/预热云端内核，准备实时流式输出…"
    : "等待云端输出…";

  const isRunning = state.consoleRunning;
  const isInterrupted = !isRunning && state.consoleJobStatus === "interrupted";
  const pillClass = isRunning
    ? "pill-warn"
    : isInterrupted
    ? "pill-warn"
    : r?.ok
    ? "pill-ok"
    : "pill-danger";
  const pillLabel = isRunning
    ? state.consoleInterrupting
      ? "正在中断…"
      : state.consoleJobStatus === "starting"
      ? "连接内核中…"
      : "实时输出中"
    : isInterrupted
    ? "已中断执行"
    : r?.ok
    ? "执行成功"
    : "执行出错";

  const hw = r?.hardware || "CPU";
  const sess = r?.session || "初始化中";
  const elapsed = isRunning ? state.consoleJobElapsed : r?.elapsed_seconds ?? 0;

  const imgsHtml =
    r?.image_previews && r.image_previews.length > 0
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
          <span id="console-live-pill" class="pill ${pillClass}">
            ${isRunning ? `<span class="pulse-dot pulse-warn"></span>` : ""}${escapeHtml(pillLabel)}
          </span>
          <span class="hw-badge ${hardwareBadgeClass(hw)}">${escapeHtml(hw)}</span>
          <span id="console-live-meta" class="tiny-label">${escapeHtml(sess)} · ${elapsed.toFixed(1)}s</span>
          ${r?.auto_created ? `<span class="tag">已自动建机</span>` : ""}
        </div>
        <div class="controls">
          <button
            id="btn-jump-bottom"
            type="button"
            class="link-btn"
            ${state.consolePinBottom ? "hidden" : ""}
            title="滚动到最新输出并恢复自动跟随底部"
          >回到底部</button>
          ${
            !isRunning && r
              ? `<button id="btn-copy-output" class="link-btn">${state.copiedKey === "console_out" ? "已复制" : "复制"}</button>
                 <button id="btn-clear-output" class="link-btn">清空</button>`
              : ""
          }
        </div>
      </div>
      <pre id="console-live-pre" class="console-pre">${escapeHtml(combined)}</pre>
      ${imgsHtml}
    </div>
  `;
}

function renderConsoleHistory(snap: Snapshot): string {
  const history = snap.console_history || [];
  const limit = snap.preferences?.console_history_limit ?? 10;

  return `
    <div class="history-section">
      <div class="history-head">
        <button id="btn-toggle-history" class="advanced-toggle history-toggle" type="button">
          ${ICONS.history}
          <span>执行历史 (${history.length}/${limit})</span>
          <span class="tiny-label">${state.showConsoleHistory ? "收起" : "展开"}</span>
        </button>
        <div class="controls">
          ${
            history.length > 0
              ? `<button id="btn-clear-history" class="link-btn" type="button">清空历史</button>`
              : ""
          }
          <button id="btn-history-settings" class="link-btn" type="button">修改条数</button>
        </div>
      </div>
      ${
        state.showConsoleHistory
          ? history.length === 0
            ? `<div class="tiny-label history-empty">暂无执行记录。每次在控制台运行代码后会自动保存在这里，点击可一键回填。</div>`
            : `<div class="history-list">
                ${history
                  .map((h, idx) => {
                    const firstLine = (h.code || "").trim().split(/\r?\n/)[0] || "";
                    const preview =
                      firstLine.length > 72 ? `${firstLine.slice(0, 72)}…` : firstLine;
                    return `
                      <button
                        type="button"
                        class="history-item"
                        data-load-history="${idx}"
                        title="点击回填此段代码到编辑器"
                      >
                        <div class="history-item-top">
                          <span class="history-dot ${h.ok ? "dot-ok" : "dot-danger"}"></span>
                          <span class="hw-badge ${hardwareBadgeClass(h.hardware)}">${escapeHtml(h.hardware)}</span>
                          <code class="history-code">${escapeHtml(preview)}</code>
                          <span class="tiny-label history-meta">${escapeHtml(formatLocalTime(h.timestamp))}${h.elapsed_seconds != null ? ` · ${h.elapsed_seconds}s` : ""}</span>
                        </div>
                        ${
                          h.output_preview
                            ? `<div class="history-out">${escapeHtml(h.output_preview)}</div>`
                            : ""
                        }
                      </button>
                    `;
                  })
                  .join("")}
              </div>`
          : ""
      }
    </div>
  `;
}

function resolveActiveFileSession(snap: Snapshot): string | null {
  if (state.consoleTarget.startsWith("session:")) {
    return state.consoleTarget.slice("session:".length);
  }
  const first = snap.cloud.assignments?.[0];
  return first ? first.name || first.endpoint : null;
}

function renderFileBrowserCard(snap: Snapshot): string {
  const activeSession = resolveActiveFileSession(snap);
  const curPath = state.filesPath || "/content";
  const canGoUp = curPath !== "/" && curPath !== "/content" && curPath.includes("/");
  const isLoadedForCurrent =
    activeSession && state.filesSession === activeSession && !state.filesError;

  let bodyHtml = "";
  if (!activeSession) {
    bodyHtml = `<div class="tiny-label files-empty">当前没有运行中的云端服务器。先在上方运行代码或在概览页新建实例后，即可浏览、上传与下载服务器 <code>/content</code> 目录文件。</div>`;
  } else if (!state.showFileBrowser) {
    bodyHtml = `<div class="tiny-label files-empty">点击右侧「浏览文件」实时查看实例 <code>${escapeHtml(activeSession)}</code> 上的目录文件，支持上传文件、下载权重/日志与删除。</div>`;
  } else {
    const entries = [...(state.filesEntries || [])].sort((a, b) => {
      if (a.type === "directory" && b.type !== "directory") return -1;
      if (a.type !== "directory" && b.type === "directory") return 1;
      return a.name.localeCompare(b.name);
    });

    const listHtml = state.filesLoading
      ? `<div class="tiny-label files-empty">正在读取 <code>${escapeHtml(curPath)}</code>...</div>`
      : state.filesError
      ? `<div class="inline-error">${escapeHtml(state.filesError)}</div>`
      : !isLoadedForCurrent && entries.length === 0
      ? `<div class="tiny-label files-empty">点击「刷新」加载服务器目录。</div>`
      : entries.length === 0
      ? `<div class="tiny-label files-empty">当前目录 <code>${escapeHtml(curPath)}</code> 为空。</div>`
      : `<div class="files-list">
          ${entries
            .map((e) => {
              const base = curPath.endsWith("/") ? curPath.slice(0, -1) : curPath;
              const fullPath = `${base}/${e.name}`;
              const isDir = e.type === "directory";
              const isConfirming = state.confirmingDeleteFile === fullPath;
              const isDeleting = state.deletingFile === fullPath;
              const isDownloading = state.filesDownloadingPath === fullPath;
              const isCopied = state.copiedKey === `path:${fullPath}`;
              return `
                <div class="file-row">
                  <div class="file-row-main">
                    ${
                      isDir
                        ? `<button type="button" class="file-name-btn is-dir" data-open-dir="${escapeHtml(fullPath)}">${ICONS.folder}<span>${escapeHtml(e.name)}/</span></button>`
                        : `<span class="file-name-label">${ICONS.file}<span>${escapeHtml(e.name)}</span></span>`
                    }
                    ${
                      !isDir && e.size != null
                        ? `<span class="tiny-label file-size">${escapeHtml(formatBytes(e.size))}</span>`
                        : ""
                    }
                  </div>
                  <div class="controls">
                    <button
                      type="button"
                      class="icon-inline-btn"
                      data-download-file="${escapeHtml(fullPath)}"
                      title="${isDir ? "打包下载此目录到本机" : "下载此文件到本机"}"
                      ${isDownloading ? "disabled" : ""}
                    >
                      ${isDownloading ? `<span class="tiny-label">下载中…</span>` : ICONS.download}
                    </button>
                    <button type="button" class="icon-inline-btn" data-copy-path="${escapeHtml(fullPath)}" title="复制远程路径">
                      ${isCopied ? ICONS.check : ICONS.copy}
                    </button>
                    ${
                      !isDir
                        ? isDeleting
                          ? `<span class="tiny-label">删除中...</span>`
                          : isConfirming
                          ? `
                            <button type="button" class="btn btn-danger btn-sm" data-confirm-del-file="${escapeHtml(fullPath)}">确认</button>
                            <button type="button" class="btn btn-ghost btn-sm" data-cancel-del-file="1">取消</button>
                          `
                          : `<button type="button" class="icon-inline-btn icon-danger-btn" data-ask-del-file="${escapeHtml(fullPath)}" title="删除云端文件">${ICONS.trash}</button>`
                        : ""
                    }
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>`;

    const pathUploadHtml = state.filesShowPathUpload
      ? `
        <div class="files-transfer-box">
          <div class="tiny-label">按本机路径上传（适合 >20MB 大文件或整个文件夹）：</div>
          <div class="auth-row">
            <input
              id="files-local-path-input"
              class="code-input"
              type="text"
              placeholder="输入本机文件或文件夹绝对路径，如 D:\\data\\train.csv"
              value="${escapeHtml(state.filesLocalUploadDraft)}"
              ${state.filesUploading ? "disabled" : ""}
            />
            <button id="btn-files-submit-path-upload" class="btn btn-primary btn-sm" type="button" ${state.filesUploading ? "disabled" : ""}>
              ${state.filesUploading ? "上传中…" : "上传到此目录"}
            </button>
          </div>
        </div>
      `
      : "";

    const downloadedBannerHtml = state.filesLastDownloaded
      ? `
        <div class="files-downloaded-bar">
          <span class="tiny-label">已保存到：<code>${escapeHtml(state.filesLastDownloaded)}</code></span>
          <button id="btn-copy-downloaded-path" class="link-btn" type="button">
            ${state.copiedKey === "dl_path" ? "已复制" : "复制路径"}
          </button>
        </div>
      `
      : "";

    bodyHtml = `
      <div class="files-toolbar">
        <div class="files-path-bar">
          <code class="files-path-code">${escapeHtml(curPath)}</code>
          ${
            canGoUp
              ? `<button id="btn-files-up" class="link-btn" type="button">返回上级</button>`
              : ""
          }
          ${
            curPath !== "/content"
              ? `<button id="btn-files-root" class="link-btn" type="button">回 /content</button>`
              : ""
          }
        </div>
        <div class="controls">
          <input id="files-upload-input" type="file" hidden />
          <button id="btn-files-pick-upload" class="btn btn-secondary btn-sm" type="button" ${state.filesUploading ? "disabled" : ""} title="选择本机文件上传到当前目录（≤20MB）">
            ${ICONS.upload}<span>${state.filesUploading ? "上传中…" : "上传文件"}</span>
          </button>
          <button id="btn-files-toggle-path-upload" class="btn btn-ghost btn-sm" type="button" title="按本机路径上传大文件或整个文件夹">
            <span>${state.filesShowPathUpload ? "收起路径上传" : "大文件/目录"}</span>
          </button>
          <button id="btn-files-refresh" class="btn btn-ghost btn-sm ${state.filesLoading ? "is-spinning" : ""}" ${state.filesLoading ? "disabled" : ""} type="button">
            ${ICONS.refresh}<span>刷新</span>
          </button>
        </div>
      </div>
      ${pathUploadHtml}
      <div class="files-dl-dir-row">
        <span class="tiny-label">下载保存目录：</span>
        <input
          id="files-download-dir-input"
          class="code-input files-dl-input"
          type="text"
          placeholder="留空默认保存到系统 Downloads 目录"
          value="${escapeHtml(state.filesDownloadDirDraft)}"
        />
      </div>
      ${downloadedBannerHtml}
      ${listHtml}
    `;
  }

  return `
    <section class="card files-card">
      <div class="card-head">
        <div class="item-top">
          ${ICONS.folder}
          <span class="card-title">云端文件浏览器</span>
          ${activeSession ? `<span class="tag">${escapeHtml(activeSession)}</span>` : ""}
        </div>
        ${
          activeSession
            ? `<button id="btn-toggle-files" class="btn btn-secondary btn-sm" type="button">
                ${state.showFileBrowser ? "收起文件" : "浏览文件"}
              </button>`
            : ""
        }
      </div>
      ${bodyHtml}
    </section>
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
        <div class="controls">
          ${
            state.consoleRunning
              ? `<button id="btn-interrupt-console" class="btn btn-danger btn-sm" ${state.consoleInterrupting ? "disabled" : ""}>
                  ${ICONS.stop}<span>${state.consoleInterrupting ? "正在中断…" : "中断执行"}</span>
                </button>`
              : ""
          }
          <button id="btn-run-console" class="btn btn-primary btn-sm" ${state.consoleRunning ? "disabled" : ""}>
            ${state.consoleRunning ? "实时运行中..." : `${ICONS.play}<span>运行代码</span>`}
          </button>
        </div>
      </div>

      ${renderConsoleOutput()}
      ${renderConsoleHistory(snap)}
    </section>

    ${renderFileBrowserCard(snap)}
  `;
}
