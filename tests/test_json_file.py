"""Проверки импорта файла: все поля, превью и сохранение ввода при ошибке."""

import json

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QFileDialog
from test_civitai import Reply, events, image_bytes, mock_network

from promptexplorer.civitai import MAX_IMPORT_BYTES, read_import_file
from promptexplorer.ui.dialogs.civitai_dialog import CivitaiImportDialog
from promptexplorer.ui.dialogs.prompt_dialog import PromptDialog
from promptexplorer.ui.prompt_details import PromptDetails, lora_resources


def test_json_file_fills_resources_preview_and_source(qapp, db, tmp_path, monkeypatch):
    record = {
        "id": 123,
        "source_url": "https://civitai.red/images/123",
        "url": "https://image.civitai.com/example.png",
        "meta": {
            "prompt": "forest",
            "negativePrompt": "blur",
            "steps": 30,
            "cfgScale": 4,
            "seed": "9223372036854775807",
            "civitaiResources": [
                {"type": "checkpoint", "name": "Forest", "versionName": "v1"},
                {"type": "lora", "name": "Light", "weight": 0.35},
                {"type": "lora", "name": "Detail", "weight": 0.4},
                {"type": "lora", "name": "Hidden", "weight": 0},
            ],
        },
    }
    path = tmp_path / "Арт.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8-sig")
    dialog = CivitaiImportDialog(QIcon(), "dark")
    assert dialog.tabs.currentIndex() == 1
    assert not dialog.use_session.isChecked()
    dialog.text.metadata_html = '<div data-civitai-metadata="stale"></div>'
    dialog.copy_url.setText("https://civitai.com/images/999")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    dialog.open_file.click()
    assert not dialog.text.metadata_html and not dialog.copy_url.text()
    assert "Арт.json" in dialog.status.text()
    data = image_bytes(800, 400)
    requests = mock_network(dialog.loader, [Reply(data)])
    dialog.resolve_names.setChecked(False)
    dialog.prepare()
    events(qapp)
    assert dialog.result() == QDialog.Accepted
    assert len(requests) == 1
    draft = dialog.draft
    assert draft.model == "Forest · v1"
    assert lora_resources(draft.lora) == [("Light", "0.35"), ("Detail", "0.4"), ("Hidden", "0")]
    assert draft.preview
    assert draft.metadata["seed"] == "9223372036854775807"
    editor = PromptDialog([], QIcon(), "dark", imported=draft)
    profile = db.create_profile("Тест")
    pid = db.create_imported_prompt(profile, editor.data(), editor.preview_data)
    saved = db.get_prompt(pid, profile)
    assert saved.preview and saved.negative == "blur"
    assert saved.metadata["source_url"] == record["source_url"]
    details = PromptDetails()
    details.set_prompt(saved)
    assert not details.source_button.isHidden()
    assert details.source_button.toolTip() == "Открыть арт на Civitai"
    for widget in (dialog, editor, details):
        widget.deleteLater()
    events(qapp)


@pytest.mark.parametrize("data", [b"{broken", b"[]", b"{}", b"\xff", b"x" * (MAX_IMPORT_BYTES + 1)])
def test_invalid_file_does_not_replace_current_input(qapp, tmp_path, monkeypatch, data):
    path = tmp_path / "bad.json"
    path.write_bytes(data)
    dialog = CivitaiImportDialog(QIcon(), "light")
    dialog.text.setPlainText("forest")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    dialog.choose_json_file()
    assert dialog.text.toPlainText() == "forest"
    assert "Не удалось" in dialog.status.text()
    assert dialog.draft is None
    dialog.deleteLater()


def test_cancel_file_selection_keeps_input(qapp, monkeypatch):
    dialog = CivitaiImportDialog(QIcon(), "light")
    dialog.text.setPlainText("forest")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("", ""))
    dialog.choose_json_file()
    assert dialog.text.toPlainText() == "forest"
    dialog.deleteLater()


def test_empty_or_nonexistent_file_rejected(tmp_path):
    with pytest.raises(OSError):
        read_import_file(tmp_path / "missing.json")
