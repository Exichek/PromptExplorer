"""Проверки очереди расширения в текущем профиле и подтверждения редактора."""

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QDialog, QMessageBox
from test_browser_bridge import RECORD

from promptexplorer.browser_bridge import enqueue
from promptexplorer.ui.dialogs.prompt_dialog import PromptDialog
from promptexplorer.ui.main_window import MainWindow


@pytest.mark.parametrize("save", [True, False])
def test_browser_queue_requires_editor_confirmation(qapp, db, tmp_path, monkeypatch, save):
    profile = db.create_profile("Работа")
    window = MainWindow(
        db,
        QIcon(),
        None,
        None,
        profile,
        QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat),
        "dark",
    )
    window.watch_browser_imports(tmp_path)
    path = enqueue(RECORD, tmp_path)
    monkeypatch.setattr(
        PromptDialog, "exec", lambda self: QDialog.Accepted if save else QDialog.Rejected
    )
    window.poll_browser_imports()
    assert db.stats_total(profile) == int(save)
    assert not path.exists()
    if save:
        prompt = db.get_prompt(window.selected_prompt_id(), profile)
        assert prompt.positive == RECORD["meta"]["prompt"]
        assert prompt.metadata["seed"] == RECORD["meta"]["seed"]
    window.browser_import_timer.stop()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    window.close()
    window.deleteLater()
    qapp.processEvents()
