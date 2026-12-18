# Codex 0.177.4：同一会话切换 provider 后恢复

当前基于官方 `rust-v0.177.4`，升级源码位于 `codex-0.177.4`。旧的 0.174.0 源码和运行时保留用于回退。

VS Code 版为独立扩展 **Codexy 0.11.0**（`codexy-local.codexy`），界面来源为官方 `26.1209.41427`，支持显示模型声明的 Max、Ultra 和 Persistent 选项。紧凑聊天记录支持编辑区标签页和底部 **Codexy Chats** 面板，运行中的会话置顶，聊天区保持原布局。CLI 中输入 `/vscode`，可在回答结束后将原会话接续到插件；也可以从 Codex & Claude Chats 的会话菜单打开或指定来源。使用说明见 [vscode-official](vscode-official/README.md)。此前的简化侧栏 `0.1.0` 保存在 [vscode-extension](vscode-extension/README.md)。

## 使用

已安装快捷命令 `codexy`。在你的项目目录打开 PowerShell 或 CMD 后可以直接执行：

定制 CLI 支持在输入框中执行 `/provider`、`/provider RTOC`、`/provider openai`，也可使用 `/model_provider` 别名。在回答进行中提交切换命令，会等待回答结束后进行进程内热重载，终端与后端 PID 保持不变，沿用同一会话 ID、历史、模型、推理强度和草稿。

`/account` 在终端内选择 Codex Accounts Manager 已共享的官方账号；`/account reload` 应用当前 `CODEX_HOME/auth.json`，并使当前会话使用官方渠道。账号选择只由命令触发，不监听凭证文件变更。`/vscode` 将原会话接续到同一 `CODEX_HOME` 的 Codexy 插件；插件确认就绪后，终端自动退出以释放占用。快捷启动需要 PATH 上的 Node.js 22 或以上版本。完整命令说明见 [npm-cli](npm-cli/README.md)。

```powershell
# 新会话：官方登录 / RTOC 中转
codexy -c model_provider=openai
codexy -c model_provider=RTOC

# 先退出当前会话，再用同一 ID 切换 provider 恢复
codexy resume <会话ID> -c model_provider=RTOC
codexy resume <同一会话ID> -c model_provider=openai
```

该命令位于用户 PATH 已有的 `C:\Users\17718\AppData\Local\Microsoft\WinGet\Links\codexy.exe`，转到本目录的 `scripts/launch.py`；使用固定的 Python 3.11 路径，保留当前工作目录和参数。原 `codex` 命令继续使用原安装。安装位置、解释器路径和 SHA256 记录在 `shortcut-install.json`，移动本项目后需重新运行 `scripts/install_shortcut.py` 更新入口。

也可以继续使用完整脚本路径：

先退出正在使用该会话的 Codex，再在 PowerShell 中执行：

```powershell
cd D:\vs_edu\codex-provider-resume

# 用官方登录继续同一会话
.\Resume-Codex.ps1 -SessionId <会话ID> -Provider openai

# 退出后，用已配置的 RTOC 中转继续同一会话
.\Resume-Codex.ps1 -SessionId <同一会话ID> -Provider RTOC
```

目标渠道不支持原模型时，增加 `-Model <模型名>`。

这两个入口用于交互式终端的新会话和恢复。非交互式 `codex exec` 仍受官方 remote 模式的参数限制，不支持传入 `model_provider` 覆盖。

也可以使用原生参数：

```powershell
.\codex-custom.ps1 resume <会话ID> -c model_provider=RTOC
.\codex-custom.ps1 resume <会话ID> -c model_provider=openai
```

当前 CLI 基于 `0.177.4`，终端界面增加了原生渠道和账号命令，并配合定制后端。启动脚本自动建立仅监听 `127.0.0.1` 的认证连接，终端退出后关闭私有后端，不连接原来的共享 daemon。连接令牌仅保存在内存和终端进程的环境中。

日常使用仍读取原有 Codex 配置和登录信息；启动脚本不替换全局 `codex` 安装，不复制凭据到本项目。官方 OAuth 的正常刷新由上游认证代码处理。

## 行为

- 显式指定 `model_provider` 时，以目标 provider 恢复原会话 ID。
- 未指定 provider 时，继续使用该会话最后保存的 provider。
- 仅修改模型或推理强度时，保留会话原 provider。
- 恢复成功后，通过上游已有的设置保存机制记录当前 provider，即使未发送新消息也能在下次恢复。
- 目标 provider 必须已配置，且满足管理策略要求。
- 切换时重新启动会话运行时，沿用各 provider 原有的认证方式。
- 会话仍被当前后端的其他客户端占用时，拒绝切换并提示先退出。

聊天记录中的加密推理和压缩上下文仍需目标服务兼容。本补丁保留历史原文；不会自动删除推理记录来绕过服务端错误。

## 目录

- `codex/`：官方源码和定制修改，分支 `provider-resume`。
- `scripts/build.py`：构建、格式检查和相关测试。
- `runtime/`：官方终端及资源、定制后端和 SHA256 清单；请通过上面的脚本启动。
- `.toolchain/`：本项目使用的 Rust、MSVC 和 Windows SDK。
- `source-provenance.json`：源码归档和上游提交信息。

## 构建和验证

需要 Python 3.11+。构建工具保存在本目录，Rust 版本为 `1.99.1`。

```powershell
python .\scripts\prepare_git.py
python .\scripts\prepare_frontend.py --release 0.177.4
python .\scripts\upgrade_177.py fetch
python .\scripts\upgrade_177.py fmt
python .\scripts\upgrade_177.py build --offline
python .\scripts\upgrade_177.py package --offline
python .\scripts\upgrade_177.py test --offline
python .\scripts\validate_launcher.py --runtime .\runtime-0.177.4 --seed-runtime .\runtime --model gpt-6.3-astra
python .\scripts\validate_live.py --runtime .\runtime-0.177.4 --model gpt-6.3-astra --provider RTOC
```

`--proxy` 只影响该次构建进程。无需代理时省略。

官方终端及未修改的 code-mode host 从官方 npm 包获取，校验 registry 元数据中的 SHA512；不执行全局安装。本机只编译 app-server 和 exec-server，避免重新编译未改动的 UI 和 V8。Git 依赖按上游锁定提交浅拉取。

已将发布源码锁文件中 182 个内部 workspace 包的版本从 `0.0.0` 同步为源码声明的 `0.174.0`；外部依赖的版本、Git 提交和校验和保持上游锁定值。

当前使用上游 `dev-small` 配置构建后端，以降低本机内存和磁盘占用；它未启用发布优化。构建助手只对指定大型 crate 使用固定 Rust 版本的串行编译调度参数，不修改全局环境。

`validate_launcher.py` 需要当前 Python 环境中的 `pywinpty`，通过真实 Windows 伪终端验证两个 PowerShell 入口。`validate_live.py` 使用独立历史目录和内存中的官方外部令牌认证接口进行小额真实请求，不复制登录文件，也不刷新原来的 OAuth 凭据。实际结果见 [VALIDATION.md](VALIDATION.md)。
