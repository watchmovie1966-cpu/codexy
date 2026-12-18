# 账号切换与官方渠道

本地修订：CLI `0.177.4-codexy.5`，VS Code `0.6.2`。

## 问题与行为

原 CLI 的 `/provider` 按 ID 排序，首屏最多显示八项，`openai` 可能位于首屏之外。原账号命令仅重载凭证并保留当前 provider，因此使用独立 API Key 的中转会话不会因切换官方账号而改走官方。

现在 `/provider` 将 `openai` 和使用官方凭证的兼容渠道置顶。`/account` 与 `/account reload` 的行为如下：

| 当前渠道 | 账号命令完成后 |
|---|---|
| 独立 API Key 中转 | 当前会话切至 `openai`，使用所选官方凭证 |
| `openai` | 保留官方渠道，应用凭证 |
| `openai-compat` 等使用官方凭证的渠道 | 保留该渠道及其请求头配置，应用凭证 |

VS Code 完成提示显示实际渠道。重新选择当前已登录账号并完成凭证写入时，也会激活当前会话的官方渠道；取消选择且没有凭证写入时不改变渠道。

切换等待当前后端上的回答结束，再在原后端进程内重载；原会话 ID、历史、模型、推理强度及草稿保留。其他现有会话的渠道保持原样。凭证文件仍共享，但不同 VS Code 窗口拥有自己的后端；需要应用该账号时，在对应窗口主动执行 `/account reload`。

## 本地使用

安装升级后，等当前回答结束，再重载 VS Code 窗口一次以加载 `0.6.2`。CLI 退出后重新启动 `codexy`，或用 `codexy resume` 恢复原会话。以后执行账号切换命令无需重启后台或重载聊天区。

## 验收证据

验收使用真实终端、真实 VS Code 界面和定制后端，配合隔离的模拟账号及官方/中转接口，检查实际发送的认证头和目标接口。

- 首屏问题复现：`.validation/provider-menu-20261215-084407/report.json`。
- 精确 npm 包及首次运行时组装：`.validation/cli-controls-20261215-091937/report.json`。
- 安装后的 VS Code 文件运行验收：`.validation/official-ui-20261215-091534/report.json`。
- CLI 包收据：`npm-cli/dist/account-route-validation.json`。
- VS Code 安装校验：`vscode-official/install-info.json`。

本轮不改配置文件中的默认渠道、默认模型或输出详细程度，不操作真实账号进行测试，不发布到远端包仓库。
