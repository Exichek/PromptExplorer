"""Проверки импорта на нейтральных данных без обращения к сети и личной библиотеке."""

import gc
import json
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QIODevice,
    QMimeData,
    QObject,
    QSettings,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QIcon, QImage
from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QDialog, QLabel, QMessageBox

from promptexplorer.browser_helper import write_helper_page
from promptexplorer.civitai import api_image, image_link, parse_import
from promptexplorer.ui.civitai_loader import CivitaiLoader
from promptexplorer.ui.dialogs.civitai_dialog import CivitaiImportDialog, MetadataPasteEdit
from promptexplorer.ui.dialogs.prompt_dialog import PromptDialog
from promptexplorer.ui.image_preview import thumbnail_from_bytes
from promptexplorer.ui.main_window import MainWindow
from promptexplorer.ui.prompt_details import PromptDetails, lora_resources

SOURCE = "https://civitai.red/images/123"
META = {
    "prompt": "quiet forest, soft light",
    "negativePrompt": "blur, noise",
    "cfgScale": 0,
    "steps": 30,
    "clipSkip": 2,
    "seed": 9223372036854775807,
    "workflow": "txt2img-hires",
    "aspectRatio": "19:13",
    "denoise": 0,
    "civitaiResources": [
        {"type": "checkpoint", "modelVersionId": 10},
        {"type": "lora", "modelVersionId": 20, "weight": 0.35},
        {"type": "lora", "modelVersionId": 21, "weight": 0},
        {"type": "upscaler", "modelVersionId": 30},
    ],
}
VERSIONS = {
    10: {"id": 10, "name": "v1", "model": {"name": "Forest", "type": "Checkpoint"}},
    20: {"id": 20, "name": "v2", "model": {"name": "Light, soft", "type": "LORA"}},
    21: {"id": 21, "name": "v1", "model": {"name": "Detail", "type": "LORA"}},
    30: {"id": 30, "name": "Original", "model": {"name": "Upscale", "type": "Upscaler"}},
}


@pytest.fixture(autouse=True)
def dispose_deferred_objects(qapp):
    """Завершить отложенное удаление ответов Qt до окончания тестового event loop."""
    from PySide6.QtCore import QCoreApplication, QEvent

    yield
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def image_bytes(width=160, height=160):
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(0x57895A)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(data)


def test_json_maps_resources_weights_zero_seed_and_provenance():
    result = parse_import(json.dumps(META), source_url=SOURCE, versions=VERSIONS)
    assert result.name == "Civitai · 123"
    assert result.model == "Forest · v1"
    assert lora_resources(result.lora) == [("Light, soft · v2", "0.35"), ("Detail · v1", "0")]
    assert result.positive == META["prompt"]
    assert result.negative == META["negativePrompt"]
    assert result.metadata["seed"] == "9223372036854775807"
    assert result.metadata["cfg_scale"] == result.metadata["denoise"] == "0"
    assert result.metadata["aspect_ratio"] == "19:13"
    assert result.metadata["source_url"] == SOURCE
    assert result.metadata["upscaler"] == "Upscale · Original"
    assert not result.warnings


def test_html_copy_all_has_priority_over_lossy_plain_text():
    html = f'<div data-civitai-metadata="{quote(json.dumps(META))}">fallback</div>'
    result = parse_import("неполный текст", html=html, versions=VERSIONS)
    assert result.positive == META["prompt"]
    assert "0.35" in result.lora


def test_text_copy_all_keeps_multiline_prompts_and_quoted_commas():
    text = (
        "forest, river\nsoft light <lora:detail:0.4>\nNegative prompt: blur, noise\n"
        'extra fingers\nSteps: 30, Sampler: "Euler, A", CFG scale: 4, Seed: 9223372036854775807, '
        "Size: 1024x1024, Model: Forest, Clip skip: 2, Denoising strength: 0.5, "
        'Civitai resources: [{"type":"lora","name":"Detail","weight":0.4}]'
    )
    result = parse_import(text)
    assert result.positive.startswith("forest, river\nsoft light")
    assert result.negative == "blur, noise\nextra fingers"
    assert result.model == "Forest"
    assert result.metadata["sampler"] == "Euler, A"
    assert result.metadata["steps"] == "30"
    assert result.metadata["clip_skip"] == "2"
    assert result.metadata["size"] == "1024x1024"
    assert result.metadata["denoise"] == "0.5"
    assert result.lora == "<lora:Detail:0.4>"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "{}",
        '{"meta":null}',
        '{"steps":NaN}',
        '{"items":[]}',
        '{"items":[{},{}]}',
        '{"meta":{"prompt":"x"},"type":"video"}',
    ],
)
def test_invalid_or_ambiguous_data_rejected(text):
    with pytest.raises(ValueError):
        parse_import(text)


@pytest.mark.parametrize(
    "text",
    [
        "forest, river, soft light",
        "{forest}, [river], (light:1.2)",
        "[forest], river",
        "night city\nwarm light",
    ],
)
def test_plain_prompt_is_imported_without_invented_metadata(text):
    result = parse_import(text)
    assert result.positive == text
    assert result.negative == result.model == result.lora == ""
    assert result.metadata == {}
    assert any("Resources used" in note for note in result.warnings)
    assert any("Параметры генерации отсутствуют" in note for note in result.warnings)


@pytest.mark.parametrize(
    "parameters",
    [
        "  Steps: 30, Sampler: Euler A, CFG scale: 4",
        "Sampler: Euler A, Steps: 30, CFG scale: 4",
        "steps: 30, sampler: Euler A, CFG scale: 4",
        "Sampler: Euler A, CFG scale: 4",
        "Sampler: Euler A\nCFG scale: 4\nSeed: 42",
    ],
)
def test_parameter_order_and_missing_steps_do_not_break_copy_all(parameters):
    result = parse_import("forest\nNegative prompt: blur\n" + parameters)
    assert result.positive == "forest"
    assert result.negative == "blur"
    assert result.metadata["sampler"] == "Euler A"
    assert result.metadata["cfg_scale"] == "4"


def test_copy_all_base_model_does_not_invent_checkpoint_or_loras():
    text = (
        "forest, river\nNegative prompt: blur\nSteps: 30, baseModel: Illustrious, "
        "CFG scale: 4, Sampler: Euler a, Seed: 37852336, process: txt2img, workflow: txt2img, "
        "Size: 832x1216, draft: false, width: 832, height: 1216, quantity: 4, "
        'aspectRatio: "13:19", outputFormat: jpeg, Clip skip: 2'
    )
    result = parse_import(text)
    assert result.model == result.lora == ""
    assert result.metadata["baseModel"] == "Illustrious"
    assert result.metadata["aspect_ratio"] == "13:19"
    assert result.metadata["draft"] == "false"
    assert any("Resources used" in note for note in result.warnings)


def test_helper_json_contains_exact_checkpoint_loras_weights_and_source(qapp):
    item = {
        "id": 123,
        "type": "image",
        "source_url": SOURCE,
        "meta": {
            "prompt": "forest",
            "steps": 30,
            "civitaiResources": [
                {"type": "checkpoint", "name": "Forest", "versionName": "v1", "modelVersionId": 10},
                {
                    "type": "lora",
                    "name": "Light",
                    "versionName": "v2",
                    "modelVersionId": 20,
                    "weight": 0.35,
                },
                {"type": "lora", "name": "Detail", "modelVersionId": 21, "weight": 0},
            ],
        },
    }
    result = parse_import(json.dumps(item))
    assert result.model == "Forest · v1"
    assert lora_resources(result.lora) == [("Light · v2", "0.35"), ("Detail", "0")]
    assert result.metadata["source_url"] == SOURCE
    assert not result.warnings
    loader = CivitaiLoader()
    requests = mock_network(loader, [])
    loaded = []
    loader.loaded.connect(loaded.append)
    loader.start_paste(result)
    assert not requests
    assert loaded[0].model == result.model


def test_local_helper_page_embeds_exact_script_without_user_data(tmp_path):
    class LinkParser(HTMLParser):
        link = ""

        def handle_starttag(self, tag, attrs):
            if tag == "a":
                self.link = dict(attrs).get("href", "")

    path = write_helper_page(tmp_path)
    parser = LinkParser()
    parser.feed(path.read_text(encoding="utf-8"))
    assert parser.link.startswith("javascript:")
    script = unquote(parser.link[len("javascript:") :])
    assert script == (
        Path(__file__).parents[1] / "src/promptexplorer/resources/civitai_export.js"
    ).read_text(encoding="utf-8")
    assert "__BOOKMARKLET__" not in path.read_text(encoding="utf-8")


def test_helper_button_opens_only_local_guide(qapp, tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices

    monkeypatch.setenv("PROMPTEXPLORER_DATA_DIR", str(tmp_path))
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    dialog = CivitaiImportDialog(QIcon(), "dark")
    dialog.helper_button.click()
    assert len(opened) == 1
    assert Path(opened[0].toLocalFile()) == tmp_path / "civitai-helper.html"
    dialog.deleteLater()


def test_browser_export_request_and_resource_mapping():
    node = shutil.which("node")
    if not node:
        pytest.skip("Для проверки JavaScript нужен Node.js; приложение от него не зависит.")
    result = subprocess.run(
        [node, "--test", str(Path(__file__).with_name("civitai_export.test.cjs"))],
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout.decode(errors="replace") + result.stderr.decode(
        errors="replace"
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://civitai.com/images/1",
        "https://civitai.com.evil.test/images/1",
        "https://user@civitai.com/images/1",
        "https://civitai.com:8080/images/1",
        "https://civitai.com/models/1",
        "https://civitai.com/images/0",
        "file:///images/1",
    ],
)
def test_only_concrete_https_image_links_allowed(url):
    with pytest.raises(ValueError):
        image_link(url)


def test_url_normalized_and_api_never_uses_wrong_image():
    assert image_link(SOURCE + "/?foo=bar#test") == (SOURCE, 123)
    with pytest.raises(ValueError, match="Copy All"):
        api_image({"items": [{"id": 124, "meta": META}]}, 123)


def test_missing_names_and_complex_workflow_reported():
    result = parse_import(json.dumps({**META, "comfy": {"workflow": {"nodes": []}}}))
    assert "#20" in result.lora
    assert "0.35" in result.lora
    assert any("comfy" in note for note in result.warnings)
    assert json.loads(result.metadata["_civitai_resources"]) == META["civitaiResources"]


def test_legacy_and_modern_resource_lists_merge_by_hash():
    versions = {20: {**VERSIONS[20], "files": [{"hashes": {"AutoV2": "abc123"}}]}}
    meta = {
        "prompt": "forest",
        "resources": [{"type": "lora", "name": "light-file", "hash": "ABC123", "weight": 0.6}],
        "civitaiResources": [{"type": "lora", "modelVersionId": 20, "weight": 0}],
    }
    result = parse_import(json.dumps(meta), versions=versions)
    assert lora_resources(result.lora) == [("light-file · v2", "0")]


def test_invalid_resource_shape_does_not_crash():
    result = parse_import(json.dumps({"prompt": "forest", "civitaiResources": 42}))
    assert result.positive == "forest"
    result = parse_import(
        json.dumps(
            {
                "prompt": "forest",
                "resources": [{"type": "lora", "modelVersionId": [], "name": "Detail"}],
            }
        )
    )
    assert result.lora == "Detail"


def test_size_limits_and_invalid_image_rejected(qapp):
    with pytest.raises(ValueError, match="2 МБ"):
        parse_import("x" * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError):
        thumbnail_from_bytes(b"not an image")
    result = thumbnail_from_bytes(image_bytes(800, 400))
    assert QImage.fromData(result).size().width() == 512
    assert QImage.fromData(result).size().height() == 256


def test_resource_limit_rejects_excessive_work_before_enrichment():
    with pytest.raises(ValueError, match="256"):
        parse_import(json.dumps({"prompt": "forest", "resources": [{"name": "x"}] * 257}))


def test_paste_keeps_html_until_user_edits(qapp):
    editor = MetadataPasteEdit()
    mime = QMimeData()
    mime.setText("fallback")
    mime.setHtml(f'<div data-civitai-metadata="{quote(json.dumps(META))}">fallback</div>')
    editor.insertFromMimeData(mime)
    assert parse_import(editor.toPlainText(), html=editor.metadata_html).positive == META["prompt"]
    editor.insertPlainText(" edited")
    assert not editor.metadata_html


def test_editor_allows_review_and_preview_before_save(qapp):
    imported = parse_import(json.dumps(META), versions=VERSIONS, source_url=SOURCE)
    imported.preview = image_bytes()
    editor = PromptDialog(["Пейзажи"], QIcon(), "dark", imported=imported)
    assert editor.data() == imported.data()
    assert editor.import_preview.image.width() == editor.import_preview.image.height()
    editor.name.setText("Мой лес")
    editor.type.setCurrentText("Пейзажи")
    assert editor.data()["name"] == "Мой лес"
    assert editor.data()["metadata"]["source_url"] == SOURCE
    editor._set_preview(None)
    assert editor.preview_data is None
    editor.deleteLater()


def test_import_storage_atomicity(db, qapp, monkeypatch):
    profile = db.create_profile("Тест")
    imported = parse_import(json.dumps(META), versions=VERSIONS)
    with pytest.raises(ValueError):
        db.create_imported_prompt(profile, imported.data(), "invalid bytes")
    assert db.stats_total(profile) == 0
    assert db.list_types(profile) == []
    data = image_bytes()
    pid = db.create_imported_prompt(profile, imported.data(), data)
    prompt = db.get_prompt(pid, profile)
    assert prompt.preview == data
    assert prompt.metadata == imported.metadata
    details = PromptDetails()
    details.set_prompt(prompt)
    assert not any("_CIVITAI_RESOURCES" in chip.text() for chip in details.findChildren(QLabel))


class Reply(QObject):
    """Управляемый ответ Qt, проверяющий поток загрузки без настоящего сервера."""

    readyRead = Signal()
    finished = Signal()

    def __init__(self, data=b"", status=200, redirect=None):
        super().__init__()
        self.data, self.status, self.redirect = data, status, redirect
        self.aborted = False

    def bytesAvailable(self):
        return len(self.data)

    def readAll(self):
        data, self.data = self.data, b""
        return QByteArray(data)

    def abort(self):
        self.aborted = True
        self.finished.emit()

    def error(self):
        return QNetworkReply.ContentAccessDenied if self.status >= 400 else QNetworkReply.NoError

    def attribute(self, key):
        if key == QNetworkRequest.RedirectionTargetAttribute:
            return QUrl(self.redirect) if self.redirect else None
        return self.status


def mock_network(loader, replies):
    requests = []

    class Manager:
        def get(self, request):
            requests.append(request.url().toString())
            reply = replies.pop(0)
            QTimer.singleShot(0, reply.finished.emit)
            return reply

    loader.manager = Manager()
    return requests


def events(qapp):
    for _ in range(15):
        qapp.processEvents()


def test_async_link_download_enriches_and_preserves_aspect(qapp):
    loader = CivitaiLoader()
    item = {"id": 123, "type": "image", "meta": META, "url": "https://image.civitai.com/forest.png"}
    replies = [Reply(json.dumps({"items": [item]}).encode())]
    replies.extend(Reply(json.dumps(version).encode()) for version in VERSIONS.values())
    replies.append(Reply(image_bytes(800, 400)))
    requests = mock_network(loader, replies)
    loaded, failed = [], []
    loader.loaded.connect(loaded.append)
    loader.failed.connect(failed.append)
    loader.start(SOURCE, True)
    assert not loaded
    events(qapp)
    assert not failed
    assert len(loaded) == 1
    assert loaded[0].model == "Forest · v1"
    assert "0.35" in loaded[0].lora
    assert QImage.fromData(loaded[0].preview).size().height() == 256
    assert "withMeta=true" in requests[0]
    assert len(requests) == 6


@pytest.mark.parametrize(
    "reply",
    [
        lambda: Reply(b"{}", status=403),
        lambda: Reply(b"<html>Sign in</html>"),
        lambda: Reply(b'{"items":[]}'),
        lambda: Reply(b"x" * (2 * 1024 * 1024 + 1)),
    ],
)
def test_async_failure_explains_fallback(qapp, reply):
    loader = CivitaiLoader()
    mock_network(loader, [reply()])
    loaded, failed = [], []
    loader.loaded.connect(loaded.append)
    loader.failed.connect(failed.append)
    loader.start(SOURCE, False)
    events(qapp)
    assert not loaded
    assert len(failed) == 1
    assert not loader.deadline.isActive()


def test_external_redirect_not_followed_and_cancel_ignores_late_result(qapp):
    loader = CivitaiLoader()
    reply = Reply(redirect="https://example.com/api/v1/images")
    requests = mock_network(loader, [reply])
    failed = []
    loader.failed.connect(failed.append)
    loader.start(SOURCE, False)
    events(qapp)
    assert len(requests) == 1
    assert failed
    reply = Reply(b'{"items":[]}')
    mock_network(loader, [reply])
    loader.start(SOURCE, False)
    loader.cancel()
    events(qapp)
    assert reply.aborted
    assert len(failed) == 1


def test_paste_enrichment_failure_and_timeout_keep_local_data(qapp):
    loader = CivitaiLoader()
    imported = parse_import(json.dumps(META))
    mock_network(loader, [Reply(status=403) for _ in range(4)])
    loaded = []
    loader.loaded.connect(loaded.append)
    loader.start_paste(imported)
    events(qapp)
    assert loaded[0].positive == META["prompt"]
    assert "0.35" in loaded[0].lora
    assert loaded[0].warnings
    mock_network(loader, [Reply(status=403)])
    loader.start_paste(imported)
    loader._timeout()
    events(qapp)
    assert len(loaded) == 2
    assert loaded[1].positive == META["prompt"]


def test_preview_failure_does_not_discard_available_metadata(qapp):
    loader = CivitaiLoader()
    item = {
        "id": 123,
        "meta": {"prompt": "forest", "steps": 30},
        "url": "https://image.civitai.com/forest.png",
    }
    mock_network(loader, [Reply(json.dumps({"items": [item]}).encode()), Reply(b"not an image")])
    loaded = []
    loader.loaded.connect(loaded.append)
    loader.start(SOURCE, True)
    events(qapp)
    assert loaded[0].positive == "forest"
    assert loaded[0].preview is None
    assert any("Превью" in note for note in loaded[0].warnings)


def test_timeout_without_metadata_reports_failure(qapp):
    loader = CivitaiLoader()
    reply = Reply()
    mock_network(loader, [reply])
    failed, loaded = [], []
    loader.failed.connect(failed.append)
    loader.loaded.connect(loaded.append)
    loader.start(SOURCE, False)
    loader._timeout()
    events(qapp)
    assert reply.aborted and failed and not loaded


def test_copy_all_dialog_prepares_draft_without_network(qapp):
    dialog = CivitaiImportDialog(QIcon(), "light")
    dialog.tabs.setCurrentIndex(1)
    dialog.resolve_names.setChecked(False)
    dialog.text.setPlainText(json.dumps(META))
    dialog.prepare()
    assert dialog.draft.positive == META["prompt"]
    assert not dialog.loader._active
    dialog.deleteLater()


def test_pasted_record_downloads_preview_without_resolving_names(qapp):
    loader = CivitaiLoader()
    draft = parse_import(
        json.dumps(
            {
                "id": 123,
                "meta": {"prompt": "forest"},
                "url": "https://image.civitai.com/example.png",
            }
        )
    )
    requests = mock_network(loader, [Reply(image_bytes(800, 400))])
    loaded = []
    loader.loaded.connect(loaded.append)
    loader.start_paste(draft, include_preview=True, resolve_names=False)
    events(qapp)
    assert len(requests) == 1
    assert QImage.fromData(loaded[0].preview).size().height() == 256


def test_plain_paste_opens_review_with_explicit_missing_data_warning(qapp):
    dialog = CivitaiImportDialog(QIcon(), "dark")
    dialog.tabs.setCurrentIndex(1)
    dialog.text.setPlainText("forest, soft light")
    dialog.prepare()
    assert dialog.result() == QDialog.Accepted
    assert dialog.draft.positive == "forest, soft light"
    assert dialog.draft.model == dialog.draft.lora == ""
    editor = PromptDialog([], QIcon(), "dark", imported=dialog.draft)
    assert any("Resources used" in label.text() for label in editor.findChildren(QLabel))
    editor.deleteLater()
    dialog.deleteLater()


@pytest.mark.parametrize("save", [True, False])
def test_main_import_saves_only_reviewed_data(qapp, db, tmp_path, monkeypatch, save):
    imported = parse_import(json.dumps(META), versions=VERSIONS)
    imported.preview = image_bytes()

    def source_exec(self):
        self.draft = imported
        return QDialog.Accepted

    def editor_exec(self):
        self.name.setText("Проверенный лес")
        return QDialog.Accepted if save else QDialog.Rejected

    monkeypatch.setattr(CivitaiImportDialog, "exec", source_exec)
    monkeypatch.setattr(PromptDialog, "exec", editor_exec)
    profile = db.create_profile("Тест")
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    window = MainWindow(db, QIcon(), None, None, profile, settings, "dark")
    window.import_civitai()
    assert db.stats_total(profile) == int(save)
    if save:
        prompt = db.get_prompt(window.selected_prompt_id(), profile)
        assert prompt.name == "Проверенный лес"
        assert prompt.preview == imported.preview
        assert prompt.metadata == imported.metadata
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    window.close()
    window.deleteLater()
