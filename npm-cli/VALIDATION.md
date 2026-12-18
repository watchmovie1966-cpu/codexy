# Codexy CLI 验证

2026-12-18，`0.177.4-codexy.9` 新增 `codexy fix-terminal [--settings <path>]`：显式备份并修复 VS Code 多行粘贴配置，保留 JSONC 注释及其他设置；遇到临时文件占用限时重试，检测到并发改动则停止写入。普通启动仅提示，不改设置；修复命令不准备模型运行时或恢复会话。27 项本地测试通过。

该版本已公开发布到 npm 并设为 latest。完整匿名下载 159,198,226 字节，SHA256 `125e0446f84bbbf62080d4a7b2562680446409e8855ddf6db3e7210a744e9bd6` 与测试归档一致；空认证配置安装、公开包中的修复命令和 47 个运行时文件哈希均通过。发布收据：`dist/publication-0.177.4-codexy.9.json`；公开安装验收：`dist/public-release-0.177.4-codexy.9.json`。

最终 npm 归档 19 个文件与独立安装副本哈希一致；包内修复命令及原生 VS Code 终端输入流验收通过：`../.validation/vscode-terminal-paste-20261217-161115/report.json`。当前无人值守桌面无法读回系统剪贴板，报告明确记录 `clipboardAvailable=false`，因此本次通过受控终端输入流验证中英文多行、250 ms 分批输入、手动 Enter 后单次完整提交。此前原生系统剪贴板对照记录继续见 `../.validation/vscode-terminal-paste-20261217-092410/report.json`。原生程序字节未改变，渠道及账号切换、同进程、原 ID/历史/草稿及 OpenAI version 请求头回归见 `../.validation/cli-controls-20261217-160359/report.json`。

2026-12-17，VS Code 原生底部终端粘贴回归：`../.validation/vscode-terminal-paste-20261217-092410/report.json`。使用本机相同 VS Code 和 Codexy CLI 的隔离配置、真实终端、原生粘贴命令及本地模型服务。普通中英文多行剪贴板粘贴在两种配置下均通过；对带粘贴边界标记、以 250 ms 间隔到达的片段进行压力验证时，关闭 `terminal.integrated.enableWin32InputMode` 会提前提交前部文字，开启后保持完整草稿，手动 Enter 后三行作为一条消息发送。该结果验证分批输入的差异，不宣称逐次还原了用户所有右键或 Ctrl+Shift+V 操作。

本机已启用 `terminal.integrated.enableWin32InputMode=true`，显式设置 `terminal.integrated.ignoreBracketedPasteMode=false`；原设置文件已备份，修改收据保存在同目录 `local-settings-change.json`。当前运行的 CLI 需要退出并在新终端恢复原会话，才能重新协商协议。本次修改不改变已发布 npm 包字节。

2026-12-17，`0.177.4-codexy.8` 已发布到 npm，并设为 latest。新增启动前认证 WebSocket、initialize 和只读 `thread/loaded/list` 就绪检查；后台监听后尚未就绪时限时重试，启动失败不恢复或改写原会话。用户报告的单次 `Handshake not finished` 未在真实用户会话上复现，新增检查针对后台启动连接尚未就绪的情况，不将其等同于所有连接故障的完整诊断。

21 项 Node 测试通过；归档解出后的真实终端回归见 `../.validation/cli-controls-20261217-082819/report.json`，覆盖原 ID/历史、渠道往返、回答结束后切换、草稿、共享账号选择、官方认证头和 OpenAI version 请求头。运行时沿用已验证的 OpenAI headers 构建，原生程序字节不变。

公开包匿名下载 SHA256 为 `f3122b7253e201b1adbe5ea535f7435c3feceed3629fbf8d56ecf55fc5448a60`，与测试归档一致。空认证配置安装成功，首次组装运行时的 47 个文件哈希一致。验证收据：`dist/public-release-0.177.4-codexy.8.json`；上传和公开 latest 验证：`dist/publication-0.177.4-codexy.8.json`。

2026-12-16，`0.177.4-codexy.6` 增加原生 `/vscode`。新终端构建成功并独立放在 `../runtime-0.177.4-vscode-handoff`，后端和执行辅助程序 SHA256 与上一版本一致。CLI 到 VS Code 的实际界面验证见 `../.validation/official-ui-20261216-051105/report.json`：命令等回答结束后执行，退出终端并释放私有后端，插件以原 ID 显示历史并继续下一轮对话。

原生渠道和账号回归验证：`../.validation/cli-controls-20261216-051117/report.json`。渠道往返、共享账号选择、官方凭证切换、草稿和历史保留、同一进程与配置文件不变均通过。本机接口的认证、重复请求、按 CODEX_HOME 隔离和准备失败保留源控制器由 `tests/vscode-handoff.test.cjs` 验证；与已有控制器测试合计 7 项通过。

最终归档验收：`../.validation/official-ui-20261216-052233/cli-handoff-report.json`。实际 npm 归档包含 16 个文件，空缓存首次解压并组合运行时后三个本地程序 SHA256 与构建产物一致；使用真实伪终端和实际安装的插件完成 `/vscode` 接续。缓存目录发布增加 Windows 临时占用时的限时重试。归档校验值与验收路径在 `dist/package-info.json`，本次仅本机构建和安装，未发布到 npm。

以下为以前版本的验证记录。

## CLI 0.177.4-codexy.4 进程内热重载验证

2026-12-15：`../.validation/cli-controls-20261215-034411/report.json` 的安装包验证通过。终端 PID 为 16688，原生 app-server PID 为 13780；完成渠道往返及官方认证 A → B → A 后两者保持不变。

包为 `dist/agentself-codexy-0.177.4-codexy.4.tgz`，SHA256 为 `cd13c1438153cc614cbeb853fccd8cd1d70ccb74ff98b8102cb15d66ddab976f`。本机快捷入口已启用 `../runtime-0.177.4-hot`。npm 发布尚未执行。

`../.validation/backend-hot-20261215-034539/report.json` 另行验证了运行中的回答不会被重载接口中断、损坏的 auth.json 会被拒绝、后端进程及原会话历史保持不变。控制器与 WebSocket RPC 的 6 项 Node 测试通过。

热重载使用 `codexy/runtime/reload`：暂停新任务准入，确认回答结束后释放指定会话运行状态，或在进程内重载配置凭证并清理旧授权缓存。前端沿用原会话 ID 恢复运行状态；模型连接会重建，整个后端进程保持运行。

模型请求和认证使用隔离配置、模拟服务及合成凭证，没有验证真实官方账号的模型权限或计费。

# CLI 0.177.4-codexy.3 历史验证

2026-12-15 已构建、验证并启用到本机 `codexy` 快捷入口。npm 发布尚未执行。

- 运行时：`../runtime-0.177.4-cli-switch`；基础 CLI 与后端版本均为 0.177.4。
- 安装包：`dist/agentself-codexy-0.177.4-codexy.3.tgz`，SHA256 为 `6d83bc5e4664c4d5c294e5207ade0545ea1edc7b6e50fc5377eca6514062e5df`。
- 真实终端验证：`../.validation/cli-controls-20261215-024044/report.json`，`completed=true`。
- 测试直接运行安装包解出的代码，首次组装运行时后核对定制前端和后端的 SHA256。
- `/provider` 与 `/model_provider` 切换沿用同一会话 ID，实际请求到达相应模拟渠道；命令未作为模型消息发送。
- 回答进行中提交切换会排队，回答结束后重连；未提交草稿通过重连后继续追加并发送的方式验证。
- `/account reload` 与终端共享账号选择器完成官方认证 A → B → A；请求头与模拟凭证相符。
- 原会话历史、模型和推理强度保持有效，全局配置文件内容保持一致，终端正常退出。
- 控制器的 4 项 Node.js 测试通过，覆盖主动重载、共享凭证写入、启动失败回退与接口认证/并发互斥。
- 本机 `codexy --version` 快捷入口检查通过，返回基础版本 `codex-cli 0.177.4`。

认证及模型请求使用隔离的配置目录、模拟端点和合成凭证；本轮未对真实官方账号或中转服务做付费请求验证。

可复用的构建入口为 `../scripts/build_cli_control.py`，完整的打包、验证和本地启用流程为 `../scripts/complete_cli_control.py`。Windows 编译内存参数保存在 `../scripts/rustc_memory.c`，CLI 主程序使用单线程、1024 个代码生成单元、减少 LLVM 名称和 MIR 优化级别 0。
