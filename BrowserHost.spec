# Компонент Chrome использует только стандартную библиотеку и не открывает окна.
from pathlib import Path

root = Path(SPECPATH)
a = Analysis([str(root / 'scripts/browser_host.py')], pathex=[str(root / 'src')],
             binaries=[], datas=[], hiddenimports=[], hookspath=[], hooksconfig={},
             runtime_hooks=[], excludes=['PySide6'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='PromptExplorerBrowserHost',
          debug=False, strip=False, upx=False, console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='PromptExplorerBrowserHost')
