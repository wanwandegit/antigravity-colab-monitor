# Agent 自动安装指南

适用于 Antigravity 以及其他可执行本地命令的编码 Agent。安装过程全程在本地完成，不改动 Antigravity 安装包，不修改其他插件、账号配置或聊天记录。

## 目标安装路径

必须安装到标准简短目录名 **`colab-monitor`**（避免过长目录名触达 MCP 工具 64 字符上限）：

- **Windows (PowerShell)**：`"$HOME\.gemini\config\plugins\colab-monitor"`（注意：Windows PowerShell 5.1 **不会**为 `git`/`uv` 等外部命令展开 `~`，请始终使用 `$HOME` 或 `%USERPROFILE%`，不要把字面量 `~` 传给外部命令）
- **macOS / Linux**：`~/.gemini/config/plugins/colab-monitor`

> 如果发现旧的 `~/.gemini/config/plugins/antigravity-colab-monitor` 目录，先告知用户并避免与 `colab-monitor` 同时存在造成重复加载。

## 安装步骤

### 1. 检查运行环境（`uv`）

执行 `uv --version` 检查是否已安装 [`uv`](https://docs.astral.sh/uv/)（本插件已预构建 `ui/dist/dashboard.html`，**不需要 Node.js**，`uv` 会自动管理 Python 3.12+ 虚拟环境与锁死依赖）。

若未安装 `uv`，使用官方安装命令安装并立即刷新当前会话 `PATH`：

- **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  $env:Path = "$HOME\.local\bin;$env:Path"
  uv --version
  ```
- **macOS / Linux**：
  ```sh
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  uv --version
  ```

### 2. 下载或更新插件文件

记目标目录为 `<TARGET>`（Windows：`"$HOME\.gemini\config\plugins\colab-monitor"`；macOS / Linux：`~/.gemini/config/plugins/colab-monitor`）：

- **情况 A：`<TARGET>/.git` 已存在（覆盖升级）**
  - 执行 `git -C "<TARGET>" pull --ff-only`（保留用户已有的 `~/.gemini/antigravity/plugin_data/colab-monitor/` 个人数据与 Keyring 授权）。
- **情况 B：`<TARGET>` 不存在且本机已安装 `git`（推荐）**
  - 先确保父目录存在，再克隆：
    - **Windows (PowerShell)**：
      ```powershell
      New-Item -ItemType Directory -Force "$HOME\.gemini\config\plugins" | Out-Null
      git clone https://github.com/wanwandegit/antigravity-colab-monitor.git "$HOME\.gemini\config\plugins\colab-monitor"
      ```
    - **macOS / Linux**：
      ```sh
      mkdir -p ~/.gemini/config/plugins
      git clone https://github.com/wanwandegit/antigravity-colab-monitor.git ~/.gemini/config/plugins/colab-monitor
      ```
- **情况 C：本机未安装 `git`**
  - 从 `https://github.com/wanwandegit/antigravity-colab-monitor/releases/latest` 下载最新的 `colab-monitor-vX.Y.Z.zip` 压缩包，解压到 plugins 目录，确保最终目录结构为 `<TARGET>/plugin.json`。
- **情况 D：用户已提供本地源码目录 `<SRC>`**
  - 复制时需排除 `.venv`、`node_modules`、`__pycache__`、`.git`、`.pytest_cache`：
    - **Windows (PowerShell)**（不要用 `Copy-Item -Exclude`，它不会排除子目录；使用 `robocopy` 并注意返回码 `0–7` 均表示成功）：
      ```powershell
      robocopy "<SRC>" "$HOME\.gemini\config\plugins\colab-monitor" /E /XD .venv node_modules __pycache__ .git .pytest_cache
      if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }
      ```
    - **macOS / Linux**：
      ```sh
      rsync -a --exclude='.venv' --exclude='node_modules' --exclude='__pycache__' --exclude='.git' --exclude='.pytest_cache' "<SRC>/" ~/.gemini/config/plugins/colab-monitor/
      ```

### 3. 预热 Python 依赖环境

为了避免首次打开面板时冷启动下载依赖超时，直接执行：

- **Windows (PowerShell)**：
  ```powershell
  uv --directory "$HOME\.gemini\config\plugins\colab-monitor\server" sync
  ```
- **macOS / Linux**：
  ```sh
  uv --directory ~/.gemini/config/plugins/colab-monitor/server sync
  ```

### 4. 核对安装结果与离线冒烟校验

直接通过 `uv run python` 一次性核对关键文件（`plugin.json`、`mcp_config.json`、`ui/dist/dashboard.html`）并执行离线导入校验（避免 PowerShell 5.1 的 `Get-Content` 默认非 UTF-8 编码导致中文 JSON 解析异常；首次冷导入耗时约 5–10 秒属正常现象）：

- **Windows (PowerShell)**：
  ```powershell
  $env:COLAB_MONITOR_NO_OS_NOTIFY = "1"
  uv --directory "$HOME\.gemini\config\plugins\colab-monitor\server" run python -c "import json, pathlib, server; root=pathlib.Path(server.PLUGIN_ROOT); m=json.loads((root/'plugin.json').read_text(encoding='utf-8')); assert m['name']=='colab-monitor' and (root/'mcp_config.json').exists() and (root/'ui/dist/dashboard.html').exists(); print('OK', m['version'])"
  ```
- **macOS / Linux**：
  ```sh
  COLAB_MONITOR_NO_OS_NOTIFY=1 uv --directory ~/.gemini/config/plugins/colab-monitor/server run python -c "import json, pathlib, server; root=pathlib.Path(server.PLUGIN_ROOT); m=json.loads((root/'plugin.json').read_text(encoding='utf-8')); assert m['name']=='colab-monitor' and (root/'mcp_config.json').exists() and (root/'ui/dist/dashboard.html').exists(); print('OK', m['version'])"
  ```

确认输出 `OK <版本号>` 且退出码为 `0`。

### 5. 收尾汇报与安全守则

- **不要**修改 `~/.gemini/config/config.json`、其他插件目录或用户聊天记录。
- **不要**强制退出正在承载当前会话的 Antigravity 客户端。
- 向用户汇报安装路径、核对到的版本号以及校验结果；提醒用户：
  - 若为首次安装或覆盖升级，完成当前对话后**重启 Antigravity**（或在左侧「自定义」插件管理中禁用再重新启用 `colab-monitor`），然后从左侧边栏或右侧辅助栏 `+` 菜单打开 **Colab Monitor** 完成 Google OAuth 授权（权限页勾选「全选」）即可使用。

## 可直接复制给 Agent 的提示词

> 请帮我安装 Colab Monitor：https://github.com/wanwandegit/antigravity-colab-monitor 。先阅读 README 和 docs/INSTALL_AGENT.md，将插件安装到 Antigravity 插件目录的 `colab-monitor` 文件夹（Windows 为 `$HOME\.gemini\config\plugins\colab-monitor`，macOS/Linux 为 `~/.gemini/config/plugins/colab-monitor`）并检查/预热 `uv` Python 环境。保留其他插件、账户设置和聊天记录，不要强制退出当前客户端。安装后做一次离线冒烟校验并告诉我版本号；需要重启时最后提醒我。

## 卸载

- 删除插件目录：`~/.gemini/config/plugins/colab-monitor`（Windows：`"$HOME\.gemini\config\plugins\colab-monitor"`）。
- 如需同时清空本地设置与缓存，可删除 `~/.gemini/antigravity/plugin_data/colab-monitor`；若想保留个人配置则跳过该目录。
- 卸载不会影响聊天记录、其他插件或 Google Colab 云端文件。
