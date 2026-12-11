"""Проверки установки компонента без изменения реального реестра пользователя."""

import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QDesktopServices

from promptexplorer.browser_bridge import (
    HOST_NAME,
    ORIGIN,
    bridge_data_directory,
    chrome_host_configuration,
    register_chrome_host,
)
from promptexplorer.ui.dialogs.chrome_setup import ChromeSetupDialog


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "App"
    extension = root / "browser-extension"
    (extension / "chrome").mkdir(parents=True)
    (extension / "PromptExplorerBrowserHost").mkdir()
    shutil.copyfile(
        Path(__file__).parents[1] / "browser-extension/chrome/manifest.json",
        extension / "chrome/manifest.json",
    )
    (extension / "PromptExplorerBrowserHost/PromptExplorerBrowserHost.exe").write_bytes(
        b"test placeholder"
    )
    return root


def test_host_configuration_restricts_extension(bundle):
    folder, config = chrome_host_configuration(bundle)
    assert folder.name == "chrome"
    assert config["name"] == HOST_NAME
    assert config["allowed_origins"] == [ORIGIN]
    assert Path(config["path"]).is_absolute()


def test_wrong_extension_key_is_rejected(bundle):
    manifest = bundle / "browser-extension/chrome/manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["key"] = "dGVzdA=="
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        chrome_host_configuration(bundle)


def test_registration_uses_only_mocked_current_user_key(bundle, tmp_path, monkeypatch):
    calls = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    owner = object()
    registry = SimpleNamespace(
        HKEY_CURRENT_USER=owner,
        REG_SZ=1,
        CreateKey=lambda hive, path: calls.append(("key", hive, path)) or Key(),
        SetValueEx=lambda key, name, reserved, kind, value: calls.append(("value", name, value)),
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(sys, "platform", "win32")
    directory = tmp_path / "Моя коллекция"
    folder = register_chrome_host(bundle, directory)
    assert folder.name == "chrome"
    assert calls[0] == ("key", owner, rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}")
    config = json.loads((directory / "chrome-native-host.json").read_text(encoding="utf-8"))
    assert config["allowed_origins"] == [ORIGIN]
    assert ("value", "DataDirectory", str(directory.resolve())) in calls


def test_host_uses_configured_collection_without_chrome_env(tmp_path, monkeypatch):
    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    registry = SimpleNamespace(
        HKEY_CURRENT_USER=1, OpenKey=lambda *a: Key(), QueryValueEx=lambda *a: (str(tmp_path), 1)
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("PROMPTEXPLORER_DATA_DIR", raising=False)
    assert bridge_data_directory() == str(tmp_path)


def test_setup_ui_never_registers_without_click(qapp, bundle, monkeypatch, tmp_path):
    from promptexplorer.ui.dialogs import chrome_setup

    calls = []
    monkeypatch.setenv("PROMPTEXPLORER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(chrome_setup, "register_chrome_host", lambda *a: calls.append(a))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    dialog = ChromeSetupDialog("dark")
    dialog.bundle = bundle
    assert not calls
    dialog.connect_button.click()
    assert calls == [(bundle, str(tmp_path / "data"))]
    assert "Связь настроена" in dialog.status.text()
    dialog.open_folder()
    assert [Path(path) for path in opened] == [(bundle / "browser-extension/chrome").resolve()]
    dialog.deleteLater()
