# Codexy · 官方界面定制版

Codexy `0.13.1` 基于 `openai.chatgpt@26.1209.41427`。独立扩展 ID 为 `codexy-local.codexy`，可从已有 Codexy 版本升级。

0.13.1 配套 CLI `0.177.4-codexy.10`，更新公开安装说明。该 CLI 修复带前置渠道配置的 `app-server` 命令被误加交互式 `--remote` 参数的问题；本版沿用已验证的界面、同 ID 切换及账号状态修复。

0.13.0 修复 CLI 已切到 B、插件仍持有 A 时，再选 B 未重载的问题。账号列表读取 Codex Accounts Manager 的账号元数据，由 Codexy 显式确认选择后调用该插件的切换命令；即使 B 已是磁盘当前账号，也会应用到当前 Codexy 后端。取消选择保留当前后端身份。账号按用户和工作区识别，不能仅凭邮箱判断。

`/status` 读取当前会话实际渠道和模型，并从后端当前持有的登录身份读取官方账号。额度查询携带会话 ID，跟随该会话的渠道；渠道不提供额度接口时会明确显示。状态页打开期间完成切换也会刷新，不继续展示全局默认渠道或旧账号的额度。

后端继续使用项目内定制的 Codex 0.177.4。配置、登录和历史默认共用当前用户的 CODEX_HOME。扩展命令、侧栏、编辑器和设置命名空间均与官方版隔离。

支持内置 OpenAI 请求头配置的 Codexy 后端可以读取 `CODEX_HOME/codexy.toml` 中的以下覆盖配置，渠道 ID 继续使用 `openai`。旧版官方客户端不会读取这个 Codexy 专用文件：

命令面板执行 **Codexy: 配置 OpenAI 请求头** 可直接打开这个文件，已有配置不会被覆盖。

```toml
[model_providers.openai.http_headers]
version = "0.177.4"
```

以后修改请求头版本只需调整这个值，再启动新的 Codexy 后端。无需为请求版本另外创建渠道；官方账号认证、默认地址和会话 ID 沿用原有 OpenAI 逻辑。未配置时使用后端默认请求版本。字段合并和请求捕获验证说明见 `../compat/README.md`。

0.11.0 将编辑区聊天记录改为紧凑单行：每行 26 像素，列表内容最多 360 像素宽；完整目录放在悬停提示中，去掉重复的大标题和多余留白。搜索、运行置顶和状态同步继续保留。

底部增加与终端等并列的 **Codexy Chats** 面板。执行 **Codexy: 在底部面板打开聊天记录**，或在原聊天记录菜单中点 **Open in panel ↧** 即可打开；**Open in editor ↗** 和编辑区命令继续可用。两处可以同时打开，共用会话名称、运行状态和选择结果，各自保留搜索条件，列表刷新不会抢走聊天输入焦点。

0.10.0 将聊天记录同步到 VS Code 编辑区的独立 **Codexy · Chat history** 标签页，恢复聊天区原有布局。点击原聊天记录菜单中的 **Open in editor ↗**，或执行命令 **Codexy: 在编辑区打开聊天记录**，即可打开；再次执行会显示同一个标签页。标签页可拖到其他编辑组并保持打开，重载窗口时支持恢复。

编辑区列表同步原生聊天列表的会话名称和运行状态，运行中的会话置顶，支持搜索和刷新。点击记录，在 Codexy 侧栏打开原会话，编辑区列表继续保留；隐藏聊天侧栏时也会更新运行状态。列表变化不会修改当前会话历史或草稿。

0.8.0 接收 CLI 的 `/vscode` 接续请求。使用 Codexy CLI `0.177.4-codexy.6` 或以上版本，在当前对话输入 `/vscode`；回答结束后自动释放终端会话，再在插件中显示原会话并继续对话。CLI 与插件需要使用相同的 `CODEX_HOME`，首次升级后重新加载 VS Code 窗口。原会话 ID、历史、渠道和项目目录保持不变；资源管理器保持原目录。本机接口只接受该配置目录下的认证请求，不传递账号凭证，也不会发送聊天消息给外部服务。

0.7.0 增加独立项目目录。资源管理器中的 **Codexy 项目** 保存添加过的文件夹；展开项目可以新建会话或打开该目录的历史会话。点击项目列表标题栏的添加按钮，或运行命令面板中的添加项目目录命令，可添加资源管理器之外的目录。

0.7.1 将项目标识改为 **Project**，放在 **Work locally** 右侧。新会话可点击 **Project** 选择目录，也可以选择其他文件夹；没有运行位置工具栏时，选择器显示在输入框上方。切换项目保留尚未发送的草稿。新会话默认使用本窗口最近选择的项目；首次打开时采用当前 VS Code 工作区。会话创建后目录固定，项目标识显示它保存的目录，悬停可查看完整路径，后续回复和工具命令继续使用该目录。不同项目的会话可在同一 VS Code 窗口中交替使用，资源管理器中的文件夹不随之更换。文件搜索也使用会话项目目录。

项目列表保存在当前 `CODEX_HOME` 的后端项目存储中，重新打开窗口后仍可读取。最近选择的默认项目按 VS Code 工作区保存。原有历史会话无需迁移；打开时沿用会话自身保存的目录。

0.4.2 补全 `Ultra` 的可见性和独立界面开关适配：模型声明支持时显示 `Max`、`Ultra` 和 `Persistent`。点击输入框下的模型控件，明确选中 `6.3 Astra`；普通强度滑块可选 `Max` 和 `Ultra`，右侧 `∞` 控件启用或关闭 `Persistent`。切换渠道和重建界面时保留当前模型及推理强度。仍由后端目录决定各模型支持的选项，不修改账户偏好或默认模型。

在 Codexy 输入框中输入 `/`，选择 **Provider** 或 **Account**，也可以直接输入下列命令：

| 命令 | 用途 |
|---|---|
| `/provider` | 打开已配置渠道列表。 |
| `/provider RTOC`、`/provider openai` | 直接切换渠道，`/model_provider` 也是同一命令。 |
| `/account` | 从 Codex Accounts Manager 的已有账号中选择并应用官方凭证；当前会话在中转时切到官方渠道。 |
| `/account reload` | 应用已写入当前 `CODEX_HOME` 的凭证；当前会话在中转时切到官方渠道。 |
| `/status` | 查看当前会话渠道、模型、后端账号及此渠道可用的额度信息。 |

回答进行中提交的切换会排队，等当前回答结束后执行。在同一后端进程内重载会话及凭证，保留原生主机连接和现有 Webview 页面，不重启插件界面。原会话 ID、历史、模型、推理强度和输入草稿保持不变。账号命令按需执行，凭证文件变更本身不会触发切换。Codex Accounts Manager 如提示重载 VS Code，可选“稍后”。账号选择器与 Codexy 需要使用同一个 `CODEX_HOME`。账号命令从中转切到 `openai`；已在 `openai` 或 `openai-compat` 等使用官方凭证的渠道时保留该渠道。完成提示显示实际渠道。其他会话的渠道和配置文件默认渠道保持原样。

命令面板和 Codex & Claude Chats 的原入口也可继续使用。

Codex & Claude Chats 2.6.20 的会话菜单包含 **在 Codexy 中打开**，来源选择区包含 **在 Codexy 中继续**。将 `codexWorkspaceChats.codexOpenTarget` 设为 `codexy` 后，单击 Codex 会话也会直接打开 Codexy。默认仍通过官方扩展打开。`apply_chats_compatibility.py` 仅适用于旧的 Codexy 0.2.0 安装。

官方前端依赖 `chatSessionsProvider`、`languageModelProxy` 两项 VS Code 实验 API。本地安装脚本会只为 `codexy-local.codexy` 增加运行参数授权；完全退出并重启 VS Code 后生效。

普通打开历史聊天时沿用该聊天已保存的 provider。界面启动等待为 180 秒，以适应 Windows 首次加载。

安装包为 `dist/codexy-0.11.0.vsix`。更换安装位置后，可设置 `codexy.backendPath` 和 `codexy.pythonPath` 指向定制后端与 Python 3.11+。界面辅助 CLI 路径记录在安装包内的 `out/codexy-runtime.json`。移动整个项目时需重新构建安装包。

构建和验证：

```powershell
python .\scripts\build.py --dev
python .\scripts\audit.py
node .\tests\reasoning.cjs
python .\scripts\test_host.py --reasoning --ultra --workspace-chats
python .\scripts\test_host.py --controls --hot
python .\scripts\test_host.py --projects --hot
python .\scripts\test_host.py --handoff --hot
python .\scripts\test_host.py --history --hot
python .\scripts\build.py
node .\scripts\enable_api.cjs
code --install-extension .\dist\codexy-0.11.0.vsix --force
```

测试工具使用独立配置、历史和 VS Code 测试实例。`test_host.py` 需要项目 `.toolchain/vscode-test/Code.exe`，`enable_api.cjs` 需要先在 `tools` 目录执行 `npm ci`。验证范围和当前限制见 [VALIDATION.md](VALIDATION.md)。

构建默认读取项目 `.build/vscode-26.1209.41427/upstream/extension` 内已校验的官方发行快照，开发产物放在 `stage-0.4/extension`。官方原包 SHA-256 为 `b4c0783d28434633fdf59a9686e6b1b0a1a225dc64d8de74a1a917635732724e`，原包和校验收据保存在 `.build/vscode-26.1209.41427`。

定制包保留原许可文件 `UPSTREAM-LICENSE.md` 和内嵌版权信息。公开发行使用 `agentself.codexy`，公开包的运行时与实验 API 配置见 [Open VSX 安装说明](README.openvsx.md)。来源版本和宿主适配记录在 `codexy-provenance.json`，逐文件校验表保存在本地审计产物中。
