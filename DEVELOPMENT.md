# Codexy 跨机器开发

本仓库包含 CLI、VS Code 插件和完整 Rust 源码。当前发布基线为 CLI `0.177.4-codexy.10`、插件 `0.13.1`，原生程序基于上游 `rust-v0.177.4`。

| 路径 | 内容 |
|---|---|
| `npm-cli/` | Node.js 启动器、账号/渠道控制、终端修复、npm 打包和测试 |
| `vscode-official/` | 独立插件的宿主与前端适配源码、构建、发布及 GUI 测试 |
| `codex-0.177.4/` | Rust 终端、后端和同 ID 恢复、热重载、斜杠命令修改 |
| `scripts/` | 开发准备、原生构建、路径解析和校验 |
| `vscode-extension/` | 早期插件，以及现版仍复用的图标、测试服务和进程工具 |
| `dev-lock.json` | 上游提交、原生运行时和官方界面快照的固定版本与 SHA256 |

源码使用普通 Git 目录，不依赖 Git submodule。官方插件部分的组成是“自研适配源码 + 官方已编译界面快照”；不包含完整的上游原始 TypeScript 工程。准备脚本会按固定版本和哈希获取界面快照，组件许可保留在各自的 LICENSE / NOTICE 中。

## 首次准备

要求 Windows x64、Git、Node.js 22+（含 npm）、Python 3.11+；插件调试还需 VS Code。仓库公开，克隆和准备开发环境无需 GitHub 登录或发布凭据。首次检出：

```powershell
git -c core.longpaths=true clone https://github.com/watchmovie1966-cpu/codexy.git
cd codexy
```

之后在同一副本中执行 `git pull --ff-only`。

在仓库根目录运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe scripts/bootstrap_dev.py
```

该脚本执行 `npm ci`，恢复必要的原生工具、组装已发布的开发运行时，并准备固定版本的官方 UI。首次需要联网下载较大的二进制依赖；构建缓存、运行时、node_modules 和个人配置均不进入 Git。整个准备过程不需要模型账号或发布凭据。

仅开发 CLI 可增加 `--skip-ui`。可指定下载代理或共享缓存；缓存文件名见 `dev-lock.json`，所有缓存仍需通过固定 SHA256 校验：

```powershell
.\.venv\Scripts\python.exe scripts/bootstrap_dev.py --proxy http://127.0.0.1:10809
.\.venv\Scripts\python.exe scripts/bootstrap_dev.py --cache-dir D:\CodexyDownloads
```

共享缓存只是避免重复下载，不依赖原机器的源码、Git 元数据、便携编译器或个人登录。更新依赖锁文件后，重新执行准备脚本。

## CLI 开发和验证

```powershell
$env:CODEXY_RUNTIME_ROOT = .\.venv\Scripts\python.exe scripts/dev_env.py --runtime
node npm-cli/bin/codexy.cjs --version
node --test npm-cli/tests/*.test.cjs
node npm-cli/bin/codexy.cjs
```

真实模型需要在当前机器独立登录或配置渠道。CLI 默认读取当前用户的 `CODEX_HOME`；账号、令牌和聊天数据库不随 Git 同步。单元测试使用合成凭据和本地模拟服务。

原生终端回归：

```powershell
$runtime = .\.venv\Scripts\python.exe scripts/dev_env.py --runtime
.\.venv\Scripts\python.exe npm-cli/tests/validate_controls.py --runtime $runtime --hot
.\.venv\Scripts\python.exe npm-cli/tests/validate_vscode_paste.py --fixed-only
```

JavaScript 修改后生成 npm 归档：

```powershell
New-Item -ItemType Directory -Force npm-cli/dist
npm pack ./npm-cli --ignore-scripts --pack-destination ./npm-cli/dist
```

## VS Code 插件开发

```powershell
.\.venv\Scripts\python.exe vscode-official/scripts/build.py --dev
.\.venv\Scripts\python.exe vscode-official/scripts/audit.py --skip-installed-baseline
code --extensionDevelopmentPath "$PWD\vscode-official\stage-0.4\extension" --enable-proposed-api codexy-local.codexy .
```

`--skip-installed-baseline` 仍逐项核对官方资源和适配结果，仅跳过新机器不存在的“原安装副本”基线。Python 和后端位置由本机准备结果生成。

完整 VSIX 和隔离 GUI 回归：

```powershell
.\.venv\Scripts\python.exe vscode-official/scripts/build.py
.\.venv\Scripts\python.exe vscode-official/scripts/test_host.py --controls --hot
```

测试自动寻找本机 VS Code；可用 `CODEXY_VSCODE_TEST_EXE` 指定 `Code.exe`。测试使用独立配置和会话目录。安装试验包时，从 `vscode-official/dist/` 选择生成的 VSIX。

## 修改 Rust

仅修改 CLI JavaScript 或插件适配时，可复用准备好的运行时。修改 `codex-0.177.4/codex-rs/` 后，需要 Rust `1.99.1`、Visual Studio 2022 C++ Build Tools、Windows SDK、CMake 和 Ninja。在 x64 Developer PowerShell 中运行：

```powershell
rustup toolchain install 1.99.1
python scripts/build_native.py --check
python scripts/build_native.py --activate
```

原生构建可能需要较多时间和磁盘。成功后生成 `runtime-native/`；`--activate` 只更新本机被 Git 忽略的运行时选择文件。重建 npm 的压缩运行时：

```powershell
python npm-cli/scripts/build.py --runtime runtime-native --brotli-quality 9
```

历史便携工具链构建脚本继续保留，旧流程见 [docs/legacy-local-workflow.md](docs/legacy-local-workflow.md)。新的检出副本采用本文流程。

## 发布和凭据

- 仓库托管和推送使用 GitHub。
- npm 发布读取 `CODEXY_NPM_TOKEN` / `NPM_TOKEN`，Open VSX 读取 `OVSX_PAT`；开发准备和测试不需要这些凭据。
- 不提交 `auth.json`、`.env`、`key.txt`、令牌、个人路径清单或聊天数据。
- npm 和 Open VSX 版本不能覆盖；修改发行内容后递增版本、验证再发布。
- 用户会话保存在个人 `CODEX_HOME`；准备、构建和 Git 更新不迁移或删除会话。
