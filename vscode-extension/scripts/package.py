"""Package the independent Codexy extension without bundling credentials or a second runtime."""

from pathlib import Path
import hashlib
import json
import sys
import zipfile
from xml.sax.saxutils import escape

EXT = Path(__file__).resolve().parents[1]
ROOT = EXT.parent


def main():
    package = json.loads((EXT / "package.json").read_text(encoding="utf-8"))
    shortcut = json.loads((ROOT / "shortcut-install.json").read_text(encoding="utf-8"))
    backend = ROOT / "runtime/bin/codex-app-server.exe"
    if not backend.is_file():
        raise RuntimeError("Build the patched app-server first")
    link = {"backend": str(backend), "python": shortcut["python"], "version": "0.174.0"}
    (EXT / "runtime-link.json").write_text(json.dumps(link, indent=2) + "\n", encoding="utf-8")
    output = EXT / "dist"
    output.mkdir(exist_ok=True)
    vsix = output / f"codexy-{package['version']}.vsix"
    manifest = f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
<Metadata><Identity Language="en-US" Id="codexy" Version="{package['version']}" Publisher="codexy-local" TargetPlatform="win32-x64"/>
<DisplayName>Codexy</DisplayName><Description xml:space="preserve">{escape(package['description'])}</Description>
<Tags>codex,codexy</Tags><Categories>Other</Categories><GalleryFlags>Private</GalleryFlags>
<Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.96.0"/><Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="workspace"/></Properties></Metadata>
<Installation><InstallationTarget Id="Microsoft.VisualStudio.Code" Version="[1.96.0,)"/></Installation>
<Dependencies/><Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
<Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/></Assets></PackageManifest>'''
    content_types = '''<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="json" ContentType="application/json"/><Default Extension="js" ContentType="application/javascript"/>
<Default Extension="py" ContentType="text/plain"/><Default Extension="md" ContentType="text/markdown"/>
<Default Extension="svg" ContentType="image/svg+xml"/><Default Extension="html" ContentType="text/html"/>
<Default Extension="css" ContentType="text/css"/><Default Extension="vsixmanifest" ContentType="text/xml"/></Types>'''
    files = [EXT / "package.json", EXT / "runtime-link.json", EXT / "README.md"]
    if (EXT / "VALIDATION.md").is_file():
        files.append(EXT / "VALIDATION.md")
    for folder in ["src", "media", "server"]:
        files.extend(p for p in (EXT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    with zipfile.ZipFile(vsix, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("extension.vsixmanifest", manifest)
        archive.writestr("[Content_Types].xml", content_types)
        for file in files:
            archive.write(file, "extension/" + file.relative_to(EXT).as_posix())
    digest = hashlib.sha256(vsix.read_bytes()).hexdigest()
    (output / "package-info.json").write_text(json.dumps({"extension_id": "codexy-local.codexy",
        "version": package["version"], "path": str(vsix), "sha256": digest,
        "backend": link, "files": [p.relative_to(EXT).as_posix() for p in files]}, indent=2) + "\n", encoding="utf-8")
    print(vsix)
    print("SHA256 " + digest)


if __name__ == "__main__":
    main()
