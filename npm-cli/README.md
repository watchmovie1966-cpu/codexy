# Codexy CLI

Windows x64 版 Codex CLI，支持在同一会话 ID 上热切换模型来源和官方凭证，并接续到 VS Code 的 Codexy 插件。基于官方 0.177.4 终端界面，发行版本为 `0.177.4-codexy.10`。

本版修复带前置配置参数的后台启动命令，例如 `codexy -c model_provider="RTOC" app-server`，被误加 `--remote` 的问题。交互式聊天继续连接本机认证后台，原会话内的渠道和账号切换能力保留。

启动终端前会验证本机后台的认证 WebSocket 连接、初始化和只读请求。后台开始监听后仍未就绪时，会在有限时间内重试连接；启动失败会明确提示，不对已有会话执行恢复或修改。搭配 VS Code Codexy 0.13.0，可在 CLI 切换账号后，到插件执行 `/account` 再选相同账号应用，并通过 `/status` 核对当前会话的渠道及后端账号。

## 安装

需要 Windows x64 和 Node.js 22 或以上版本。

```powershell
npm install -g @agentself/codexy
codexy --version
```

Windows 的 VS Code 底部终端如果多行粘贴呈逐字输入，或第一行提前发送、其余文字排队，运行：

```powershell
codexy fix-terminal
```

命令自动备份 VS Code 用户设置，启用 Win32 输入协议并保留整段粘贴标记。保留 JSONC 注释和其他设置；配置已正确时不重复修改或备份。只在明确运行命令时修改设置，启动时的兼容提示不写文件。此命令无需准备模型运行时，不连接模型或恢复会话。

使用独立配置文件、其他 VS Code 发行版或自定义用户数据目录时，指定该配置文件的实际路径：

```powershell
codexy fix-terminal --settings "D:\VSCodeProfile\User\settings.json"
```

命令设置的两项值是：

```json
{
  "terminal.integrated.enableWin32InputMode": true,
  "terminal.integrated.ignoreBracketedPasteMode": false
}
```

保存后退出当前 Codexy，再新建终端并用 `codexy resume <原会话ID>` 恢复。运行中的 CLI 不会重新进行启动时的终端协议协商；此项修复不需要更换模型后端或清理会话。

安装时会拉取固定版本的官方 Windows 运行时依赖，Codexy 包提供定制终端界面、后端与执行辅助程序。首次启动会在用户本地缓存目录中组合匹配的运行时，后续启动复用缓存。可通过 `CODEXY_RUNTIME_CACHE` 指定缓存根目录。启动器使用 Node.js 和 Windows Job Object 管理私有后台。

## 使用

本版本可直接为内置 `openai` 渠道配置请求头，不需要另建兼容渠道。在 `CODEX_HOME/codexy.toml`（默认 `~/.codex/codexy.toml`）中写入：

```toml
[model_providers.openai.http_headers]
version = "0.177.4"
```

此配置仅由 Codexy 的启动器传给后端，渠道 ID 继续使用 `openai`，共享 `config.toml` 保持可供旧官方客户端读取。修改后启动新的 Codexy 后端即可生效。VS Code 插件 0.12.0 也读取同一个文件，并提供 **Codexy: 配置 OpenAI 请求头** 命令。

在对话输入框输入以下命令：

| 命令 | 功能 |
| --- | --- |
| `/provider` | 在终端内选择已配置渠道，官方渠道置顶，避免被首屏八行列表隐藏。 |
| `/provider RTOC`、`/provider openai` | 切换到指定渠道，`/model_provider` 为别名。 |
| `/account` | 选择 Codex Accounts Manager 本地共享的官方账号。 |
| `/account 邮箱或账号ID` | 直接选择唯一匹配的共享账号。 |
| `/account reload` | 应用当前 `CODEX_HOME/auth.json`，例如刚在账号插件中切换的凭证。 |
| `/vscode` | 等当前回答结束，将原会话打开到 VS Code 的 Codexy 插件中继续。 |

`/vscode` 需要 Codexy VS Code 插件 0.8.0 或以上版本，更新插件后重新加载窗口。CLI 与插件必须使用同一个 `CODEX_HOME`。命令会先确认插件已就绪，然后自动退出终端会话、释放私有后端，再让插件显示原会话。ID、历史、渠道和项目目录继续沿用；VS Code 资源管理器保持原目录。插件尚未启动时，会尝试通过 PATH 上的 VS Code 唤起；插件未安装或准备失败时，终端会话保留。多个窗口可用时优先使用当前获得焦点的窗口，否则优先匹配项目目录。

已在运行的旧版 CLI 需要退出并用 `codexy resume <会话ID>` 恢复一次，才能使用新增的原生 `/vscode` 命令。接续后如需回到终端，可先退出插件中的该会话，再用相同 ID 恢复。

切换会等待当前回答及该私有后端上的其他回答结束，再在同一后端进程内重载当前会话的模型运行状态。终端与后端进程保持原 PID，保留同一会话 ID、历史、模型、推理强度和未提交草稿。模型连接会重新建立；不会重启整个后端。命令在本地处理，凭证文件变更本身不会触发切换。

`/account` 读取账号插件已有的 AiDeck 共享镜像，默认位于 `~/.ai_deck/accounts/codex/accounts`；支持 `AIDECK_DATA_DIR`，也可用 `CODEXY_ACCOUNTS_DIR` 指定账号目录。账号未出现在列表时，可先在 Codex Accounts Manager 中登录或选择该账号，或在插件中切换后运行 `/account reload`。账号选择只在明确提交命令后写入当前 `CODEX_HOME/auth.json`，不会修改账号插件的加密存储。

`/account` 和 `/account reload` 会让当前会话使用官方凭证：当前是中转时切到 `openai`；当前已使用官方凭证（例如 `openai`、`openai-compat`）时保留该渠道。其他会话的渠道保持原样，配置文件的默认渠道不变。主对话中支持上述命令；侧边子对话请先返回主对话。

```powershell
codexy
codexy -c model_provider=openai
codexy -c model_provider=RTOC

# 先退出正在占用该会话的客户端，然后以原 ID 恢复
codexy resume <会话ID> -c model_provider=RTOC
codexy resume <同一会话ID> -c model_provider=openai
```

目标来源需要已在 Codex 配置中定义，模型需要被目标服务支持。每次切换会重建会话运行时，保留原 ID 和历史。加密推理、压缩历史和工具协议的跨服务兼容性取决于目标服务。

默认读取现有 `CODEX_HOME`，配置、登录和历史与现有 Codex 共用。每次交互运行启动仅监听本机回环地址的认证后台，终端退出时清理其子进程。

`codexy --version` 显示基础 CLI 版本 `0.177.4`。npm 包版本另外包含 Codexy 修订号。当前分发只支持 Windows x64。`exec` 等非交互命令保留基础 CLI 的 remote 模式限制。

这是独立定制发行。上游 Apache-2.0 许可和版权声明保存在 `LICENSE`、`NOTICE` 中，运行时来源与校验值记录在 `provenance.json`。
