## 2026-12-14：npm CLI 正式发布 0.177.4-codexy.2

`@agentself/codexy@0.177.4-codexy.2` 已正式发布，公开 `latest` 指向该版本。npm 包版本中的 `.2` 为发布修订号，CLI 基础版本仍为 `0.177.4`。先前 `.1` 已暂存，npm 拒绝直接覆盖，因此更换修订号；程序文件与已验收实现一致。

使用不含 npm 凭据的独立配置，从公开注册表安装成功。11 个安装文件与本地发布 tarball 的 SHA-256 逐一匹配，公开元数据的 SHA-512 integrity 与本地一致。公开安装的命令通过首次运行时准备、版本检查、GPT-6.3 Astra 模拟请求及同一会话 B → A 渠道往返，ID、上下文和认证路由保持一致。原已安装的官方 Codex 和本地 Codexy 未被替换。

证据：`.validation/npm-cli-20261214-060535/report.json`、`npm-cli/dist/public-install-result.json`、`npm-cli/dist/public-payload-validation.json` 和 `npm-cli/dist/publication-0.177.4-codexy.2.json`。此轮模型交互使用模拟服务，不作为真实服务回答质量的验收。

## 2026-12-14：Codexy VS Code 0.4.2 补全 Ultra

补全 Ultra 的偏好可见性和独立界面开关适配。隔离 VS Code 验证了原版滑块选择 Ultra、app-server 接收 ultra、GPT-6.3 Astra 的官方请求参数映射，以及 B → A 切换保留 Ultra。Max 和 Persistent 的界面及发送回归检查同时通过。模拟服务测试记录见 `.validation/official-ui-20261214-031842/report.json`；最终安装验证见 `vscode-official/install-info.json`。

## 2026-12-14：Codexy VS Code 0.4.1 推理选项修复

在官方界面 `26.1209.41427` 中修复 Max、Persistent 被可见性偏好隐藏的问题。模型支持范围和后端不变。原版滑块的 Max、原版 infinity 控件的 Persistent、请求参数、原会话历史恢复及 A → B → A 切换已在隔离 VS Code 和模拟服务中验证。

构建模块同时验证本地偏好、ChatGPT 账户偏好、普通模型不增加不支持的强度，以及原 Ultra/Copilot 限制。验证过程不写账户偏好。详见 [插件验证记录](vscode-official/VALIDATION.md) 和 `vscode-official/dist/gui-validation.json`。持续运行的实际服务效果未在本次模拟测试中验收。

## 2026-12-14 ? Codexy 0.177.4 / VS Code 0.4.0

- ??????? 0.177.4??????? ID ??? provider ??????CLI ???????????????? 26.1209.41427?
- 20 ? provider ??????? 12 ?????????????
- ?? 0.174.0 ???????? CLI ? gpt-6.3-astra ?? B ? A ???ID??????????????? `.validation/launcher-20261214-015102/report.json`?
- GPT-6.3 Astra ???????? ? RTOC ? ????? provider ????????? ID ??????????????????????? `.validation/live-20261214-015102/report.json`?
- ????????????????????????????gpt-6.3-astra ??????????????? `.validation/official-ui-20261214-022042/report.json`?
- npm 0.177.4-codexy.1 ????????????????????????????????????? `.validation/npm-cli-20261214-015924/report.json`?
- ???????????? gpt-6.3-astra ??????? 13 ????????????? 0.164.0 ??????????????????? 14 ????
- ?????????????????????? `active-runtime.json`???????????? 0.177.4???????????????????

# 验证记录

验证日期：2026-12-08。源码基于官方 `rust-v0.174.0`（`2d42293d1d32079068f1e4ed8aa70fdbf146ec01`）。

## 已通过

- 定制 app-server、exec-server 的 Windows x64 原生编译，Rust 1.99.1 / MSVC 14.44 / SDK 10.0.26100.0，使用未优化的 `dev-small` 配置。
- 官方 `0.174.0-win32-x64` 终端及资源包通过 npm registry 元数据中的 SHA512 校验；启动入口输出 `codex-cli 0.174.0`。
- `cargo fmt --all -- --check`、`git diff --check`、Python 语法检查和两个 PowerShell 脚本的语法解析。
- 1325 个 crates.io 归档通过锁文件 SHA256 校验。锁文件只同步 182 个内部包版本，外部依赖记录与上游完全一致。
- Windows Job Object 的私有子进程清理检查。
- 快捷命令 `codexy.exe` 已安装到现有用户 PATH 目录。PowerShell、CMD 的版本检查与 `resume --help` 通过；原 `codex` 仍指向官方安装目录。
- `codexy` 原生入口的真实 Windows TUI 双端点往返通过，检查同一会话 ID、provider 持久化、认证隔离、历史保留及 Ctrl+C 退出后的后端清理。报告：`.validation/launcher-20261208-092304/report.json`；入口安装清单：`shortcut-install.json`。
- Rust provider 配置与策略单元测试：**20 passed / 0 failed**。日志：`logs/20261208-083338-185100-test.log`。
- 原生 app-server 集成测试：**11 passed / 0 failed**，覆盖双端点往返、会话 ID、历史和认证保留、未发新消息的持久化、附着会话拒绝、缺失源 provider 恢复及管理策略。日志：`logs/20261208-090218-124368-test.log`。
- 检查真实验证目录中的 74 个文件，未发现原始访问令牌、刷新令牌、ID 令牌或中转密钥。
- 真实 PowerShell + 官方 TUI 模拟端点往返：原生 `-c model_provider=b` 与 `Resume-Codex.ps1 -Provider a` 均使用同一会话 ID，目标 provider 持久化；请求认证隔离，原始历史和中间轮次传到目标端点。包含正常退出后的后端回收。
  - 报告：`.validation/launcher-20261208-083846/report.json`。
- **真实官方 → RTOC → 官方验证通过**：模型 `gpt-6.1-sol`，三次真实请求均完成并返回随机标记；第四次不指定 provider 恢复仍为 `openai`。整个过程使用同一会话 ID。
  - 报告：`.validation/live-20261208-083524/report.json`。
  - 测试使用独立 `CODEX_HOME` 和历史目录。官方认证通过该固定版本的内存外部令牌接口注入；中转凭据仅放在子进程环境中。未复制登录文件，未刷新原 OAuth 凭据，未改动原安装。

## 验证边界

- 本次交付为官方终端和辅助程序搭配定制本机后端。完整重编译未修改的 TUI 曾遇到内存不足，最终运行包复用同版本官方终端。
- 支持先退出再恢复同一会话，不提供对话中的热切换。
- 真实验证覆盖上述模型与当前两个服务，不代表所有中转都能接受所有历史中的加密推理或压缩上下文。本补丁保留历史原文。
- 真实验证未覆盖 OAuth 刷新、交互式重新登录和长会话压缩。正常使用时认证仍由上游实现处理。
- 未运行整个 Codex 工作区及 Unix PTY 测试套件；运行范围围绕此次修改和 Windows 启动流程。

运行文件及 SHA256 清单见 `runtime/build-info.json`。

运行包编译时的生产源码提交为 `65aacaeaa568cf704e711cb118cdb4118dd6968b`；之后只整理了测试入口和 lint 声明。清单分别记录编译提交和最终源码快照，运行文件保持为通过真实验证的版本。
