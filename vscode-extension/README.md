# Codexy for VS Code

独立侧栏，接入本机的 Codex `0.174.0` 定制后端。扩展 ID 为 `codexy-local.codexy`，与官方 `openai.chatgpt` 共存。

## 使用

1. 在 VS Code 打开项目文件夹，点击活动栏中的 Codexy 图标，或从命令面板执行 **Codexy: 打开侧栏**。
2. 选择 `openai`（官方）或已配置的 `RTOC`，输入模型名后发送消息。模型名初始读取原有配置。
3. 用“历史会话”或“输入 ID”恢复已有会话。恢复时保留该会话已保存的 provider 和模型。
4. 回答结束后，使用 Provider 下拉框切换渠道。扩展会关闭自己的旧后端，再按相同会话 ID 恢复；历史不会被清空或 fork。
5. 需要取消回答时点“停止”。命令执行、文件修改及额外权限的审批通过 VS Code 弹窗处理。

编辑器选中代码后，可右键选择 **Codexy: 添加选中代码到对话**。支持流式回答、代码块、命令输出、文件修改摘要、思考摘要、会话历史分页和当前会话 ID 复制。

## 数据和配置

默认沿用当前用户的 `CODEX_HOME`，未设置时为 `C:\Users\17718\.codex`。与 CLI 共用配置、认证和本机会话，扩展不会复制 API 密钥或登录文件，也不会通过切换 provider 修改全局默认配置。

请先退出正在使用同一会话的其他客户端。若后端仍持有该会话，可能需要先释放其占用。

运行时引用 `D:\vs_edu\codex-provider-resume\runtime` 下的定制后端和辅助程序；VSIX 只包含扩展代码，不重复打包整个运行时。默认路径记录在 `runtime-link.json`。移动运行时后，可配置 `codexy.backendPath` 与 `codexy.pythonPath`；需要隔离历史时设置 `codexy.codexHome`。

修改运行路径或 `codexHome` 后，请执行 VS Code 的 **开发人员: 重新加载窗口**。多文件夹工作区的新会话默认使用第一个目录；恢复已有会话时沿用其原目录。

## 安装和开发

```powershell
python .\scripts\package.py
code --install-extension .\dist\codexy-0.1.0.vsix --force
```

这是独立实现的 Codexy 聊天侧栏，不是复制或修改官方扩展的前端包。它不依赖官方专用的实验 VS Code API。云端任务面板、语音输入、完整的官方 diff 审阅界面和全部官方扩展功能不在当前版本范围内。它使用上游后端原有的工具和审批机制。

目前支持 Windows x64、本机 VS Code 工作区。真实服务和长会话加密内容的兼容性取决于目标 provider。

实际验证范围见 [VALIDATION.md](VALIDATION.md)。
