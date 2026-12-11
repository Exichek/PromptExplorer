"""Асинхронно получить публичные метаданные, имена ресурсов и превью Civitai."""

import json
from urllib.parse import urljoin, urlsplit

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from .. import __version__
from ..civitai import (
    MAX_IMPORT_BYTES,
    allowed_download,
    api_image,
    image_link,
    parse_import,
    resource_versions,
)
from .image_preview import thumbnail_from_bytes


class CivitaiLoader(QObject):
    """Загрузить один черновик без блокировки интерфейса и без записи в базу."""

    loaded = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self.reply = None
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._timeout)
        self._active = False

    def cancel(self):
        """Прервать запрос; после отмены результат больше не передаётся диалогу."""
        self._active = False
        self.deadline.stop()
        if self.reply is not None:
            reply, self.reply = self.reply, None
            reply.abort()

    def start(self, source_url: str, include_preview: bool):
        self.cancel()
        self.resolve_names = True
        self.result = None
        self.source_url, self.image_id = image_link(source_url)
        self.origin = "https://" + urlsplit(self.source_url).hostname
        self.include_preview = include_preview
        self.versions, self.notes = {}, []
        self._active = True
        self.deadline.start(60000)
        self.progress.emit("Загружаю метаданные…")
        self._request(
            f"{self.origin}/api/v1/images?imageId={self.image_id}&withMeta=true", self._image
        )

    def start_paste(self, result, *, include_preview=False, resolve_names=True):
        """Уточнить имена ресурсов Copy All; при сбое оставить локальный черновик."""
        self.cancel()
        self.result = result
        self.item = result.source_data
        self.source_url = result.metadata.get("source_url", "")
        self.origin = "https://" + (urlsplit(self.source_url).hostname or "civitai.com")
        self.include_preview = include_preview
        self.resolve_names = resolve_names
        self.versions, self.notes = {}, []
        self._active = True
        self.deadline.start(45000)
        self._prepare_resources()

    def _timeout(self):
        if self.result is not None:
            # Метаданные уже разобраны: недоступность имён или картинки не отменяет импорт.
            result = parse_import(
                json.dumps(self.item), source_url=self.source_url, versions=self.versions
            )
            result.preview = self.result.preview
            self.cancel()
            result.warnings.append("Время загрузки истекло; сохранены доступные метаданные.")
            self.loaded.emit(result)
            return
        self._fail(
            "Civitai не успел ответить за минуту. Повторите загрузку или используйте Copy All."
        )

    def _fail(self, message):
        if self._active:
            self.cancel()
            self.failed.emit(message)

    def _request(self, url, callback, *, image=False, redirects=0):
        if not self._active:
            return
        if not allowed_download(url):
            callback(None, "Сайт вернул ссылку вне API/CDN Civitai.")
            return
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", f"PromptExplorer/{__version__}".encode("ascii"))
        request.setTransferTimeout(15000)
        request.setAttribute(
            QNetworkRequest.RedirectPolicyAttribute, QNetworkRequest.ManualRedirectPolicy
        )
        reply = self.manager.get(request)
        self.reply = reply
        data = bytearray()
        limit = 32 * 1024 * 1024 if image else MAX_IMPORT_BYTES
        too_large = False

        def read():
            nonlocal too_large
            if too_large:
                return
            if len(data) + reply.bytesAvailable() > limit:
                too_large = True
                reply.abort()
                return
            data.extend(bytes(reply.readAll()))

        def finished():
            read()
            reply.deleteLater()
            if not self._active or self.reply is not reply:
                return
            self.reply = None
            if too_large:
                callback(None, "Ответ Civitai превышает допустимый размер.")
                return
            redirect = reply.attribute(QNetworkRequest.RedirectionTargetAttribute)
            if redirect:
                if redirects >= 3:
                    callback(None, "Слишком много перенаправлений Civitai.")
                else:
                    self._request(
                        urljoin(url, redirect.toString()),
                        callback,
                        image=image,
                        redirects=redirects + 1,
                    )
                return
            if reply.error() != QNetworkReply.NoError:
                status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
                callback(
                    None,
                    f"Civitai недоступен (HTTP {status or 'нет ответа'}). Используйте Copy All.",
                )
                return
            if image:
                callback(bytes(data), "")
                return
            try:
                payload = json.loads(data)
                if not isinstance(payload, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                callback(None, "Civitai вернул страницу вместо JSON. Используйте Copy All.")
                return
            callback(payload, "")

        reply.readyRead.connect(read)
        reply.finished.connect(finished)

    def _image(self, payload, error):
        if error:
            self._fail(error)
            return
        try:
            self.item = api_image(payload, self.image_id)
            self.result = parse_import(json.dumps(self.item), source_url=self.source_url)
        except ValueError as exc:
            self._fail(str(exc))
            return
        self._prepare_resources()

    def _prepare_resources(self):
        self.pending = resource_versions(self.item) if getattr(self, "resolve_names", True) else []
        if len(self.pending) > 16:
            self.notes.append("Уточняются имена первых 16 ресурсов; остальные сохранены с ID.")
            self.pending = self.pending[:16]
        self._next_resource()

    def _next_resource(self):
        if self.pending:
            version = self.pending.pop(0)
            self.progress.emit("Уточняю названия моделей и LoRA…")

            def resolved(payload, error):
                if not error and str(payload.get("id")) == str(version):
                    self.versions[version] = payload
                self._next_resource()

            self._request(f"{self.origin}/api/v1/model-versions/{version}", resolved)
            return
        try:
            self.result = parse_import(
                json.dumps(self.item), source_url=self.source_url, versions=self.versions
            )
        except ValueError as exc:
            self._fail(str(exc))
            return
        self.result.warnings.extend(self.notes)
        if self.include_preview and self.result.preview_url:
            self.progress.emit("Загружаю превью…")
            self._request(self.result.preview_url, self._preview, image=True)
        else:
            self._finish()

    def _preview(self, payload, error):
        if not error:
            try:
                self.result.preview = thumbnail_from_bytes(payload)
            except ValueError as exc:
                error = str(exc)
        if error:
            self.result.warnings.append("Превью не загружено. Его можно добавить вручную.")
        self._finish()

    def _finish(self):
        if self._active:
            self._active = False
            self.deadline.stop()
            self.loaded.emit(self.result)
