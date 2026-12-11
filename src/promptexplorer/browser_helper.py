"""Подготовить локальную инструкцию и закладку для экспорта доступных данных Civitai."""

from html import escape
from pathlib import Path
from urllib.parse import quote


def write_helper_page(directory: str | Path) -> Path:
    """Создать страницу установки без пользовательских промтов и внешних зависимостей."""
    resources = Path(__file__).parent / "resources"
    script = (resources / "civitai_export.js").read_text(encoding="utf-8")
    bookmarklet = "javascript:" + quote(script, safe="")
    template = (resources / "civitai_helper.html").read_text(encoding="utf-8")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / "civitai-helper.html"
    destination.write_text(
        template.replace("__BOOKMARKLET__", escape(bookmarklet, quote=True)), encoding="utf-8"
    )
    return destination
