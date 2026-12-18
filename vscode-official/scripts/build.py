"""Build a private Codexy copy of the installed official Codex interface."""
from pathlib import Path
import hashlib
import inspect
import argparse
import json
import re
import shutil
import subprocess
import zipfile
import sys
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from dev_env import runtime_root
VERSION = "0.13.0"
STAGE = HERE / 'stage-0.4/extension'
SOURCE = ROOT / '.build/vscode-26.1209.41427/upstream/extension'

# The IDE has no desktop General settings page for opting into these efforts.
# Extend visibility only; the model catalog and provider still decide support.
FRONTEND_PATCHES = {
    'webview/assets/async/118527.83fb360261.js': {
        'function eA(e){': 'function __CodexyHistoryObserver(){return globalThis.__codexyObserveHistory({React:D,useThreads:m.H,mergeThreads:eg,useRunning:e=>(0,l._U)(L,e.flatMap(V)),useTitles:e=>(0,l._U)(Q,e.map(ef)),useCurrent:()=>(0,p.RQ)("/local/:conversationId")?.params?.conversationId??null})}function eA(e){',
        'I=(0,a.jsx)(a.Fragment,{children:A})': 'I=(0,a.jsxs)(a.Fragment,{children:[A,(0,a.jsx)(__CodexyHistoryObserver,{})]})',
        'children:[s,i,o]}),d[14]=s': 'children:[(0,a.jsx)("button",{type:"button",className:"no-drag rounded-md px-2 py-1 text-start text-sm hover:bg-secondary-ghost-hover",onClick:()=>{m();globalThis.__codexyControl?.openHistoryEditor()},children:"Open in editor ↗"}),(0,a.jsx)("button",{type:"button",className:"no-drag rounded-md px-2 py-1 text-start text-sm hover:bg-secondary-ghost-hover",onClick:()=>{m();globalThis.__codexyControl?.openHistoryPanel()},children:"Open in panel ↧"}),s,i,o]}),d[14]=s',
    },
    'webview/assets/async/52605.f7d12f4282.js': {
        'e_.view.dom.setAttribute("data-codex-composer","true")': '(e_.view.dom.setAttribute("data-codex-composer","true"),globalThis.__codexyControl?.bindEditor(e_))',
    },
    'webview/assets/async/405566.0c7afa2c71.js': {
        'function dT(e){': 'function dT(e){const __cyStatus=globalThis.__codexyControl.useStatus(p,e.codexyThreadId);e={...e,rateLimitRows:__cyStatus?.rateLimitRows??[],alertData:null};',
        'for(let{label:e,identifiers:t}of[{label:C,identifiers:': 'I("Provider:",__cyStatus?.provider??(__cyStatus?.error?"Unavailable":"Loading…"));I("Model:",__cyStatus?.model??"—");if(__cyStatus?.account)I("Account:",__cyStatus.account);if(__cyStatus?.workspace)I("Workspace:",__cyStatus.workspace);if(__cyStatus?.accountId)I("Account ID:",__cyStatus.accountId);if(__cyStatus?.error||__cyStatus?.usageMessage)I("Usage:",__cyStatus.error||__cyStatus.usageMessage);for(let{label:e,identifiers:t}of[{label:C,identifiers:',
        '(dT,{sessionId:w,threadIds:l,contextUsage:x,rateLimitRows:r,alertData:I,onClose:p})': '(dT,{codexyThreadId:u??m,sessionId:w,threadIds:l,contextUsage:x,rateLimitRows:r,alertData:I,onClose:p})',
        'function dD(e){let t,n,r,i,s,l,d,c=(0,a.c)(23)': 'function dD(e){let t,n,r,i,s,l,d,c=(0,a.c)(24)',
        'c[16]!==I||c[17]!==x||c[18]!==p||c[19]!==r||c[20]!==w||c[21]!==l?': 'c[23]!==u||c[16]!==I||c[17]!==x||c[18]!==p||c[19]!==r||c[20]!==w||c[21]!==l?',
        'c[20]=w,c[21]=l,c[22]=d):d=c[22],d}': 'c[20]=w,c[21]=l,c[22]=d,c[23]=u):d=c[22],d}',
        'function l0(e){': 'function l0(e){const __cyComposer=(0,n8.a$)();globalThis.__codexyControl?.bindComposer(__cyComposer,e.conversationId);(0,rA.r6)({id:"provider",title:"Provider",description:"切换当前会话渠道 /provider [名称]",searchAliases:["model_provider","渠道"],requiresEmptyComposer:!1,onSelect:()=>globalThis.__codexyControl?.("provider","",e.conversationId),dependencies:[e.conversationId]});(0,rA.r6)({id:"account",title:"Account",description:"选择官方账号，或 /account reload 应用当前凭证",searchAliases:["账号","凭证"],requiresEmptyComposer:!1,onSelect:()=>globalThis.__codexyControl?.("account","",e.conversationId),dependencies:[e.conversationId]});',
    },
    'webview/assets/async/545142.e04ae70455.js': {
        'new Set(null!=t(c.Sk)&&null!=t(d.chatGptAuthenticatedUserId$)?t(m)??g:[...(0,h.CN)(t,a.KYW.enabledReasoningEfforts),"persistent"])':
        'new Set([...(null!=t(c.Sk)&&null!=t(d.chatGptAuthenticatedUserId$)?t(m)??g:[...(0,h.CN)(t,a.KYW.enabledReasoningEfforts),"persistent"]),"max","ultra","persistent"])',
        'G=a&&g(x.JW,"1186680773")': 'G=a',
    },
}


def adapt_frontend(relative, text):
    for old, new in FRONTEND_PATCHES.get(relative, {}).items():
        if text.count(old) != 1:
            raise RuntimeError('Codexy frontend anchor changed: ' + relative)
        text = text.replace(old, new)
    return text


def rename_ids(text, frontend=False):
    text = text.replace("openai.chatgpt", "codexy-local.codexy")
    if not frontend:
        text = re.sub(r'''(["'])openai-codex\1''', r'\1codexy-chat\1', text)
        text = text.replace('openai-codex:', 'codexy-chat:')
    text = text.replace("codexSecondaryViewContainer", "codexySecondaryViewContainer")
    text = text.replace("codexViewContainer", "codexyViewContainer")
    text = text.replace("codex-rules", "codexy-rules")
    text = re.sub(r'''(["'])chatgpt\.(?!com\1)([A-Za-z0-9_.-]+)\1''', r'\1codexy.\2\1', text)
    for quote in ['"', "'"]:
        text = text.replace(f"getConfiguration({quote}chatgpt{quote})", f"getConfiguration({quote}codexy{quote})")
        text = text.replace(f"affectsConfiguration({quote}chatgpt{quote})", f"affectsConfiguration({quote}codexy{quote})")
        text = text.replace(f'{quote}chatgpt.{quote}', f'{quote}codexy.{quote}')
    text = text.replace('`chatgpt.${', '`codexy.${')
    return text


def transform_manifest(value, field=None):
    if isinstance(value, dict):
        return {rename_ids(k).replace('chatgpt.', 'codexy.'): transform_manifest(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [transform_manifest(v, field) for v in value]
    if isinstance(value, str):
        # Manifest strings are VS Code identifiers and display text, not API auth enums.
        result = rename_ids(value).replace('chatgpt.', 'codexy.').replace('openai-codex', 'codexy-chat')
        if field in {'name', 'title', 'category', 'displayName', 'description', 'markdownDescription', 'aliases'}:
            result = result.replace('Codex', 'Codexy')
        return result
    return value


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dev', action='store_true', help='Prepare the development stage without recompressing UI assets')
    parser.add_argument('--source', type=Path, default=SOURCE, help='Unmodified official extension snapshot')
    options = parser.parse_args()
    source = options.source.resolve(strict=True)
    upstream = json.loads((source / 'package.json').read_text(encoding='utf-8'))
    if (upstream['publisher'], upstream['name'], upstream['version']) != ('openai', 'chatgpt', '26.1209.41427'):
        raise ValueError('This adapter requires the official 26.1209.41427 snapshot')
    stage = STAGE
    stage.mkdir(parents=True, exist_ok=True)
    provenance_file = stage / 'codexy-provenance.json'
    cached = json.loads(provenance_file.read_text(encoding='utf-8')) if provenance_file.exists() else {}
    algorithm = hashlib.sha256(inspect.getsource(rename_ids).encode()).hexdigest()
    if cached.get('namespace_algorithm') != algorithm or cached.get('upstream_version') != upstream['version']:
        cached = {}
    source_hashes = {}
    source_stats = {}
    changed = []
    count = 0
    print('Copying official UI snapshot ' + upstream['version'], flush=True)
    for folder in ['out', 'resources', 'syntaxes', 'webview']:
        for file in (source / folder).rglob('*'):
            if not file.is_file():
                continue
            relative = file.relative_to(source)
            output = stage / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            key = relative.as_posix()
            source_stats[key] = [file.stat().st_size, file.stat().st_mtime_ns]
            if key != 'out/extension.js' and key not in FRONTEND_PATCHES and output.exists() and cached.get('source_stats', {}).get(key) == source_stats[key]:
                source_hashes[key] = cached['source_sha256'][key]
                if key in cached.get('namespaced_files', []):
                    changed.append(key)
                count += 1
                continue
            data = file.read_bytes()
            source_hashes[relative.as_posix()] = hashlib.sha256(data).hexdigest()
            if file.suffix in ['.js', '.json', '.html']:
                text = data.decode('utf-8')
                renamed = rename_ids(text, frontend=relative.parts[0] == 'webview')
                if renamed != text:
                    data = renamed.encode('utf-8')
                    changed.append(relative.as_posix())
                if key in FRONTEND_PATCHES:
                    data = adapt_frontend(key, renamed).encode('utf-8')
            output.write_bytes(data)
            count += 1
    shutil.copy2(source / 'LICENSE.md', stage / 'UPSTREAM-LICENSE.md')
    shutil.copy2(HERE / 'README.md', stage / 'README.md')
    shutil.copy2(ROOT / 'vscode-extension/media/codexy.svg', stage / 'resources/codexy.svg')
    for name in ['extension.cjs', 'runtime.cjs', 'accounts.cjs', 'status.cjs', 'handoff.cjs', 'projects.cjs', 'project-routing.cjs', 'history-editor.cjs', 'probe.js']:
        shutil.copy2(HERE / 'src' / name, stage / 'out' / ('codexy-' + name))
    shutil.copy2(ROOT / 'npm-cli/lib/vscode-handoff.cjs', stage / 'out/codexy-vscode-handoff.cjs')
    shutil.copy2(HERE / 'src/probe.js', stage / 'webview/codexy-probe.js')
    shutil.copy2(HERE / 'src/control.js', stage / 'webview/codexy-control.js')
    shutil.copy2(HERE / 'src/history.js', stage / 'webview/codexy-history.js')
    for name in ['history-editor.js', 'history-editor.css']:
        shutil.copy2(HERE / 'src' / name, stage / 'webview' / ('codexy-' + name))
    shutil.copy2(HERE / 'server.py', stage / 'out/codexy-server.py')
    shutil.copy2(ROOT / 'scripts/codexy_config.py', stage / 'out/codexy_config.py')
    main_file = stage / 'out/extension.js'
    s = main_file.read_text(encoding='utf-8')
    patches = {
        'subscribeAuthStatus(t){let r=!1;return this.listenForAuthEvents(n=>{n===':
            'subscribeAuthStatus(t){let r=!1;return this.listenForAuthEvents(n=>{if(n!=="login-required"&&require("./codexy-runtime.cjs").preserveAccountView())return;n===',
        'onNotification(t,r,n=null,o,i=Date.now()){if(this.assertActive()':
            'onNotification(t,r,n=null,o,i=Date.now()){if(t==="account/updated"&&require("./codexy-runtime.cjs").preserveAccountView())return;if(this.assertActive()',
        'this.manager.onNotification(x,M)}})}openAccount':
            '(x==="account/updated"&&require("./codexy-runtime.cjs").preserveAccountView()||this.manager.onNotification(x,M))}})}openAccount',
        'function Iir(e){': 'function Iir(e){return require("./codexy-runtime.cjs").cliPath();',
        'function xr({preferWsl:e=!1}={}){': 'function xr({preferWsl:e=!1}={}){return require("./codexy-runtime.cjs").home();',
        'c=(0,k1.spawn)(s,r,{stdio:["pipe","pipe","pipe"],env:u});':
            'c=require("./codexy-runtime.cjs").spawn(s,r,{stdio:["pipe","pipe","pipe"],env:u});',
        'startCodexProcess(){this.fatalError=null':
            'startCodexProcess(){require("./codexy-runtime.cjs").attachConnection(this);this.fatalError=null',
        'gr.window.registerWebviewViewProvider(av.viewType,j,{':
            'gr.window.registerWebviewViewProvider(av.viewType,require("./codexy-runtime.cjs").registerUi(j),{',
        'gr.window.registerUriHandler(G)':
            'gr.window.registerUriHandler(require("./codexy-runtime.cjs").uriHandler(G))',
        'this.registerClientCoordinationForWebview(t,s),this.workerBusMessageHandler.registerWebview(r);':
            'require("./codexy-runtime.cjs").attachWebview(this,r,o?"sidebar":"panel",n,t);this.registerClientCoordinationForWebview(t,s),this.workerBusMessageHandler.registerWebview(r);',
        'appServerManagers:this.hostedManager,worktreeSnapshots:i':
            'appServerManagers:require("./codexy-runtime.cjs").projectManagers(this.hostedManager,o,me,Je),worktreeSnapshots:i',
        'r.html=await B2(this.extensionUri,r,this.webviewMetaTags(r)),s.start()':
            'r.html=require("./codexy-runtime.cjs").html(await B2(this.extensionUri,r,this.webviewMetaTags(r))),s.start()',
        'let t=Date.now();this.timeout=setTimeout(()=>{this.timeout=void 0,this.onTimeout({elapsedMs:Date.now()-t,receivedWebviewMessage:this.receivedWebviewMessage,timeoutMs:3e4})},3e4)}markMessageReceived()':
            'let t=Date.now(),n=require("./codexy-runtime.cjs").rendererReadyTimeout;this.timeout=setTimeout(()=>{this.timeout=void 0,this.onTimeout({elapsedMs:Date.now()-t,receivedWebviewMessage:this.receivedWebviewMessage,timeoutMs:n})},n)}markMessageReceived()',
    }
    for old, new in patches.items():
        if s.count(old) != 1:
            raise RuntimeError('Official extension structure changed; anchor did not match: ' + old[:90])
        s = s.replace(old, new)
    main_file.write_text(s, encoding='utf-8', newline='\n')
    subprocess.run(['node', '--check', str(main_file)], check=True)
    package = transform_manifest(upstream)
    package.pop('__metadata', None)
    package.update(name='codexy', publisher='codexy-local', version=VERSION,
                   displayName='Codexy · 官方界面定制版', main='./out/codexy-extension.cjs',
                   description='保留官方 Codex 界面，使用本地定制后端；支持同一会话切换官方和中转。')
    package['extensionPack'] = []
    package['codexyHandoffProtocol'] = 1
    package['activationEvents'] = list(dict.fromkeys([*package.get('activationEvents', []), 'onWebviewPanel:codexy.chatHistory']))
    package['license'] = 'SEE LICENSE IN UPSTREAM-LICENSE.md'
    package['contributes']['languages'][0]['extensions'] = ['.codexy.rules']
    for entries in package['contributes']['viewsContainers'].values():
        for entry in entries:
            entry['icon'] = 'resources/codexy.svg'
    for command in package['contributes']['commands']:
        if command['command'] == 'codexy.openSidebar':
            command['icon'] = 'resources/codexy.svg'
    extra = [
        {'command': 'codexy.configureOpenAI', 'title': '配置 OpenAI 请求头', 'category': 'Codexy'},
        {'command': 'codexy.switchProvider', 'title': '切换当前会话渠道', 'category': 'Codexy'},
        {'command': 'codexy.switchAccount', 'title': '切换官方账号', 'category': 'Codexy'},
        {'command': 'codexy.open', 'title': '打开侧栏', 'category': 'Codexy'},
        {'command': 'codexy.openHistory', 'title': '在编辑区打开聊天记录', 'category': 'Codexy'},
        {'command': 'codexy.openHistoryPanel', 'title': '在底部面板打开聊天记录', 'category': 'Codexy'},
        {'command': 'codexy.resume', 'title': '按 ID 恢复会话', 'category': 'Codexy'},
        {'command': 'codexy.addProject', 'title': '添加项目目录', 'category': 'Codexy', 'icon': '$(new-folder)'},
        {'command': 'codexy.newProjectChat', 'title': '在项目中新建会话', 'category': 'Codexy', 'icon': '$(add)'},
        {'command': 'codexy.refreshProjects', 'title': '刷新项目会话', 'category': 'Codexy', 'icon': '$(refresh)'},
        {'command': 'codexy.openProjectThread', 'title': '打开项目会话', 'category': 'Codexy'},
        {'command': 'codexy.showProjects', 'title': '显示项目列表', 'category': 'Codexy'},
    ]
    package['contributes']['commands'].extend(extra)
    package['contributes']['views'].setdefault('explorer', []).append({'id': 'codexy.projects', 'name': 'Codexy 项目', 'when': 'codexy.projectsAvailable'})
    package['contributes']['viewsContainers'].setdefault('panel', []).append({'id': 'codexyHistoryPanel', 'title': 'Codexy Chats', 'icon': 'resources/codexy.svg'})
    package['contributes']['views']['codexyHistoryPanel'] = [{'id': 'codexy.historyPanel', 'name': 'Codexy Chats', 'type': 'webview'}]
    menus = package['contributes'].setdefault('menus', {})
    menus.setdefault('view/title', []).extend([
        {'command': 'codexy.addProject', 'when': 'view == codexy.projects', 'group': 'navigation@1'},
        {'command': 'codexy.newProjectChat', 'when': 'view == codexy.projects', 'group': 'navigation@2'},
        {'command': 'codexy.refreshProjects', 'when': 'view == codexy.projects', 'group': 'navigation@3'},
    ])
    menus.setdefault('view/item/context', []).append({'command': 'codexy.newProjectChat',
        'when': 'view == codexy.projects && viewItem == codexyProject', 'group': 'inline'})
    properties = package['contributes']['configuration']['properties']
    properties['codexy.backendPath'] = {'type': 'string', 'default': '', 'scope': 'machine', 'description': '定制 codex-app-server.exe 的绝对路径；留空使用安装清单。'}
    properties['codexy.pythonPath'] = {'type': 'string', 'default': '', 'scope': 'machine', 'description': 'Python 3.11+ 路径；留空使用安装清单。'}
    properties['codexy.codexHome'] = {'type': 'string', 'default': '', 'scope': 'machine', 'description': '留空复用当前 CODEX_HOME；设置后需要重新加载窗口。'}
    (stage / 'package.json').write_text(json.dumps(package, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    runtime = {'python': sys.executable}
    shortcut = ROOT / 'shortcut-install.json'
    if shortcut.exists():
        runtime.update(json.loads(shortcut.read_text(encoding='utf-8')))
    backend_runtime = runtime_root()
    (stage / 'out/codexy-runtime.json').write_text(json.dumps({
        'backend': str(backend_runtime / 'bin/codex-app-server.exe'),
        'cli': str(backend_runtime / 'bin/codex.exe'), 'python': runtime['python']}, indent=2) + '\n', encoding='utf-8')
    provenance = {'upstream_extension': upstream['publisher'] + '.' + upstream['name'],
        'upstream_version': upstream['version'], 'source': str(source), 'ui_files': count,
        'namespace_algorithm': algorithm, 'source_stats': source_stats,
        'source_sha256': source_hashes, 'namespaced_files': changed, 'main_adapter_anchors': list(patches),
        'frontend_adapters': {key: list(patches) for key, patches in FRONTEND_PATCHES.items()}}
    upstream_receipt = source.parents[1] / 'receipt.json'
    if upstream_receipt.is_file():
        provenance['upstream_vsix_sha256'] = json.loads(upstream_receipt.read_text(encoding='utf-8'))['sha256']
    (stage / 'codexy-provenance.json').write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')
    if options.dev:
        print('Development UI stage ready: ' + str(stage), flush=True)
        return
    out = HERE / 'dist'
    out.mkdir(exist_ok=True)
    vsix = out / f'codexy-{VERSION}.vsix'
    temporary_vsix = vsix.with_suffix('.vsix.tmp')
    manifest = f'''<?xml version="1.0" encoding="utf-8"?><PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011"><Metadata><Identity Language="en-US" Id="codexy" Version="{VERSION}" Publisher="codexy-local" TargetPlatform="win32-x64"/><DisplayName>Codexy</DisplayName><Description>{escape(package['description'])}</Description><Tags>codex,codexy</Tags><Categories>Other</Categories><Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="{package['engines']['vscode']}"/></Properties></Metadata><Installation><InstallationTarget Id="Microsoft.VisualStudio.Code" Version="[1.96.2,)"/></Installation><Dependencies/><Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/><Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/></Assets></PackageManifest>'''
    import mimetypes
    extensions = {p.suffix.lstrip('.') for p in stage.rglob('*') if p.is_file() and p.suffix}
    extensions.add('vsixmanifest')
    content_types = '<?xml version="1.0" encoding="utf-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' + ''.join(
        f'<Default Extension="{ext}" ContentType="{mimetypes.guess_type("file." + ext)[0] or "application/octet-stream"}"/>' for ext in sorted(extensions)) + '</Types>'
    print('Packaging full official UI', flush=True)
    with zipfile.ZipFile(temporary_vsix, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        archive.writestr('extension.vsixmanifest', manifest)
        archive.writestr('[Content_Types].xml', content_types)
        for file in stage.rglob('*'):
            if file.is_file() and '__pycache__' not in file.parts:
                archive.write(file, 'extension/' + file.relative_to(stage).as_posix())
    temporary_vsix.replace(vsix)
    with vsix.open('rb') as file:
        digest = hashlib.file_digest(file, 'sha256').hexdigest()
    (out / 'package-info.json').write_text(json.dumps({'version': VERSION, 'vsix': str(vsix),
        'sha256': digest, 'upstream_version': upstream['version'], 'ui_files': count}, indent=2) + '\n', encoding='utf-8')
    print(vsix, flush=True)


if __name__ == '__main__':
    main()
