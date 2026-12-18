# Codexy

Windows x64 的独立 Codex 定制发行。当前 CLI 为 `0.177.4-codexy.10`，VS Code 插件为 `0.13.1`；原生程序基于上游 `rust-v0.177.4`。

GitHub 公开仓库：[watchmovie1966-cpu/codexy](https://github.com/watchmovie1966-cpu/codexy)。

仓库包含 `npm-cli/`、`vscode-official/` 和 `codex-0.177.4/` 的源码，支持同一会话 ID 的渠道和账号切换、CLI 与插件之间的历史接续，以及终端粘贴修复。

## 在新机器继续开发

需要 Windows x64、Git、Node.js 22+、Python 3.11+；插件调试还需 VS Code。任何人都可直接克隆公开仓库，无需 GitHub 登录；运行真实模型时需自行登录或配置渠道。

```powershell
git -c core.longpaths=true clone https://github.com/watchmovie1966-cpu/codexy.git
cd codexy
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe scripts/bootstrap_dev.py
node --test npm-cli/tests/*.test.cjs
.\.venv\Scripts\python.exe vscode-official/scripts/build.py --dev
```

首次使用 `git clone`，以后在同一副本中执行 `git pull --ff-only`。准备脚本按 `dev-lock.json` 中的固定版本和 SHA256 获取运行时及官方界面快照。构建缓存和个人账号配置由本机生成；账号令牌和聊天记录不进入 Git。

完整步骤见 [DEVELOPMENT.md](DEVELOPMENT.md)，包括账号与渠道配置、CLI 和插件测试、Rust 修改与重建；本次新检出验证见 [docs/checkout-validation.md](docs/checkout-validation.md)。

VS Code 插件由自研适配源码和官方已编译界面快照组成，不包含完整的上游原始 TypeScript 工程。各组件许可见对应的 LICENSE / NOTICE。
