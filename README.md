# Colab Monitor — Standalone Google Colab Plugin for Antigravity

A standalone **Antigravity Plugin + MCP App** that connects directly to Google Colab — **no VS Code required, no manual server creation needed**.

Manage Compute Units, auto-provision CPU/GPU/TPU runtimes on demand, execute Python/IPython/Shell/Jupyter Notebooks over WebSocket, sync files/folders, and monitor live burn rate right inside Antigravity's side pane or sidebar.

> 中文说明在下方 / [中文文档](#中文简介)

---

## Screenshots / 界面预览

<table>
  <tr>
    <td align="center" width="34%">
      <img src="assets/screenshots/overview.png" alt="Overview, Per-Model Billing & Live GPU Telemetry" width="100%" /><br />
      <sub><b>Overview · Per-Model Billing & Live GPU Telemetry</b><br />算力余额、90 天过期提醒、各机型计费与实时显存/内存/磁盘</sub>
    </td>
    <td align="center" width="33%">
      <img src="assets/screenshots/create-runtime.png" alt="Configurable Runtime Creation Drawer" width="100%" /><br />
      <sub><b>Configurable Runtime Creation</b><br />硬件显存/费率预览、高内存与高级启动配置</sub>
    </td>
    <td align="center" width="33%">
      <img src="assets/screenshots/direct-console.png" alt="Built-in Direct Code Console" width="100%" /><br />
      <sub><b>Built-in Direct Console</b><br />面板直连云端内核执行 Python / Shell</sub>
    </td>
  </tr>
</table>

---

## Key Features

- **Zero-VS-Code Direct Connection**: Speaks directly to Google Colab's backend assignment API, Jupyter Kernel WebSocket, and Contents REST API via [`google-colab-cli`](https://pypi.org/project/google-colab-cli/).
- **Auto-Provision & Auto-Adopt**: Running code, shell commands, notebooks, or file uploads automatically creates a Colab runtime when none is active (or seamlessly reuses/adopts any existing cloud assignment).
- **Persistent Kernel & One-Shot Mode**: Imports, variables, and loaded models persist across consecutive calls in the same session; pass `auto_stop=True` on one-shot jobs to automatically release the VM on exit.
- **Full Remote Workflow**:
  - Run inline Python/IPython (including `!shell` / `%%bash`), local `.py` scripts, bash commands, and `.ipynb` notebooks (writing cell outputs & plots back locally).
  - List, upload, download (single files or whole directories), and delete files on `/content`.
  - Install Python packages (`uv` preferred, automatic fallback to `pip`).
  - Restart remote kernels without releasing the VM, or open the exact running VM in Google Colab Web.
- **Interactive Side Pane & Sidebar Workbench**:
  - **Overview & Runtimes Tab**: Compute Units balance & progress bar, inline **90-day FIFO soonest-expiring units** indicator, live hourly burn rate warning, monthly renewal countdown (with configurable 100/200/500 CU grant), eligible GPU/TPU chips, **configurable Create Runtime drawer** (VRAM/RAM spec preview, High-RAM toggle, working dir, pre-installed packages, env vars, startup script), and **live hardware telemetry bars** (GPU model, VRAM, RAM, vCPU, `/content` disk, Python/CUDA/PyTorch) with one-click refresh / restart / web-attach / 2-step stop controls.
  - **Direct Console Tab**: Run Python or `!shell` snippets directly from the panel with `Ctrl+Enter`, quick diagnostic presets, copyable output, and inline Matplotlib image previews.
  - Adapts automatically to Antigravity Light & Dark themes.
- **Cost-Control Guardrails**: Includes agent rules (`rules/AGENTS.md`) reminding the AI to shut down idle GPU/TPU runtimes and confirm `0.00/hr` burn rate after tasks finish.

---

## Requirements

- [Antigravity](https://antigravity.google/)
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/) (recommended — automatically provisions Python 3.12+ and locked dependencies on first launch; works on Windows, macOS, and Linux)
- A Google account with Google Colab access (Colab Pro / Pro+ supported for GPU/TPU & Compute Units tracking)

---

## Installation

### Option 1: Install from Release Archive or Git Clone

Clone this repository (or unzip the release archive) directly into Antigravity's global plugins directory:

**macOS / Linux:**
```bash
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git "$HOME\.gemini\config\plugins\colab-monitor"
```

That's it! Antigravity discovers `~/.gemini/config/plugins/colab-monitor` automatically:
1. Open the **Colab Monitor** panel from Antigravity's sidebar or side pane (`+` menu), or ask Antigravity to open Colab Monitor.
2. Click **"1. 打开 Google 授权页"** to sign in with Google OAuth and paste the authorization code.
3. Start running Python, Shell commands, or `.ipynb` notebooks directly on Colab without opening VS Code.

> Because `ui/dist/dashboard.html` is pre-built and `mcp_config.json` uses `uv --directory ${PLUGIN_ROOT}/server run ...`, end users do **not** need Node.js or manual `venv` setup.

---

## Available MCP Tools

| Category | Tool | Description |
| :--- | :--- | :--- |
| **Monitor & UI** | `open_colab_monitor` | Open/update the interactive Colab Monitor side pane / sidebar workbench |
| | `get_colab_status` | Query Compute Units balance, hourly burn rate, renewal countdown, 90-day FIFO expiry, eligible accelerators with CU/hr billing rates, and active runtimes |
| | `refresh_colab_pricing` | Immediately refresh Colab's live model availability list and sync the latest remote per-model CU/hr pricing catalog |
| | `check_colab_monitor_update` | Check GitHub for a newer plugin release/version (also runs automatically in background with a bottom-right update toast) |
| | `set_billing_day` | Set monthly compute-unit grant day (`1–31`, or `0` to auto-detect) and optional monthly grant units (`100`/`200`/`500`) |
| **Execution** | `run_colab_code` | Run inline Python/IPython or a local `.py` script directly on Colab (`auto_create=True`, optional `auto_stop=True`) |
| | `run_colab_shell` | Run a bash command on the Colab VM with exact exit code, stdout, and stderr |
| | `run_colab_notebook` | Execute a local `.ipynb` notebook cell-by-cell on Colab and write outputs back to the file |
| | `install_colab_packages` | Install packages (`packages` list and/or local `requirements.txt`) on the Colab VM |
| **Files** | `colab_list_files` | List files and directories on `/content` (or any remote path) |
| | `colab_upload_file` | Upload a local file or entire folder (auto-zipped & extracted) to Colab |
| | `colab_download_file` | Download a remote file or folder from Colab to local disk |
| | `colab_delete_file` | Delete a remote file on Colab |
| **Lifecycle** | `create_colab_runtime` | Provision a new `CPU`, `T4`, `L4`, `G4`, `A100`, `H100`, `V5E1`, or `V6E1` runtime with optional High-RAM, working dir, pre-installed packages, env vars, startup snippet, and auto hardware probe |
| | `inspect_colab_runtime` | Probe live GPU model, VRAM used/total, GPU util/temp, system RAM, vCPU, `/content` disk usage, and Python / CUDA / PyTorch versions |
| | `restart_colab_kernel` | Restart the remote Python kernel (clears RAM/VRAM) without releasing the VM |
| | `stop_colab_runtime` | Shut down the kernel and release the cloud VM to stop billing |
| | `get_colab_web_url` | Get a browser URL that attaches Google Colab Web to an existing running VM |

---

## Development

### Rebuilding the UI

If you modify `ui/src/app.ts` or `ui/build.mjs`:

```bash
cd ui
npm install
npm run build
```

This bundles the MCP App into a single CSP-compliant `ui/dist/dashboard.html`.

### Running / Testing the MCP Server Locally

```bash
uv --directory server run python server.py --data-dir /tmp/colab-monitor-dev
```

---

## Privacy & Security

- Google OAuth tokens are stored **exclusively on your local machine** via your OS keyring (`keyring`: Windows Credential Manager / macOS Keychain / Linux SecretService).
- No telemetry, third-party relay servers, or hardcoded local credentials exist in this repository.
- Plugin settings (`settings.json`) and saved plot outputs are kept in `${PLUGIN_DATA}` outside the plugin source directory.

---

## 中文简介

**Colab Monitor** 是一个专为 Antigravity 打造的**免 VS Code 独立 Google Colab 插件与可视化面板**：

- **彻底脱离 VS Code**：无需打开 VS Code 或配置 `jupyter-agent-bridge`，直接通过 Google OAuth 与 Colab 官方后端、Jupyter Kernel WebSocket 和 Contents API 通信。
- **无需人工新建服务器**：直接运行 Python / Shell / `.ipynb` Notebook 或上传文件时，若当前无活跃实例会自动申请并初始化（默认 CPU，可指定 `T4`、`L4`、`A100` 等）；已有云端实例时自动复用，支持 `auto_stop=True` 跑完即关机。
- **双标签插件工作台**：
  - **监控与实例**：计算单元余额与进度条、余额旁 **90 天 FIFO 最近过期计算单元提醒**、实时每小时消耗速率、每月发放日与额度设置（100/200/500 CU）、带显存预览与高级启动配置（工作目录/预装包/环境变量/初始化命令）的新建抽屉、以及实时显存/内存/磁盘进度条与内核重启/网页挂载/二次确认停机。
  - **直连控制台**：面板内直接运行 Python / `!nvidia-smi` 代码（`Ctrl+Enter`），内置常用诊断片段与图表内联预览。
- **开箱即用**：将本仓库克隆到 `~/.gemini/config/plugins/colab-monitor`（需提前安装 [`uv`](https://docs.astral.sh/uv/)），打开 Colab Monitor 面板完成 Google 授权即可使用。

## License

MIT
