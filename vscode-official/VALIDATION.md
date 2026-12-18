# Codexy 官方界面版验证

0.13.0 已发布到 Open VSX `aiself.codexy`。公开版本页、latest 和搜索均返回 0.13.0；匿名完整下载 229,300,203 字节，SHA256 `8e0806f836e5c159f7104ab2a509e9784e3d2c3ded0b77767c17541882675629`，与发布前通过 GUI 回归的包一致。验证收据：`.release/aiself/codexy-publication-0.13.0.json`，公开包 GUI 回归：`.release/aiself/account-status-validation-0.13.0.json`。npm 同步发布 `@agentself/codexy@0.177.4-codexy.8`，公开下载、匿名安装和 47 个运行时文件哈希通过。

2026-12-17，0.13.0 修复 CLI 已切到 B、VS Code 后端仍持有 A 时，选择 B 被账号插件的“已激活”提前返回跳过的问题。Codexy 读取账号管理插件的账号元数据，自行获取明确的选择，再调用该插件的切换命令。选择已在磁盘激活的账号也会重载当前 Codexy 后端；取消选择不会应用磁盘上的其他账号，工作区和用户 ID 用于区分账号。

`/status` 读取当前会话的 provider/model；官方身份通过后端当前登录会话接口读取，额度查询携带当前 threadId。当前会话为中转且不提供额度接口时显示不可查询，不借用全局官方账号额度。状态页保持打开时完成渠道切换，也会自动刷新。

实际安装版回归：`../.validation/official-ui-20261217-072404/report.json`，`completed=true`。本地模拟账号 A/B 和模型服务验证了“CLI 先写 B，账号管理命令判定 B 已激活且不再改写 auth.json，插件只选一次 B”的实际请求认证头；A/B 额度分别显示 89%/27%。额外验证了磁盘已变 A 时取消选择仍请求 B，以及打开的状态页从官方 B 更新为中转渠道。原 ID、历史、草稿、输入框、后端进程、原生连接及 Webview 文档保留。测试使用真实 VS Code 账号选择界面和账号管理命令替身，没有切换真实用户账号或验证付费服务权限。

账号、状态、热切换和项目路由共 8 项本地测试通过。完整资源审计通过，见 `dist/asset-audit.json`；安装包逐文件比对见 `install-info.json`。官方扩展完整性相对于本次安装前记录的 `../.validation/account-status-official-before-install.json` 核对，以保留此前独立任务安装的会话解锁桥接适配。

2026-12-16，0.11.0 将历史列表改为紧凑单行，同时新增底部 **Codexy Chats** 面板，与终端等面板并列。编辑区和底部使用同一个历史服务与紧凑界面，行高 26 像素、列表内容最大宽度 360 像素，目录放在悬停提示中。原聊天记录菜单保留编辑区入口，并增加底部面板入口。

实际安装版验证：`../.validation/official-ui-20261216-071036/report.json`。同时打开编辑区和底部，实测行高不超过 28 像素、内容宽度不超过 360 像素；较早运行中的会话在两处置顶，两个入口均可打开原会话，隐藏聊天侧栏后运行状态继续同步。搜索、刷新、草稿、输入焦点、Webview 文档和后端 PID 保留均通过。底部打开流程先显示面板容器再聚焦视图，避免未显示容器时直接聚焦的等待问题。

安装版 `/vscode` 接续回归：`../.validation/official-ui-20261216-071103/report.json`。所有模型端点为隔离模拟服务；官方资源审计和安装包逐文件核验见 `dist/asset-audit.json`、`install-info.json`。

2026-12-16，0.10.0 按用户澄清将聊天记录同步到编辑区独立标签页，并撤掉 0.9.0 的聊天区顶部常驻列表。原生聊天记录弹出菜单恢复，增加 **Open in editor** 入口，也可用命令面板 **Codexy: 在编辑区打开聊天记录** 打开。

实际安装版验证：`../.validation/official-ui-20261216-063614/report.json`。确认只有一个独立历史标签页、聊天区没有顶部常驻列表，原菜单入口能显示已有编辑区标签页。较早运行中的会话置顶，点击编辑区记录后进入原会话；隐藏 Codexy 侧栏并结束回答，编辑区状态仍会自动更新。搜索、草稿保留、Webview 文档和后端 PID 均通过验证。模型为隔离模拟服务。

安装版 `/vscode` 接续回归：`../.validation/official-ui-20261216-063637/report.json`，原 ID、历史、渠道和目录继续沿用。官方界面资源审计通过，安装文件与 VSIX 的逐文件核对由 `install-info.json` 记录。编辑区列表读取并同步会话信息，不复制会话数据库或账号凭证。

2026-12-16，0.9.0 将聊天记录改为顶部常驻列表，复用原生会话行、状态和打开逻辑。实际安装版验证：`../.validation/official-ui-20261216-054724/report.json`。保持较早的会话 A 在回答中，再创建并完成较新的会话 B，确认 A 置顶且显示原生 `Working` 转圈标记；点击 A 后仍在原会话中查看，列表保持展开。回答结束后运行标记自动消失，Webview 文档、后端 PID 和输入草稿保持正常。搜索、临时收起/展开、列表不遮挡输入框均通过。模型服务为隔离模拟端点。

安装版 `/vscode` 接续回归通过：`../.validation/official-ui-20261216-054754/report.json`，原会话 ID、历史、渠道和目录保留。官方界面资源审计通过，新增 1 处前端组件适配；官方安装未改变。实际安装文件与 VSIX 的全量比对见 `install-info.json`，历史列表验证收据见 `dist/history-validation.json`。

2026-12-16，0.8.0 增加接收 CLI `/vscode` 命令的本机接口。开发端到端验证：`../.validation/official-ui-20261216-051105/report.json`。真实 Windows 伪终端打开已有会话，在模型回答被保留期间输入 `/vscode`，确认命令排队且未作为聊天消息发给模型；回答结束后终端和私有后端退出，插件显示原 ID 与历史，并从原输入框完成下一轮消息。会话的渠道和外部项目目录保持不变，资源管理器和配置文件不变，插件后端 PID 与 Webview 文档保持不变。

本机安装的 0.8.0 通过账号和渠道回归：`../.validation/official-ui-20261216-051703/report.json`，聊天区、输入框、宿主连接及后端均保留。所有模型服务和账号凭证为隔离模拟值。本机接口只在显式命令后接收原会话 ID，不复制凭据或会话数据库。

最终安装包验收：`../.validation/official-ui-20261216-052233/report.json`。使用已安装的插件和精确解包的 CLI npm 归档，首次运行从压缩包组合运行时，并逐一核对前端、后端、执行辅助程序 SHA256。`cli-handoff-report.json` 中 `packagedRuntimeAssembled=true`、`sourceProcessesStopped=true`，原 ID 和历史在插件中继续，完成后续模型请求。安装文件与 VSIX 的全量校验见 `install-info.json`。

2026-12-16，0.7.1 将输入框中的“项目”标识改为英文 `Project`，移至原生 `Work locally` 按钮右侧。实际安装副本验证：`../.validation/official-ui-20261216-015512/report.json`，布局记录为同目录 `project-layout.json`。`besideRunLocation=true`、`sameRow=true`，并验证项目菜单可展开、草稿保留、外部目录新建会话、真实终端工作目录、旧会话恢复及文件搜索。此版本的后端和账号切换逻辑沿用 0.7.0。

2026-12-16，0.7.0 增加独立项目目录和项目会话列表。开发验证：`../.validation/official-ui-20261216-012629/report.json`。同一个 VS Code 窗口的资源管理器始终打开项目 A，新会话通过输入框的项目菜单选择带中文和空格的外部目录 B；草稿保留，后端保存 B 的 `cwd` 和原生 `projectId`，模型请求包含 B 的 `AGENTS.md` 指令。分别在 B 和旧会话 A 中运行真实 `exec_command`，未指定工具的 `workdir`，`Get-Location` 返回各自目录。返回 B 时保留同一会话 ID 和 Webview 文档；文件提及搜索找到 B 的独有文件，项目历史按目录区分。

菜单使用顶层浮层，验证它在侧栏可见且未被原版输入框裁切。项目数据保存在隔离测试 CODEX_HOME 的真实后端数据库中。测试模型和凭证使用本地模拟值；实际命令仅查询当前目录，并在隔离测试窗口批准。此结果不代表验收了所有官方功能、远程主机或不同权限配置的组合。

账号和渠道热切换仍采用此前的显式命令流程，回归验证通过：`../.validation/official-ui-20261216-012716/report.json`。回答结束后切换、官方凭证实际请求、同一会话 ID、历史和草稿均保留；聊天区和输入框未卸载，后端、原生连接及 Webview 文档保持不变。

0.7.0 已在本机安装，使用实际安装副本完成同样的项目与工具目录验证：`../.validation/official-ui-20261216-013311/report.json`。最新安装文件和 VSIX 的逐文件校验见 `install-info.json`，安装副本的界面验证由 `dist/gui-validation.json` 记录。

2026-12-15，0.6.1 修复了账号切换后聊天区域重新加载的问题。0.6.0 虽保持进程和 Webview 文档不变，但官方宿主仍会将账号更新当作登录状态变化，清空聊天历史/分页缓存并卸载输入框。新版本仅在受控的热切换期间保留现有聊天视图，并屏蔽目标会话的临时关闭、启动、未加载和空闲通知；正常的登录失败、删除、归档和回答事件继续传递。

旧版复现报告：`../.validation/official-ui-20261215-052036/chat-continuity.json`，历史消失和输入框卸载均为 true。安装版修复验证：`../.validation/official-ui-20261215-060118/report.json`，`chatHistoryStayedVisible=true`、`composerStayedMounted=true`，同时校验新账号凭证的实际模型请求。`/account reload` 连续采样 167 次、`/account` 选择器路径采样 224 次，均未观察到历史消失或输入框卸载。

0.6.1 已本机安装，18,001 个安装文件与 VSIX 完整比对通过，官方扩展未改变。VSIX SHA256 为 `5f5857088a98ce70fab53e15ee8fc8760776ba9246831e22f003dc53e6685e8d`。使用的账号和模型服务均为隔离模拟值。全局渠道联动和配置文件同步需求已取消，本次未实施。

2026-12-15，Codexy 0.6.0 已实现进程内热重载。切换使用 `codexy/runtime/reload` 释放会话模型运行状态或主动重载凭证，不再重启后端、原生主机连接或 Webview 文档。

开发版本验证：`../.validation/official-ui-20261215-034559/report.json`。已安装版本验证：`../.validation/official-ui-20261215-035451/report.json`。两份报告均为 `completed=true`，并包含 `backendProcessUnchanged`、`hostBridgeUnchanged`、`webviewDocumentUnchanged` 三项检查。安装副本中的原生 app-server PID 为 6764，在同一轮渠道和账号切换中保持不变。

验证覆盖 `/` 命令本地处理、等待回答结束、草稿保留、同一会话 ID 与历史，以及官方认证请求 A → B → A。账号选择器使用 Codex Accounts Manager 公共命令的测试替身；模型服务和凭证为隔离模拟值，没有调用真实用户账号验证付费模型权限。

VSIX SHA256：`1d894eaaadb40bb352c4123dd42bd5030747e650c05a6a58e13b7ac252fa0ef2`。安装路径为 `C:\Users\17718\.vscode\extensions\codexy-local.codexy-0.6.0`，18,000 个安装文件与 VSIX 完整比对通过。官方扩展文件未改变。包已本机安装，未执行 Open VSX 发布。

以下为此前版本的历史验证。

2026-12-14，Codexy 0.5.0 新增对话命令 `/provider`、`/model_provider`、`/account` 和 `/account reload`。运行中的回答结束后执行排队操作。账号选择由 Codex Accounts Manager 命令完成，Codexy 随后重连自己的后端并恢复原会话。凭证文件变更本身不会触发切换。

隔离 VS Code 使用已安装的扩展、模拟的账号选择器和本地服务。测试核对了 `/` 菜单、命令不会发给模型、排队期间进程继续运行、草稿和会话 ID 恢复，以及切换后模型请求的凭证确实从账号 A 换到账号 B、再切回 A。测试报告位于 `../.validation/official-ui-20261214-074856/report.json`，使用的凭证均为模拟值。

2026-12-14，Open VSX 公开包为 `agentself.codexy@0.4.2`。平台实际包上限为 268,435,456 字节；保留全部界面文件并使用无损 XZ 资源封装后，公开 VSIX 为 229,294,368 字节，SHA-256 为 `988e8a3d59c77fce2ab59ac23225e5d122958444a4ef759ea5c9f965f9f1742a`。

公开版首次启动使用已配置的 Python 准备 17,976 个界面文件，显示进度，并校验压缩包与完整文件树。并发准备使用进程间锁，后续启动读取就绪标记。四项辅助测试覆盖首次准备和缓存、损坏包保留旧文件、拒绝目录越界以及并发启动。公开版在全新目录首次解压后，通过原界面历史恢复、Max/Persistent/Ultra 请求与同会话 A → B → A 检查，证据为 `../.validation/official-ui-20261214-035303/report.json`。

Open VSX 上传已接收，直接从平台 CDN 下载的整包及平台 SHA-256 均与本地一致。2026-12-14 04:04 UTC 核对时，公开版本元数据仍返回 404，尚未确认市场激活；发布者详情接口要求网页登录，发布密钥读取返回 401。收据为 `.release/codexy-publication-0.4.2.json`，不将上传接收和文件下载成功报告为市场已经可安装。

2026-12-14，当前版本为 **0.4.2**，界面来源仍为 `26.1209.41427`，后端仍为 `0.177.4`。

补全 Ultra：可见性集合加入 `ultra`，模型查询使用调用方的 `includeUltraReasoningEffort`，移除另外一层界面实验开关过滤。仍保留后端模型支持范围、调用方明确排除 Ultra 的要求以及 Copilot 的限制。实际构建模块的测试覆盖本地和 ChatGPT 账户偏好两条路径。

界面回归检查同时验证 Persistent、Max 和 Ultra 的选择。Ultra 发给 app-server 的值为 `ultra`，GPT-6.3 Astra 后端按官方模型目录映射为 Responses 请求中的 `xhigh`。Ultra 在 B → A 渠道切换后保留，原会话 ID、历史和模型一致。测试使用本地模拟服务，验证界面与参数，不代表已验收真实服务上的自动委派和长任务效果。

开发界面证据：`../.validation/official-ui-20261214-031842/report.json`。实际安装文件的同样测试通过，证据为 `../.validation/official-ui-20261214-032229/report.json`，菜单快照为同目录 `reasoning-ultra.json`。安装后的复测和安装包逐文件核验由 `dist/gui-validation.json`、`install-info.json` 记录。

以下为 0.4.1 的验证记录。

2026-12-14，当前修复版为 **0.4.1**，官方界面来源 `26.1209.41427`，定制后端 `0.177.4`。

推理选项修复仅扩展界面的可见性集合，保留模型目录支持范围、Ultra 功能开关和 Copilot 的 Medium 限制。`node tests/reasoning.cjs` 执行实际构建的界面模块，验证本地偏好和 ChatGPT 账户偏好两条路径，不写入账户设置。

隔离 VS Code 界面测试通过：明确选择 GPT-6.3 Astra 后，原版 `∞` 控件启用 Persistent；输入框发送的 `turn/start` 为 `persistent`，后端按官方逻辑映射为 Responses 请求中的 `reasoning.effort=disabled`。关闭 Persistent 后，原版滑块选择 Max，Responses 请求为 `reasoning.effort=max`。同时验证原 CLI 会话、Codex & Claude Chats 打开与 A → B → A 切换的同一 ID、历史和模型保留。

冷恢复时，先从仍在加载的会话读取实际模型及推理强度，再传给目标渠道，并在新建界面宿主的首次恢复请求中带上相同设置。实际安装文件的复测验证了 A → B 时保留 Max，在 B 选择 Persistent 后切回 A 仍发送 Persistent，不修改全局配置。

最终证据：`../.validation/official-ui-20261214-031000/report.json`；菜单快照为同目录 `reasoning-persistent.json`、`reasoning-max.json`。该测试使用本地模拟端点，验证界面与请求参数；不将其报告为官方或中转服务长任务持续运行的验收。安装后的复测与逐文件安装核验由 `dist/gui-validation.json`、`install-info.json` 记录。

以下为历史版本记录。

当前版本为 Codexy 0.3.0，界面来源升级到官方 `26.1201.41126`，继续使用定制的 0.174.0 后端。原始发行包已按 Open VSX 的 SHA-256 收据校验。

新版界面通过了 CLI 历史恢复、原版输入框发送消息、Codex & Claude Chats 打开原会话，以及 A → B → A 的渠道切换。原会话 ID 和历史保持一致。渠道切换会重建本地界面宿主和私有后端，再回到同一会话。启动等待为 180 秒，额外的标题栏渠道图标保持隐藏。

界面测试使用本地模拟服务。最近一次成功结果由 `dist/gui-validation.json` 记录，资源校验保存在 `dist/asset-audit.json`。界面资源中 13,079 个文件与原件一致，390 个文件仅进行了扩展标识调整，另有 1 个宿主文件加入连接适配。官方已安装扩展关键文件校验和保持一致。其他官方功能尚未逐项验收。

以下为 0.2.0 的历史验证记录。

2026-12-09，官方前端快照 `26.1111.21308`，定制后端 `0.174.0`。

真实 VS Code `1.148.0` 测试实例，独立用户目录、配置和会话数据库，本地模拟 Responses 服务：

- 原版 React 界面加载，并显示之前由 CLI 创建的聊天历史。
- 通过原版输入框发送消息，后端实际完成一轮回答。
- 原版界面 A → B → A 渠道切换，保持同一会话 ID，重连后保留完整历史。
- 两个模拟服务分别收到自己的认证信息；切换没有修改 `config.toml`。
- 官方扩展与 Codexy 同时加载并注册各自命令。设置、侧栏、会话类型和编辑器标识已隔离。

证据：`../.validation/official-ui-20261209-023007/report.json`，会话 `01a258a3-3937-77a2-8c1b-3556b7784702`。

该共存检查验证扩展注册与 Codexy 界面流程。本机官方扩展先前降级的 `0.164.0` 后端在独立测试库中出现 SQLite 初始化失败；因此不将它报告为两个不同后端同时操作同一数据库的完整兼容性测试。官方已安装文件保持原样。同一聊天应只由一个客户端占用。

逐文件资源校验结果保存在 `dist/asset-audit.json`，校验官方资源、命名空间改动、服务域名、认证枚举、HTTP 标头以及官方已安装扩展的关键文件。

真实官方和 RTOC 服务的 OpenAI → RTOC → OpenAI 调用，已由同一个定制后端在此前独立验证中通过，证据为 `../.validation/vscode-live-20261209-010918/report.json`。本次官方界面测试使用本地模拟服务，未重新执行界面到真实服务的端到端请求。

本次未逐项验收云端任务、远程主机、WSL、MCP、语音和宠物等所有官方功能。界面资源保留不等于这些功能与本地定制后端的全部组合均已验证。跨服务的加密推理、压缩上下文和模型支持仍取决于目标服务。

Codex & Claude Chats 2.6.20 兼容更新在隔离 VS Code 中通过。测试从会话列表查到已存在的 CLI 会话，经扩展消息打开到 Codexy 并发送消息，经列表的来源选择操作切到模拟来源 B，再用 `codexy.switchProvider` 命令切回 A。验证了原会话 ID 和历史保留、请求路由、全局配置无写入，以及安装清单仅保留命令面板入口。证据见 `../.validation/official-ui-20261209-030958/report.json`。

Codexy 启动修复。2026-12-09 的本机日志显示 app-server 已完成初始化，侧栏界面随后触发 30 秒的 `renderer_ready_timeout`。该次日志记录的界面路由挂载用时约 100 秒。现有安装的界面启动等待及桥接等待均延长至 180 秒。对安装文件中的启动计时器验证了 100 秒就绪与 180 秒超时两条路径。使用本机安装的 Codexy 和 Codex & Claude Chats 在隔离 VS Code 中完成了界面启动、原会话恢复和来源往返切换。证据见 `../.validation/official-ui-20261209-032127/report.json`。
