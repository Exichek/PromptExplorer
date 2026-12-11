"""Упаковать папку приложения, сохранив права запуска Linux, и вычислить SHA-256."""

import hashlib
import platform
import shutil
from pathlib import Path

root = Path(__file__).resolve().parents[1]
system = platform.system()
application = root / "dist/PromptExplorer"
extension = application / "browser-extension"
shutil.copytree(root / "browser-extension/chrome", extension / "chrome", dirs_exist_ok=True)
shutil.copy2(
    root / "src/promptexplorer/resources/civitai_export.js", extension / "chrome/export-runtime.js"
)
shutil.copytree(
    root / "dist/PromptExplorerBrowserHost",
    extension / "PromptExplorerBrowserHost",
    dirs_exist_ok=True,
)
for name in (
    "Install-Chrome-Bridge.ps1",
    "Install-Chrome-Bridge.cmd",
    "Uninstall-Chrome-Bridge.ps1",
):
    shutil.copy2(root / "browser-extension" / name, extension / name)
shutil.copy2(root / "docs/chrome-extension.md", extension / "Установка.md")
extension_archive = shutil.make_archive(
    str(root / "dist/PromptExplorer-Chrome-Extension"),
    "zip",
    root_dir=application,
    base_dir="browser-extension",
)
print(extension_archive)
extension_archive = Path(extension_archive)
with extension_archive.open("rb") as stream:
    extension_checksum = hashlib.file_digest(stream, "sha256").hexdigest()
extension_archive.with_suffix(extension_archive.suffix + ".sha256").write_text(
    f"{extension_checksum}  {extension_archive.name}\n", encoding="utf-8"
)
archive = Path(
    shutil.make_archive(
        str(root / "dist" / f"PromptExplorer-{system}"),
        "zip" if system == "Windows" else "gztar",
        root_dir=root / "dist",
        base_dir="PromptExplorer",
    )
)
with archive.open("rb") as stream:
    checksum = hashlib.file_digest(stream, "sha256").hexdigest()
archive.with_suffix(archive.suffix + ".sha256").write_text(
    f"{checksum}  {archive.name}\n", encoding="utf-8"
)
print(archive)
