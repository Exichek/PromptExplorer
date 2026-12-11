"""Вход в Civitai в собственной сессии приложения и импорт текущего арта."""

import json
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ...civitai import image_link, parse_import
from ...paths import app_data_dir
from ..utils import theme_qss


def native_export_script() -> str:
    """Использовать общий экспортёр без буфера обмена и без элементов страницы."""
    script = (Path(__file__).parents[2] / "resources/civitai_export.js").read_text(encoding="utf-8")
    return (
        "window.__PROMPTEXPLORER_NATIVE__=true;window.__PE_RESULT__=null;"
        + script
        + ";(async()=>{try{const r=await fetch('/api/auth/session',{credentials:'same-origin'});"
        "const s=await r.json();if(!s?.user){window.__PE_RESULT__={login:true};return;}"
        "const record=await window.__PROMPTEXPLORER_EXPORT__.load(window);"
        "window.__PE_RESULT__={record};}catch(e){window.__PE_RESULT__={error:String(e.message)};}})();"
    )


class CivitaiBrowserDialog(QDialog):
    """Предложить вход на сайте и получить JSON только после проверки своей сессии."""

    def __init__(self, source_url, theme, parent=None, *, navigate=True, persistent=True):
        super().__init__(parent)
        # Chromium загружается только при открытии входа; обычный редактор от него не зависит.
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.source_url, self.image_id = image_link(source_url)
        self.origin = "https://" + urlsplit(self.source_url).hostname
        self.draft = None
        self._closed = False
        self._running = False
        self.setWindowTitle("Вход в Civitai и импорт арта")
        self.setStyleSheet(theme_qss(theme))
        self.resize(1060, 780)
        layout = QVBoxLayout(self)
        self.status = QLabel("Проверяю вход. При необходимости войдите на сайте в этом окне.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.view = QWebEngineView(self)
        # Отдельный постоянный профиль принадлежит приложению, а не Chrome.
        from PySide6.QtWidgets import QApplication

        owner = QApplication.instance()
        directory = Path(app_data_dir()) / "civitai-session"
        key = str(directory) + ("" if persistent else ":memory")
        profiles = getattr(owner, "_civitai_profiles", {})
        if key not in profiles:
            if persistent:
                profile = QWebEngineProfile("PromptExplorer-Civitai", owner)
                profile.setPersistentStoragePath(str(directory / "storage"))
                profile.setCachePath(str(directory / "cache"))
                profile.setPersistentCookiesPolicy(QWebEngineProfile.AllowPersistentCookies)
            else:
                # Изолированные проверки не создают дисковую сессию и файлы cookies.
                profile = QWebEngineProfile(owner)
            profiles[key] = profile
            owner._civitai_profiles = profiles
        self.profile = profiles[key]
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.page.newWindowRequested.connect(lambda request: request.openIn(self.page))
        layout.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.login = QPushButton("Войти в Civitai")
        self.login.clicked.connect(
            lambda: self.view.setUrl(QUrl(self.origin + "/login?returnUrl=" + self.source_url))
        )
        self.collect = QPushButton("Продолжить импорт")
        self.collect.clicked.connect(self.resume_import)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        row.addWidget(self.login)
        row.addStretch()
        row.addWidget(self.collect)
        row.addWidget(cancel)
        layout.addLayout(row)
        self.poll = QTimer(self)
        self.poll.setInterval(300)
        self.poll.timeout.connect(self._poll)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(
            lambda: self._stop(
                "Сайт не ответил. Можно повторить импорт или использовать помощник для браузера."
            )
        )
        self.view.loadFinished.connect(self._loaded)
        if navigate:
            self.view.setUrl(QUrl(self.source_url))

    def resume_import(self):
        """Вернуться к исходному арту после входа, не импортируя случайную страницу."""
        if self.view.url().toString().split("?")[0].rstrip("/") != self.source_url:
            self.view.setUrl(QUrl(self.source_url))
        else:
            self._loaded(True)

    def _loaded(self, ok):
        if self._closed or not ok:
            return
        try:
            current, _ = image_link(self.view.url().toString())
        except ValueError:
            return
        if current != self.source_url:
            return
        self._running = True
        self.collect.setEnabled(False)
        self.status.setText("Проверяю вход и загружаю все ресурсы арта…")
        self.page.runJavaScript(native_export_script())
        self.poll.start()
        self.deadline.start(45000)

    def _poll(self):
        self.page.runJavaScript("JSON.stringify(window.__PE_RESULT__ || null)", self._result)

    def _stop(self, message):
        self.poll.stop()
        self.deadline.stop()
        self._running = False
        self.collect.setEnabled(True)
        self.status.setText(message)

    def _result(self, value):
        if self._closed or not self._running or not value or value == "null":
            return
        try:
            result = json.loads(value)
            if result.get("login"):
                self._stop(
                    "Войдите в Civitai в этом окне, затем нажмите «Продолжить импорт». Сессия сохраняется для следующих запусков."
                )
                self.view.setUrl(QUrl(self.origin + "/login?returnUrl=" + self.source_url))
                return
            if result.get("error"):
                self._stop(result["error"])
                return
            record = result["record"]
            if str(record.get("id")) != str(self.image_id):
                raise ValueError("Сайт вернул данные другого арта.")
            self.draft = parse_import(json.dumps(record), source_url=self.source_url)
        except (ValueError, KeyError, TypeError) as exc:
            self._stop("Не удалось импортировать арт: " + str(exc))
            return
        self._stop("Данные получены")
        self.accept()

    def done(self, result):
        self._closed = True
        self.poll.stop()
        self.deadline.stop()
        self.view.stop()
        super().done(result)
