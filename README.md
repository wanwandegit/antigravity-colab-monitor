# Colab Monitor — Antigravity 独立 Google Colab 插件

专为 **Antigravity** 打造的独立 Google Colab 插件与可视化工作台：**无需打开 VS Code、无需人工提前建机**，直接管理云端 GPU / CPU / TPU 实例、运行 Python / Shell / Jupyter Notebook、双向同步文件，并实时监控计算单元余额、90 天过期提醒、各机型计费与硬件占用。

> [English Summary](#english-summary)

![Colab Monitor 首页全览](assets/screenshots/overview.png)

---

## 核心功能

### 1. 算力余额、90 天过期提醒与动态机型计费
- **可用余额与过期追踪**：实时显示当前 Compute Units（CU）余额、每小时消耗速率与预计可用时长；结合 Google Colab 官方 **90 天有效期 + 先进先出（FIFO）** 规则，在可用余额旁以小字标出**最近一批即将过期的计算单元数量与日期**（支持自动记录到账批次，或在设置中配置每月发放日与 100 / 200 / 500 CU 套餐额度）。
- **动态机型与三层费率体系**：
  - 实时读取 Colab 账号的可用/不可用 GPU 与 TPU 列表（未来 Colab 上线新机型无需改代码即可自动出现）；
  - 区分 **标准内存 / 高内存** 分行展示 `CU/hr` 费率与按当前余额折算的预计可用小时数；
  - 支持 **12 小时后台自动同步远端费率表**、**手动一键「刷新机型与费率」**，以及**单实例运行时的真实扣费速率自动校准**（标记为绿色「实测」）。
- **实时硬件参数可视**：新建预热时自动探针检测真实 **GPU 型号、显存占用（GB / 利用率 / 温度）、系统内存、CPU 核数、`/content` 磁盘空间** 以及 **Python / CUDA / PyTorch 版本**，卡片上随时可点「刷新硬件」。

### 2. 可视化配置新建云端服务器
点击任意机型卡片或「+ 新建服务器」会展开配置抽屉（不会误触直接分配计费资源），新建前即可直观预览显存、内存与小时费率，并支持：
- 自定义会话名称与 **High-RAM 高内存** 开关（对 `L4 / V5E1 / V6E1` 等单一高内存机型自动提示）；
- **高级启动配置（可选）**：自定义初始工作目录、启动自动预装 Python 依赖包（优先 `uv`）、注入环境变量（`KEY=VALUE`）以及启动后自动执行的初始化命令/脚本。

![新建服务器配置抽屉](assets/screenshots/create-runtime.png)

### 3. 免 VS Code 直连执行与内置代码控制台
通过 [`google-colab-cli`](https://pypi.org/project/google-colab-cli/) 直接与 Google Colab 后端、Jupyter Kernel WebSocket 和 Contents API 通信：
- **零手动建机**：通过 Antigravity 对话或内置控制台执行代码时，若当前无活跃实例将自动按需分配并初始化，已有云端实例则自动复用；一次性任务支持 `auto_stop=True` 跑完即自动关机释放。
- **持久化远程内核**：同一会话内多次执行共享变量、`import` 与加载好的模型，支持随时「重启内核」清理显存而不释放 VM。
- **内置直连控制台**：面板内直接运行 Python / `!shell` / `%%bash`（`Ctrl+Enter` 快捷键），内置 GPU / PyTorch / 文件 / 磁盘快捷诊断片段、输出一键复制与 Matplotlib 图表内联预览。
- **完整远程开发链路**：支持运行本地 `.py` 脚本与 `.ipynb` Notebook（结果和图表直接回写本地 `.ipynb`）、单文件与整目录上传/下载，以及一键获取浏览器挂载链接（在网页打开同一台运行中的 VM）。

![内置直连代码控制台](assets/screenshots/direct-console.png)

### 4. 轻量设置面板与右下角自动更新提示
- 点击右上角 `⚙️` 打开设置面板，一屏配置持久化**自动刷新间隔**（15s / 30s / 60s / 手动）、**默认新建机型**、**每月发放日与额度**、**自定义远端费率源**、**重置实测费率缓存**以及带二次确认的**退出 Google 授权**。
- 后台每 12 小时静默检查 GitHub 新版本（优先检查 Releases，自动回退仓库 `plugin.json`，不触发 API 限流），发现更新时在面板**右下角弹出提示卡**，支持一键跳转、复制 `git pull` 更新命令或忽略当前版本。

![插件设置与右下角新版本更新提示](assets/screenshots/settings-update.png)

---

## 环境要求

- [Antigravity](https://antigravity.google/)
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/)（推荐：跨 Windows / macOS / Linux，首次启动插件时自动创建隔离环境并安装锁定依赖）
- 拥有 Google Colab 访问权限的 Google 账号（支持 Colab Pro / Pro+ 算力余额与 GPU/TPU 管理）

---

## 快速安装

### 方式一：Git 克隆安装（推荐，后续一键 `git pull` 更新）

**Windows (PowerShell)：**
```powershell
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git "$HOME\.gemini\config\plugins\colab-monitor"
```

**macOS / Linux：**
```bash
git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
```

> 后续升级只需执行 `git -C ~/.gemini/config/plugins/colab-monitor pull`（Windows PowerShell：`git -C "$HOME\.gemini\config\plugins\colab-monitor" pull`）并刷新插件即可。

### 方式二：下载压缩包安装（无需 Git）

从本仓库右侧 **Releases**（或直接点击 **Code → Download ZIP**）下载压缩包，解压后确保目录路径为 `~/.gemini/config/plugins/colab-monitor/`（内部直接包含 `plugin.json`）。

### 首次使用

1. Antigravity 会自动发现该插件，无需额外注册；
2. 从 Antigravity 左侧边栏或右侧辅助栏 `+` 菜单打开 **Colab Monitor**；
3. 点击 **「1. 打开 Google 授权页」** 完成 OAuth 登录并粘贴授权码，即可开始使用。

> 仓库已内置预构建好的单文件面板 `ui/dist/dashboard.html`，普通用户**无需安装 Node.js**，也无需手动配置 Python 虚拟环境。

---

## 内置 MCP 工具一览

| 分类 | 工具名称 | 功能说明 |
| :--- | :--- | :--- |
| **监控与面板** | `open_colab_monitor` | 打开或刷新 Colab Monitor 交互式工作台面板 |
| | `get_colab_status` | 查询计算单元余额、消耗速率、90 天过期推算、各机型费率与活跃实例 |
| | `refresh_colab_pricing` | 立即刷新 Colab 实时可用机型列表并同步最新远端费率表 |
| | `check_colab_monitor_update` | 立即检查 GitHub 上是否有新版插件发布 |
| | `set_billing_day` | 设置每月发放日（`1–31` 或 `0` 自动检测）与每月额度（`100`/`200`/`500`） |
| **直接执行** | `run_colab_code` | 直接在 Colab 上运行 Python / IPython 代码或本地 `.py` 脚本（支持 `auto_create` / `auto_stop`） |
| | `run_colab_shell` | 在 Colab VM 上直接执行 Bash 命令并返回退出码与输出 |
| | `run_colab_notebook` | 逐 Cell 在 Colab 运行本地 `.ipynb` 并把输出与图表写回原文件 |
| | `install_colab_packages` | 在云端 VM 安装依赖包（支持包名列表或本地 `requirements.txt`） |
| **文件同步** | `colab_list_files` | 列出 `/content` 或任意远程目录文件 |
| | `colab_upload_file` | 上传本地单文件或整个文件夹（自动打包解压）到云端 |
| | `colab_download_file` | 将云端文件或目录下载到本地 |
| | `colab_delete_file` | 删除云端文件 |
| **实例生命周期** | `create_colab_runtime` | 创建 `CPU / T4 / L4 / G4 / A100 / H100 / V5E1 / V6E1` 实例（支持高内存、工作目录、预装依赖、环境变量、初始化脚本与自动硬件探针） |
| | `inspect_colab_runtime` | 探针检测活跃实例的实时 GPU 型号、显存、内存、CPU、磁盘及 Python/CUDA/PyTorch 版本 |
| | `restart_colab_kernel` | 重启远程 Python 内核（释放显存/内存）而不销毁 VM |
| | `stop_colab_runtime` | 关闭内核并释放云端服务器，停止计算单元计费 |
| | `get_colab_web_url` | 获取浏览器挂载链接，在 Colab 网页端直接连到同一台运行中的 VM |

> 插件内置了算力防漏规则（`rules/AGENTS.md`），AI 助手在任务完成后会自动提醒或执行 `stop_colab_runtime` 释放闲置 GPU/TPU，并确认消耗速率归零。

---

## 二次开发

### 重新构建前端面板

修改 `ui/src/app.ts` 或 `ui/build.mjs` 后执行：

```bash
cd ui
npm install
npm run build
```

会自动打包为符合 MCP App CSP 规范的单文件 `ui/dist/dashboard.html`。

### 本地调试 MCP 服务端

```bash
uv --directory server run python server.py --data-dir /tmp/colab-monitor-dev
```

---

## 隐私与安全

- Google OAuth 凭证仅保存在**你本机的系统凭据管理器**中（Windows 凭据管理器 / macOS Keychain / Linux SecretService），不会上传至任何第三方服务器。
- 插件配置（`settings.json`）、费率缓存与保存的图表均存放在 `${PLUGIN_DATA}` 目录，与插件源码隔离。

---

## English Summary

**Colab Monitor** is a standalone **Antigravity Plugin + MCP App** for Google Colab (UI in Chinese) — **no VS Code required, no manual server creation needed**:

- **Direct Execution**: Run inline Python/IPython, `.py` scripts, Bash commands, and `.ipynb` notebooks directly over Google Colab's Jupyter Kernel WebSocket, with persistent kernel state, file/folder sync, and optional one-shot `auto_stop=True`.
- **Live Hardware & Billing Dashboard**: Track Compute Units balance, 90-day FIFO soonest-expiring units, hourly burn rate, auto/manual-refreshed per-model `CU/hr` pricing (with live self-calibration), and real-time GPU VRAM / RAM / Disk telemetry.
- **Zero-Build Install**: Requires [`uv`](https://docs.astral.sh/uv/); clone directly into `~/.gemini/config/plugins/colab-monitor`:
  ```bash
  git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
  ```

## License

MIT
