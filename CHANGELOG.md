# Changelog

All notable changes to **Colab Monitor** are documented in this file.

## v0.7.1

### 重要修复
- **修复 Windows / 新账号操作实例报 `[Errno 2] No such file or directory: ...sessions.json.lock` 的问题**：
  - 规避上游 `google-colab-cli` 中 `StateStore` 先初始化 `filelock.ReadWriteLock` 锁文件、后创建父目录的顺序缺陷：统一通过 `auth_adapter.open_state_store()` 在实例化 `StateStore` 前自动创建多账号目录及默认 `~/.config/colab-cli` 父目录，彻底解决新环境/新账号首次建机、执行代码或停止实例失败的问题。
- **加固停止实例（止损）路径**：`stop_runtime()` 读取本地会话状态全程置于容错保护内，即使本地锁文件或磁盘异常，也绝不阻断向 Google Colab 发送 `unassign` 停机释放 GPU。
- **补充回归测试**：新增真实 `StateStore` 跨目录创建与 `stop_runtime` 容错止损单元测试（共 83 项）。

## v0.7.0

> [!IMPORTANT]
> **从 `v0.6.x` 及更早版本升级的提示**：本版本为适配 Antigravity MCP 工具 ID 64 字符上限，将 `mcp_config.json` 中的服务键名从 `colab-monitor` 缩短为 `colab`。升级完成后，请**重启 Antigravity**（或在 Customizations 中关闭再重新启用一次插件），让旧服务进程卸载，避免侧边栏出现重复入口。

### 新功能
- **多 Google 账号切换与跨账号防忘关机**：
  - 顶栏新增账号切换胶囊与多账号管理抽屉，支持添加多个 Google 账号、设置自定义别名、一键切换与移除。
  - 各账号凭证通过操作系统凭据管理器（OS Keyring）按槽位隔离存储，账单日、月度额度、90 天批次、运行会话与机器规格缓存完全隔离，互不串号。
  - 后台并行巡检其他已登录账号的云端实例；若非当前账号仍有运行中的 GPU/TPU，顶部弹出醒目的橙色横幅提示预计燃速并支持一键跳转关机。
  - 所有核心 MCP 工具新增可选 `account` 参数，`get_colab_status` 支持 `all_accounts=True` 全局汇总视图。
- **Agent 引导式自动安装**：
  - 新增 [`docs/INSTALL_AGENT.md`](docs/INSTALL_AGENT.md) 并在 README 置顶「方式一：发给 Antigravity 自动安装（推荐）」，支持跨平台（Windows / macOS / Linux）自动拉取、配置依赖与离线校验，同时补充 OAuth 授权权限透明说明。

### 架构优化与修复
- **MCP 工具精简与 64 字符硬上限修复**：工具总数从 30 精简至 21（17 个 Agent 工具 + 4 个面板专用 `app_*` 工具），缩短服务键名与工具名，即使插件目录名为 `antigravity-colab-monitor` 也全部严格 ≤ 64 字符。
- **引擎模块化拆分**：将 `colab_engine.py` 拆分为 `runtime_manager.py`、`kernel_executor.py`、`file_transfer.py` 与 `colab_utils.py`，单元测试扩充至 80 项。
- **体验与稳定性修复**：
  - 修复跨账号切换时错误清空其他账号空闲计时器的问题。
  - 修复添加新账号授权轮询期间意外重置授权码输入框的问题，并对未全选 Google OAuth 权限给出明确中文提示。
  - 在登录引导页展示具体云端鉴权错误原因，在总览卡片头显示当前账号标识，修复 macOS 更新通知文本中反斜杠转义边界情况。
