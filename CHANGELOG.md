# Changelog

All notable changes to **Colab Monitor** are documented in this file.

## v0.8.2

### 体验优化与修复
- **修复错误提示显示在顶部、短暂消失且挤动页面的问题**：
  - 将提示条（Toast）从文档流顶部移至 `#app` 外部独立容器 `#toast-root`，改为 `position: fixed` 视口底部居中悬浮显示（不透明分层背景适配深浅主题，长文本自动换行且支持内部滚动），无论页面滚动到何处都能直接看到，不再挤压或抖动页面布局。
  - 错误提示（`error`）改为常驻不自动消失，新增 `×` 手动关闭按钮；普通/成功提示（`info` / `success`）保持 5 秒自动消失。
  - 提示出现或关闭时改为局部更新 `#toast-root`，不再触发整页重绘，避免打断输入框焦点或滚动位置。

## v0.8.1

### 体验优化与修复
- **修复控制台输出框过一段时间自动跳回顶部的问题**：
  - 后台静默刷新（15s / 30s / 60s）在「直连控制台」标签页下改为仅原地更新同步时间，不再销毁重建输出区 DOM（同时保留已选中的日志文本）。
  - 在 `render()` 中保存并恢复 `#console-live-pre` 滚动状态：默认自动固定在底部并跟随新输出，状态切换或任务结束重绘时也不再丢失滚动位置。
  - 手动往上翻阅历史日志时自动暂停跟随，并在右上角按需显示轻量的「回到底部」快捷按钮（处于底部时隐藏不打扰，点击或滑回底部即恢复自动跟随）。

## v0.8.0

### 新功能
- **官方协议一键挂载 Google Drive（聊天与面板双向支持）**：
  - 新增 `mount_colab_drive` MCP 工具与云端服务器卡片「挂载 Drive」按钮，完整接入 Google Colab 官方 `credentials-propagation` 协议（零 `rclone` / 零第三方二进制依赖、不向云端 VM 写入长期 Drive 凭据、天然支持多账号隔离）。
  - 点击「挂载 Drive」自动打开 Google 官方授权页（无需复制授权码），点击「Continue / 允许」后回面板点「我已允许，完成挂载」即可秒挂 `/content/drive/MyDrive`；挂载成功后卡片亮起绿色 `Drive 已挂载` 徽章并提供「云盘」快捷入口直达内置文件浏览器。
  - 在对话中可直接让 AI 调用 `mount_colab_drive` 协助挂载并衔接后续训练/文件操作。

### 稳定性与体验优化
- **网络与代理抗断连升级（解决频发 `SSLEOFError`）**：
  - 在 `auth_adapter.py` 中新增按账号隔离的 Keep-Alive `AuthorizedSession` 连接池（按凭证指纹自动校验并在重登/退出时清理），避免每 15 秒刷新反复重做 TLS 握手，显著降低代理环境下偶发 `UNEXPECTED_EOF_WHILE_READING` 报错并提升刷新速度。
  - 对纯只读接口（`fetch_raw_ccu_info`、`list_assignments_with_retry`）加入总预算封顶（≤15s）的瞬断自动重试与坏连接自愈重建（遇超时最多补试 1 次，断网不卡死面板；HTTP 401/403 不浪费重试）。
  - 将冗长的英文 urllib3/OpenSSL 堆栈翻译为简明中文诊断提示（保留关键异常类型便于排障）。

### 修复与依赖升级
- **修复 `G4 / H100` 单规格机型高内存参数导致 HTTP 400 的问题**：
  - 在 `resolve_hardware()` 中限定仅 `{CPU, T4, A100}` 允许传 `shape=hm`，单规格机型（`G4 / L4 / H100 / V5E1 / V6E1`）自动忽略 `high_mem`；同步更新费率与硬件目录（补充 `G4` 96 GB 显存标注）并在 `build_merged_catalog()` 中对旧缓存强制兜底。
- **升级上游依赖**：`google-colab-cli` 升级至 `>=0.8.1,<1.0.0`，单元测试扩充至 94 项。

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
