<div align="center">

<img src="assets/logo.svg" alt="Colab Monitor Logo" width="88" height="88" />

<h1>Colab Monitor</h1>

<p>
  <strong>面向 Antigravity 的独立 Google Colab 插件与可视化工作台</strong><br />
  <sub>免 VS Code · 自动按需建机 · 实时显存与算力监控 · 90 天过期提醒 · 内置直连控制台</sub>
</p>

<p>
  <a href="https://github.com/wanwandegit/antigravity-colab-monitor/tags">
    <img src="https://img.shields.io/badge/version-v0.8.0-f9ab00?style=flat-square" alt="Version" />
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
| 👥 **多账号切换与跨账号防忘关机** | 支持在系统凭据管理器中安全保存并一键切换多个 Google 账号（自定义备注、独立账单周期与会话隔离）；后台轻量探测其他账号算力消耗，非当前账号有实例运行时顶部高亮提醒并可一键切换关机 |
| 🤖 **零手动按需建机** | 在对话或控制台执行代码时，无活跃实例自动申请并预热（CPU / T4 / L4 / A100 / G4 / TPU），已有实例自动复用，一次性任务支持 `auto_stop=True` 跑完即关机 |
| 💰 **算力与 90 天过期透明** | 实时追踪计算单元余额与每小时消耗速率，按官方**自然月同号发放 + 每批 90 天 FIFO 滚动过期**规则在余额旁标出最近到期额度，支持自定义任意每月 CU 额度与三层动态机型计费 |
| 📊 **真实显存与硬件探针** | 建机预热自动探测真实 GPU 型号、显存占用（GB / 利用率 / 温度）、系统内存、vCPU、`/content` 磁盘及 Python / CUDA / PyTorch 版本 |
| 🛡️ **闲置防忘关机与低余额预警** | 实时追踪实例空闲时长，超时自动在顶部与卡片高亮提醒并支持一键停机；支持自定义低余额预警阈值，并内置 `rules/AGENTS.md` 成本守卫规则 |
| 📂 **直连控制台、Google Drive 挂载与文件浏览** | 内置控制台支持代码执行、图表内联预览与持久化历史；支持 Google 官方协议一键挂载 Google Drive（`/content/drive/MyDrive`，零第三方依赖、聊天与面板双向可用）及内置云端文件浏览器（浏览/上传/下载/删除） |
| 🌐 **代理抗断连与轻量更新提醒** | 按账号复用 Keep-Alive 连接池 + 只读接口预算封顶重试与中文 TLS/代理诊断，显著减少偶发 `SSLEOFError`；右上角 `⚙️` 集中管理各项偏好与 GitHub 新版本提醒 |

---

## 🖥️ 功能与界面演示

### 🎛️ 1. 可视化配置新建云端服务器

点击任意机型卡片或 **「+ 新建服务器」** 会展开配置抽屉，**确认参数前绝不误触建机**：
- 每个芯片直接标注显存与费率，切换机型或勾选 **High-RAM 高内存** 时实时联动预览内存、费率及按当前余额折算的预计可用时长；
- 展开 **高级启动配置** 可预设初始工作目录、启动自动预装 Python 依赖（优先 `uv`）、注入环境变量（`KEY=VALUE`）以及开机初始化命令。

<p align="center">
  <img src="assets/screenshots/create-runtime.png" alt="新建服务器配置抽屉" width="100%" />
</p>

### 💻 2. 内置直连代码控制台、执行历史与云端文件浏览器

- **持久化远程内核**：多次执行之间保留变量、`import` 与已加载的模型权重；可随时一键「重启内核」清理显存而不销毁 VM。
- **开箱即用控制台（实时流式输出 + 中断执行 + 历史回填）**：支持 Python / `!shell` / `%%bash`、`Ctrl+Enter` 运行、实时流式打印长任务日志、运行中一键 **「中断执行 (Interrupt)」**（保留内核变量与模型不丢失）、快捷诊断片段、输出一键复制及 Matplotlib 图表内联预览；每次运行自动持久化写入**执行历史**（默认保留 10 条，可在设置中自由调整 `1~50` 条），点击即可一键回填代码。
- **轻量云端文件浏览器（浏览 / 上传 / 下载 / 删除）**：在控制台下方或实例卡片点击「文件」即可实时查看服务器 `/content` 目录与子目录、查看文件大小、直接选文件上传（≤20 MB）或按本机路径上传大文件/整目录、一键下载单文件或整目录到本机 `Downloads`（支持自定义保存目录）、一键复制远程路径或带二次确认删除云端文件。
- **Notebook 与文件同步**：支持逐 Cell 执行本地 `.ipynb` 并将输出与图表写回原文件，支持单文件与整目录上传/下载，以及一键获取 Colab 网页挂载链接。

<p align="center">
  <img src="assets/screenshots/direct-console.png" alt="内置直连代码控制台" width="100%" />
</p>

### ⚙️ 3. 轻量设置面板、双预警配置与右下角自动更新提示

- 点击右上角 `⚙️` 一屏管理持久化**自动刷新间隔**（`15s / 30s / 60s / 手动`）、**默认新建机型**、**自然月同号发放日与自定义每月 CU 额度**（支持直接输入任意数值或一键填 100/200/500）、**闲置防忘关机预警时长**、**低余额预警阈值**、**控制台历史保留条数（1~50）**、**`https://` 远端费率源**、**缓存/历史清空**与带二次确认的**退出授权**。
- 启动 Antigravity 时在后台静默检查 GitHub 新版本（每 12 小时缓存），有未忽略的新版本时弹一次轻量桌面提醒；打开插件面板也会在右下角展示更新弹窗，按操作系统自动适配复制更新命令（Windows PowerShell / macOS & Linux）。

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

### 方式一：发给 Antigravity 自动安装（推荐）

把下面这段话直接复制发送给 Antigravity（或其他可执行本地命令的 Agent）：

> 请帮我安装 Colab Monitor：https://github.com/wanwandegit/antigravity-colab-monitor 。先阅读 README 和 docs/INSTALL_AGENT.md，将插件安装到 Antigravity 插件目录的 `colab-monitor` 文件夹（Windows 为 `$HOME\.gemini\config\plugins\colab-monitor`，macOS/Linux 为 `~/.gemini/config/plugins/colab-monitor`）并检查/预热 `uv` Python 环境。保留其他插件、账户设置和聊天记录，不要强制退出当前客户端。安装后做一次离线冒烟校验并告诉我版本号；需要重启时最后提醒我。

详细自动化步骤与卸载方式见 [Agent 自动安装指南](docs/INSTALL_AGENT.md)。

### 方式二：Git 命令行安装

**Windows (PowerShell)：**
```powershell
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git "$HOME\.gemini\config\plugins\colab-monitor"
uv --directory "$HOME\.gemini\config\plugins\colab-monitor\server" sync
```

**macOS / Linux：**
```bash
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
uv --directory ~/.gemini/config/plugins/colab-monitor/server sync
```

> [!TIP]
> **后续升级**：只需执行 `git -C ~/.gemini/config/plugins/colab-monitor pull`（Windows PowerShell：`git -C "$HOME\.gemini\config\plugins\colab-monitor" pull`）或覆盖解压新版压缩包；更新后**直接重启 Antigravity**，或在左侧 **「自定义」**（插件管理）中**禁用再重新启用**该插件即可生效（全程本地完成，不消耗 AI 额度）。

> [!NOTE]
> **目录命名建议**：推荐使用简短目录名 `colab-monitor`（切勿使用过长的自定义插件目录名，避免拼接后的 MCP 完整工具名触达 Antigravity 的 64 字符上限）。如使用仓库默认名 `antigravity-colab-monitor` 直接克隆，最新代码已缩短内部服务前缀，所有工具均在 64 字符以内。

### 方式三：下载 Release 压缩包（无需 Git）

从仓库右侧 [**Releases**](https://github.com/wanwandegit/antigravity-colab-monitor/releases) 下载 `colab-monitor-vX.Y.Z.zip`，解压到 `~/.gemini/config/plugins/`，确保最终目录为 `~/.gemini/config/plugins/colab-monitor/plugin.json`。

### 首次授权与多账号管理

1. Antigravity 会自动发现插件，从左侧边栏或右侧辅助栏 `+` 菜单打开 **Colab Monitor**；
2. 点击 **「1. 打开 Google 授权页」**，在 Google 权限确认页勾选 **「全选」** 后复制授权码粘贴完成登录；
3. 需要添加多个 Google 账号（如个人号 / 工作号 / 学校号）时，点击顶部栏账号切换按钮 → **「+ 添加账号」** 即可独立授权与一键切换。

<details>
<summary><b>关于 Google OAuth 授权权限与本地隐私说明</b></summary>

- 本插件复用 Google 官方 [`google-colab-cli`](https://pypi.org/project/google-colab-cli/) 的 OAuth 客户端与标准权限集（`openid`、`userinfo.email/profile`、`colaboratory`、`cloud-platform`、`drive.file`）。
- 本插件仅调用 Google Colab 与账号邮箱接口，不会操作你的其他 GCP 项目，也不会遍历 Google Drive 私人文件。
- 所有 OAuth Token 仅保存在你**本机的操作系统凭据管理器**（Windows 凭据管理器 / macOS Keychain / Linux Secret Service）中，请求直连 Google 官方接口，绝不经过或上传至任何第三方服务器；随时可在面板内一键移除或在 [Google 账号权限页](https://myaccount.google.com/permissions) 撤销。

</details>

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
<summary><b>点击展开 / 收起全部 18 个面向 Agent 的 MCP 工具</b>（另含 4 个仅面板前端调用的内部 `app_*` 工具）</summary>

| 分类 | 工具名称 | 功能说明 |
| :--- | :--- | :--- |
| **📊 监控与面板** | `open_colab_monitor` | 打开或刷新 Colab Monitor 交互式工作台面板 |
| | `get_colab_status` | 查询计算单元余额、消耗速率、90 天过期推算、各机型费率与活跃实例（支持 `refresh_pricing=True`、`check_update=True`、`account` 指定账号与 `all_accounts=True` 查全所有已连接账号） |
| | `set_billing_day` | 设置自然月同号发放日（`1–31` 或 `0` 自动检测）与自定义每月 CU 发放额度 |
| **🚀 直接执行** | `run_colab_code` | 在 Colab 上运行 Python / IPython 代码或本地 `.py` 脚本（支持 `auto_create` / `auto_stop`） |
| | `run_colab_shell` | 在 Colab VM 上直接执行 Bash 命令并返回退出码与输出 |
| | `run_colab_notebook` | 逐 Cell 在 Colab 运行本地 `.ipynb` 并把输出与图表写回原文件 |
| | `install_colab_packages` | 在云端 VM 安装依赖包（支持包名列表或本地 `requirements.txt`） |
| **📁 文件与云盘** | `mount_colab_drive` | 使用 Colab 官方 `credentials-propagation` 协议将 Google Drive 挂载至 `/content/drive/MyDrive`（`start` / `confirm` / `status` / `cancel`，聊天与面板双向可用） |
| | `colab_list_files` | 列出 `/content` 或 `/content/drive/MyDrive` 等任意远程目录文件 |
| | `colab_upload_file` | 上传本地单文件或整个文件夹（自动打包解压）到云端 |
| | `colab_download_file` | 将云端文件或目录下载到本地 |
| | `colab_delete_file` | 删除云端文件 |
| **🖥️ 实例管理** | `create_colab_runtime` | 创建 `CPU / T4 / L4 / G4 / A100 / H100 / V5E1 / V6E1` 实例（支持高内存、工作目录、预装依赖、环境变量、初始化脚本与自动硬件探针） |
| | `inspect_colab_runtime` | 探针检测活跃实例的实时 GPU 型号、显存、内存、CPU、磁盘及 Python/CUDA/PyTorch 版本 |
| | `restart_colab_kernel` | 重启远程 Python 内核（释放显存/内存）而不销毁 VM |
| | `interrupt_colab_kernel` | 向运行中的远程内核发送 `KeyboardInterrupt` 中断当前长任务，保留已加载变量与模型 |
| | `stop_colab_runtime` | 关闭内核并释放云端服务器，停止计算单元计费 |
| | `get_colab_web_url` | 获取浏览器挂载链接，在 Colab 网页端直接连到同一台运行中的 VM |

</details>

---

## 🛠️ 二次开发

<details>
<summary><b>前端面板构建、后端单测与本地调试命令</b></summary>

修改 `ui/src/`（TypeScript 视图、`styles.css`、`template.html`）后重新打包单文件 MCP App HTML：
```bash
cd ui
npm ci
npm run build
```

运行后端单元测试（`pytest`）：
```bash
cd server
uv sync --extra dev
uv run pytest -v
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

- **Direct Execution, Official Drive Mount & File Explorer**: Run inline Python/IPython, `.py` scripts, Bash commands, and `.ipynb` notebooks directly over Google Colab's Jupyter Kernel WebSocket, mount Google Drive via Colab's official `credentials-propagation` protocol (`mount_colab_drive`), browse/upload/download `/content` and `/content/drive/MyDrive` files, and use optional one-shot `auto_stop=True`.
- **Network Resilience & Live Telemetry**: Per-account Keep-Alive session pooling with bounded read-only retries and clear TLS/proxy diagnostics, alongside real-time GPU VRAM / RAM / Disk telemetry, 90-day FIFO expiring units, idle & low-balance alerts, auto/manual-refreshed per-model `CU/hr` pricing, and background GitHub update notifications.
- **Multi-Account & Cross-Account Safety**: Manage and switch between multiple Google accounts stored securely in isolated OS keyring slots (with custom aliases, per-account renewal schedules, and isolated kernel sessions), plus background burn-rate alerts whenever a non-active account has a running VM.
- **Zero-Build Install** (requires [`uv`](https://docs.astral.sh/uv/)):
  ```bash
  # macOS / Linux (on Windows PowerShell, use "$HOME\.gemini\config\plugins\colab-monitor")
  git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
  uv --directory ~/.gemini/config/plugins/colab-monitor/server sync
  ```

---

<div align="center">
  <sub>如果这个插件帮到了你，欢迎点个 ⭐ Star 支持一下！ · Released under the <a href="LICENSE">MIT License</a></sub>
</div>
