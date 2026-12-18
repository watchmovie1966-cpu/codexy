# Codexy

Windows x64 上的 Codex 定制客户端，由 aiself 发布。`0.13.1` 的界面基于 `26.1209.41427`，连接外置 Codexy 定制后端，在同一会话 ID 上热切换官方和自定义模型来源。切换会等待当前回答结束，保留聊天界面、历史、模型、推理强度和输入草稿。

0.13.1 配套 CLI `0.177.4-codexy.10`，修复 CLI 以带前置渠道配置的命令启动 `app-server` 时出现的 `--remote … only supported for interactive TUI commands` 报错。沿用 0.13.0 的账号切换和 `/status` 修复，界面功能保持一致。

0.11.0 支持在资源管理器中按项目目录管理会话，聊天记录可在编辑区或底部面板打开。匹配的 CLI 可以通过 `/vscode` 将原会话交给插件继续，保留会话 ID、历史和目录；交接会等待 CLI 当前回答结束。

0.4.2 补全模型支持的 Max、Ultra 和 Persistent 选项，并在切换来源时保留当前模型与推理强度。选择 GPT-6.3 Astra 后，Max 和 Ultra 位于推理滑块上，Persistent 使用右侧的 infinity 按钮。需要目标服务和模型实际支持。

## 安装配置

此扩展包提供界面和连接适配，需要 Codexy 定制运行时和 Python 3.11 或以上版本。先安装并启动一次匹配的 CLI：

```powershell
npm install -g @agentself/codexy@0.177.4-codexy.10
codexy --version
```

首次启动会准备运行时，默认目录为 `%LOCALAPPDATA%\Codexy\runtime\0.177.4-codexy.10`，也可由 `CODEXY_RUNTIME_CACHE` 指定。本版本使用这套带热切换和内置 OpenAI 请求头配置能力的后端 `0.177.4`；插件本身不包含这些可执行程序。

在用户设置中填写本机实际的绝对路径，`backendPath` 和 `cliExecutable` 分别指向上述运行时 `bin` 目录中的 `codex-app-server.exe` 和 `codex.exe`。设置值需要使用展开后的完整路径。

从旧版本升级时，也需要把这两项路径更新到 `0.177.4-codexy.10` 的缓存目录；安装新插件不会自动替换你已明确配置的旧后端路径。

为适配 Open VSX 的包大小限制，完整界面资源以无损压缩包提供。首次启动使用配置的 Python 在扩展目录准备资源，VS Code 会显示进度；完成后后续启动直接使用已准备的界面。界面文件保持完整，首次准备期间请等待进度结束。

```json
{
  "codexy.backendPath": "D:\\Codexy\\runtime\\bin\\codex-app-server.exe",
  "codexy.cliExecutable": "D:\\Codexy\\runtime\\bin\\codex.exe",
  "codexy.pythonPath": "C:\\Python311\\python.exe"
}
```

界面使用 VS Code 的 `chatSessionsProvider` 和 `languageModelProxy` 实验 API。执行 **Preferences: Configure Runtime Arguments**，在打开的 `argv.json` 中将 `aiself.codexy` 加入现有的 `enable-proposed-api` 列表，然后完全退出并重启 VS Code。

```json
"enable-proposed-api": ["aiself.codexy"]
```

已安装本地试验版 `codexy-local.codexy` 时，先禁用该版本再启用公开版，避免相同的命令和视图标识重复注册。

## 使用

命令面板执行 **Codexy: 打开侧栏**。默认共用当前用户的 `CODEX_HOME`，可通过 `codexy.codexHome` 指定其他目录。

使用支持内置 OpenAI 请求头配置的 Codexy 后端和 0.12.0 或以上的启动适配时，可在 `CODEX_HOME/codexy.toml` 中直接配置原 `openai` 渠道：

命令面板中的 **Codexy: 配置 OpenAI 请求头** 会打开此文件。

```toml
[model_providers.openai.http_headers]
version = "0.177.4"
```

该值控制发给服务端的 HTTP `version` 请求头，不需要额外的兼容渠道。未配置时沿用后端默认值；修改后需要启动新的后端进程。官方登录和默认推理地址保持不变。此能力由所配置的后端提供，旧后端需要先升级。

恢复聊天后执行 **Codexy: 切换当前会话渠道**。目标 provider 需要已在 Codex 配置中定义。保持原会话 ID 和历史，跨服务的模型、加密推理和压缩上下文兼容性取决于目标服务。

输入 `/provider` 选择渠道，或使用 `/provider openai`、`/provider RTOC`。`/account` 从 Codex Accounts Manager 的已有账号中选择，再将明确选中的账号应用到当前 Codexy；即使 CLI 已选中相同账号，也会重新应用。`/account reload` 主动应用当前 `CODEX_HOME/auth.json`。当前会话在独立 API Key 中转时，账号命令会切到 `openai`；已在 `openai`、`openai-compat` 等使用官方凭证的渠道时保留该渠道。取消账号选择不改变渠道或当前后端身份，完成提示显示实际使用的渠道。

`/status` 显示当前会话的渠道、模型，以及后端当前持有的官方账号。额度查询跟随当前会话的渠道，渠道未提供查询接口时会明确显示；状态页打开期间完成切换也会刷新。

其他现有会话的渠道保持原样。凭证文件仍共享，但不同 VS Code 窗口需要分别执行账号命令来应用凭证。账号命令不监听凭证文件，也不重启整个后端或重载聊天区。

配合 **Codex & Claude Chats 2.6.25**，可以从会话菜单选择 **在 Codexy 中打开**，或选择来源后 **在 Codexy 中继续**。将 `codexWorkspaceChats.codexOpenTarget` 设为 `codexy` 可将它作为会话列表的默认打开目标；单击记录后需要确认才打开。聊天列表插件也可释放当前窗口中 Codexy 持有的所选会话。

## 验证与来源

在 Windows VS Code 测试实例中，使用隔离配置、模拟账号和模拟服务验证了历史恢复、输入框发送消息、同一会话来源往返切换、回答期间排队、账号认证头、从中转切回官方，以及现有官方兼容渠道的保留。切换期间检查了后端进程、原生主机连接、Webview 文档、历史内容和输入框的连续性。该验证不代表所有模型能力或账号权限均已验收。

这是独立的本地定制发行，不代表 OpenAI 官方发行。上游许可及版权信息保存在 `UPSTREAM-LICENSE.md` 和界面资源中。界面宿主适配来源记录在 `codexy-provenance.json`。
