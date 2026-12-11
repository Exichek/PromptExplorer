"""Проверки кнопки исходного арта и её подсказки."""

from dataclasses import replace

from PySide6.QtGui import QDesktopServices

from promptexplorer.models import Prompt
from promptexplorer.ui.prompt_details import PromptDetails


def test_source_icon_opens_exact_url_and_has_tooltip(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    prompt = Prompt(
        1,
        "Тест",
        "Лес",
        "",
        "forest",
        "",
        "",
        "",
        "",
        "",
        metadata={"source_url": "https://civitai.red/images/123"},
    )
    details = PromptDetails()
    details.set_prompt(prompt)
    assert not details.source_button.isHidden()
    assert details.source_button.text() == ""
    assert details.source_button.toolTip() == "Открыть арт на Civitai"
    details.source_button.click()
    assert opened == ["https://civitai.red/images/123"]
    for metadata in ({}, {"source_url": "file:///C:/test"}):
        details.set_prompt(replace(prompt, metadata=metadata))
        assert details.source_button.isHidden()
        details.open_source()
    assert len(opened) == 1
