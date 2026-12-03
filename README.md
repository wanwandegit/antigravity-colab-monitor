<div align="center">

<img src="assets/logo.svg" alt="Colab Monitor Logo" width="88" height="88" />

<h1>Colab Monitor</h1>

<p>
  <strong>面向 Antigravity 的独立 Google Colab 插件与可视化工作台</strong><br />
  <sub>免 VS Code · 自动按需建机 · 实时显存与算力监控 · 90 天过期提醒 · 内置直连控制台</sub>
</p>

<p>
  <a href="https://github.com/wanwandegit/antigravity-colab-monitor/tags">
    <img src="https://img.shields.io/badge/version-v0.4.0-f9ab00?style=flat-square" alt="Version" />
  </a>
  <a href="https://antigravity.google/">
    <img src="https://img.shields.io/badge/Antigravity-Plugin%20%2B%20MCP%20App-4285f4?style=flat-square&logo=google&logoColor=white" alt="Antigravity Plugin" />
  </a>
  <a href="https://www.python.org/">
    <img src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+" />
  </a>
  <a href="https://docs.astral.sh/uv/">
    <img src="https://img.shields.io/badge/managed%20by-uv-de5fe9?style=flat-square" alt="uv" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/wanwandegit/antigravity-colab-monitor?style=flat-square&color=16a34a" alt="MIT License" />
  </a>
  <a href="https://github.com/wanwandegit/antigravity-colab-monitor/stargazers">
    <img src="https://img.shields.io/github/stars/wanwandegit/antigravity-colab-monitor?style=flat-square&color=f59e0b" alt="GitHub Stars" />
  </a>
</p>

<p>
  <a href="#-为什么选择-colab-monitor">✨ 核心亮点</a> &nbsp;·&nbsp;
  <a href="#-功能与界面演示">🖥️ 功能演示</a> &nbsp;·&nbsp;
  <a href="#-快速安装">📦 快速安装</a> &nbsp;·&nbsp;
  <a href="#-对话使用示例">💬 使用示例</a> &nbsp;·&nbsp;
  <a href="#-内置-mcp-工具一览">🧰 工具清单</a> &nbsp;·&nbsp;
  <a href="#-english-summary">🌐 English</a>
</p>

</div>

<p align="center">
  <img src="assets/screenshots/overview.png" alt="Colab Monitor 首页全览" width="100%" />
</p>

---

## ✨ 为什么选择 Colab Monitor

| 能力模块 | 痛点解决与体验亮点 |
| :--- | :--- |
| ⚡ **彻底脱离 VS Code** | 基于 [`google-colab-cli`](https://pypi.org/project/google-colab-cli/) 直连 Colab 后端、Jupyter Kernel WebSocket 与 Contents API，不依赖 VS Code 或额外桥接插件 |
| 🤖 **零手动按需建机** | 在对话或控制台执行代码时，无活跃实例自动申请并预热（CPU / T4 / L4 / A100 / G4 / TPU），已有实例自动复用，一次性任务支持 `auto_stop=True` 跑完即关机 |
| 💰 **算力与 90 天过期透明** | 实时追踪计算单元余额与每小时消耗速率，结合官方 **90 天 FIFO 规则**在余额旁标出最近一批到期额度，并支持三层动态机型计费（远端自动同步 + 开机实测自校准） |
| 📊 **真实显存与硬件探针** | 建机预热自动探测真实 GPU 型号、显存占用（GB / 利用率 / 温度）、系统内存、vCPU、`/content` 磁盘及 Python / CUDA / PyTorch 版本 |
| 🛡️ **算力防漏守卫** | 内置 `rules/AGENTS.md` 成本控制规则，AI 在任务结束并保存产物后自动释放闲置 GPU/TPU，避免忘记关机持续扣费 |
| 🔔 **轻量设置与更新提醒** | 右上角 `⚙️` 集中管理刷新间隔、默认机型、发放周期与自定义费率源；后台静默检测 GitHub 新版本并在右下角优雅弹窗提示 |

---

## 🖥️ 功能与界面演示

### 🎛️ 1. 可视化配置新建云端服务器

点击任意机型卡片或 **「+ 新建服务器」** 会展开配置抽屉，**确认参数前绝不误触建机**：
- 每个芯片直接标注显存与费率，切换机型或勾选 **High-RAM 高内存** 时实时联动预览内存、费率及按当前余额折算的预计可用时长；
- 展开 **高级启动配置** 可预设初始工作目录、启动自动预装 Python 依赖（优先 `uv`）、注入环境变量（`KEY=VALUE`）以及开机初始化命令。

<p align="center">
  <img src="assets/screenshots/create-runtime.png" alt="新建服务器配置抽屉" width="100%" />
</p>

### 💻 2. 内置直连代码控制台与全链路开发

- **持久化远程内核**：多次执行之间保留变量、`import` 与已加载的模型权重；可随时一键「重启内核」清理显存而不销毁 VM。
- **开箱即用控制台**：支持 Python / `!shell` / `%%bash`、`Ctrl+Enter` 运行、快捷诊断片段、输出一键复制及 Matplotlib 图表内联预览。
- **Notebook 与文件同步**：支持逐 Cell 执行本地 `.ipynb` 并将输出与图表写回原文件，支持单文件与整目录上传/下载，以及一键获取 Colab 网页挂载链接。

<p align="center">
  <img src="assets/screenshots/direct-console.png" alt="内置直连代码控制台" width="100%" />
</p>

### ⚙️ 3. 轻量设置面板与右下角自动更新提示

- 点击右上角 `⚙️` 一屏管理持久化**自动刷新间隔**（`15s / 30s / 60s / 手动`）、**默认新建机型**、**每月发放日与额度（100 / 200 / 500 CU）**、**远端费率镜像源**、**实测费率缓存重置**与带二次确认的**退出授权**。
- 后台每 12 小时自动检测 GitHub 新版本（优先检查 Releases，无 Release 时自动回退 `main/plugin.json`），检测到新版本时在右下角悬浮提示，支持一键跳转、复制更新命令或忽略当前版本。

<p align="center">
  <img src="assets/screenshots/settings-update.png" alt="插件设置与右下角新版本更新提示" width="100%" />
</p>

---

## 🏗️ 工作原理

```mermaid
flowchart LR
    A["Antigravity Agent / 侧边栏面板"] <-->|"MCP (stdio) + MCP App UI"| B["Colab Monitor Server"]
    B <-->|"OAuth / Assignment / CCU API"| C["Google Colab Backend"]
    B <-->|"Jupyter Kernel WebSocket"| D["Colab VM 持久化内核"]
    B <-->|"Jupyter Contents REST API"| E["Colab VM /content 文件系统"]
    B -.->|"12h 自动同步 / 手动刷新"| F["GitHub 费率表 & 版本检测"]
```

---

## 📦 快速安装

> [!NOTE]
> **环境要求**：已安装 [Antigravity](https://antigravity.google/)、[`uv`](https://docs.astral.sh/uv/getting-started/installation/)（跨平台自动管理 Python 3.12+ 依赖），以及拥有 Google Colab 访问权限的账号。仓库已预构建 `ui/dist/dashboard.html`，普通用户**无需安装 Node.js**。

### 方式一：Git 克隆安装（推荐）

**Windows (PowerShell)：**
```powershell
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git "$HOME\.gemini\config\plugins\colab-monitor"
```

**macOS / Linux：**
```bash
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
```

> [!TIP]
> **后续升级**：只需执行 `git -C ~/.gemini/config/plugins/colab-monitor pull`（Windows PowerShell：`git -C "$HOME\.gemini\config\plugins\colab-monitor" pull`）并在 Antigravity 中刷新插件即可。

### 方式二：下载 Release 压缩包（无需 Git）

从仓库右侧 [**Releases**](https://github.com/wanwandegit/antigravity-colab-monitor/releases) 下载 `colab-monitor-vX.Y.Z.zip`，解压到 `~/.gemini/config/plugins/`，确保最终目录为 `~/.gemini/config/plugins/colab-monitor/plugin.json`。

### 首次授权

1. Antigravity 会自动发现插件，从左侧边栏或右侧辅助栏 `+` 菜单打开 **Colab Monitor**；
2. 点击 **「1. 打开 Google 授权页」** 完成 Google OAuth 登录并粘贴授权码即可使用。

---

## 💬 对话使用示例

安装并授权后，可以直接在 Antigravity 对话框里让 AI 驱动云端 Colab：

- *"打开 Colab Monitor 面板看看我还有多少计算单元、哪批最快过期"*
- *"帮我用 Colab L4 GPU 跑一下本地的 `train.ipynb`，跑完把生成的模型权重下载回来并自动关机"*
- *"把当前项目的 `src/` 文件夹传到 Colab `/content/src`，装上 `transformers` 后测一下推理显存占用"*
- *"查一下有没有忘关的 Colab 服务器，有的话帮我停掉并确认消耗速率归零"*

---

## 🧰 内置 MCP 工具一览

<details open>
<summary><b>点击展开 / 收起全部 18 个 MCP 工具</b></summary>

| 分类 | 工具名称 | 功能说明 |
| :--- | :--- | :--- |
| **📊 监控与面板** | `open_colab_monitor` | 打开或刷新 Colab Monitor 交互式工作台面板 |
| | `get_colab_status` | 查询计算单元余额、消耗速率、90 天过期推算、各机型费率与活跃实例 |
| | `refresh_colab_pricing` | 立即刷新 Colab 实时可用机型列表并同步最新远端费率表 |
| | `check_colab_monitor_update` | 立即检查 GitHub 上是否有新版插件发布 |
| | `set_billing_day` | 设置每月发放日（`1–31` 或 `0` 自动检测）与每月额度（`100`/`200`/`500`） |
| **🚀 直接执行** | `run_colab_code` | 在 Colab 上运行 Python / IPython 代码或本地 `.py` 脚本（支持 `auto_create` / `auto_stop`） |
| | `run_colab_shell` | 在 Colab VM 上直接执行 Bash 命令并返回退出码与输出 |
| | `run_colab_notebook` | 逐 Cell 在 Colab 运行本地 `.ipynb` 并把输出与图表写回原文件 |
| | `install_colab_packages` | 在云端 VM 安装依赖包（支持包名列表或本地 `requirements.txt`） |
| **📁 文件同步** | `colab_list_files` | 列出 `/content` 或任意远程目录文件 |
| | `colab_upload_file` | 上传本地单文件或整个文件夹（自动打包解压）到云端 |
| | `colab_download_file` | 将云端文件或目录下载到本地 |
| | `colab_delete_file` | 删除云端文件 |
| **🖥️ 实例管理** | `create_colab_runtime` | 创建 `CPU / T4 / L4 / G4 / A100 / H100 / V5E1 / V6E1` 实例（支持高内存、工作目录、预装依赖、环境变量、初始化脚本与自动硬件探针） |
| | `inspect_colab_runtime` | 探针检测活跃实例的实时 GPU 型号、显存、内存、CPU、磁盘及 Python/CUDA/PyTorch 版本 |
| | `restart_colab_kernel` | 重启远程 Python 内核（释放显存/内存）而不销毁 VM |
| | `stop_colab_runtime` | 关闭内核并释放云端服务器，停止计算单元计费 |
| | `get_colab_web_url` | 获取浏览器挂载链接，在 Colab 网页端直接连到同一台运行中的 VM |

</details>

---

## 🛠️ 二次开发

<details>
<summary><b>前端面板构建与本地调试命令</b></summary>

修改 `ui/src/app.ts` 或 `ui/build.mjs` 后重新打包单文件 MCP App HTML：
```bash
cd ui
npm install
npm run build
```

本地启动 MCP 服务端调试：
```bash
uv --directory server run python server.py --data-dir /tmp/colab-monitor-dev
```

</details>

## 🔒 隐私与安全

> [!IMPORTANT]
> - Google OAuth 凭证仅保存在**你本机的系统凭据管理器**中（Windows 凭据管理器 / macOS Keychain / Linux SecretService），绝不上传到任何第三方服务器。
> - 插件偏好设置（`settings.json`）、费率缓存与保存的图表均存放在 `${PLUGIN_DATA}` 目录，与插件源码完全隔离。

---

## 🌐 English Summary

**Colab Monitor** is a standalone **Antigravity Plugin + MCP App** for Google Colab (dashboard UI in Chinese) — **no VS Code required, no manual server creation needed**:

- **Direct Execution**: Run inline Python/IPython, `.py` scripts, Bash commands, and `.ipynb` notebooks directly over Google Colab's Jupyter Kernel WebSocket, with persistent kernel state, file/folder sync, and optional one-shot `auto_stop=True`.
- **Live Hardware & Billing Workbench**: Track Compute Units balance, 90-day FIFO soonest-expiring units, hourly burn rate, auto/manual-refreshed per-model `CU/hr` pricing (with live self-calibration), real-time GPU VRAM / RAM / Disk telemetry, plus a Settings drawer and background GitHub update notifications.
- **Zero-Build Install** (requires [`uv`](https://docs.astral.sh/uv/)):
  ```bash
  git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
  ```

---

<div align="center">
  <sub>如果这个插件帮到了你，欢迎点个 ⭐ Star 支持一下！ · Released under the <a href="LICENSE">MIT License</a></sub>
</div>
