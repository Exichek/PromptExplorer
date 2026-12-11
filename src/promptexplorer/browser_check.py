"""Проверить движок входа на локальном ответе без сети и пользовательской сессии."""

import json
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer, QUrl
from PySide6.QtWidgets import QApplication, QDialog

from .ui.dialogs.civitai_browser import CivitaiBrowserDialog


def main():
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication([])
    with tempfile.TemporaryDirectory() as folder:
        os.environ["PROMPTEXPLORER_DATA_DIR"] = folder
        browser = CivitaiBrowserDialog(
            "https://civitai.com/images/123", "dark", navigate=False, persistent=False
        )
        assert browser.profile.isOffTheRecord()
        data = {
            "meta": {"prompt": "forest", "steps": 30},
            "resources": [
                {"modelType": "LORA", "modelName": "Light", "strength": 0.4, "versionName": "v1"}
            ],
        }
        payload = json.dumps({"result": {"data": {"json": data}}})
        script = (
            "window.fetch=async (url)=>({ok:true,headers:new Headers(),json:async()=>url.includes('auth/session')?{user:{name:'Тест'}}:{},text:async()=>"
            + json.dumps(payload)
            + "});"
        )
        browser.view.setHtml(
            "<html><script>" + script + "</script><body>Проверка</body></html>",
            QUrl(browser.source_url),
        )
        QTimer.singleShot(20000, browser.reject)
        result = browser.exec()
        assert result == QDialog.Accepted and browser.draft.positive == "forest"
        assert "Light" in browser.draft.lora and "0.4" in browser.draft.lora
        browser.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        for profile in app._civitai_profiles.values():
            profile.deleteLater()
        app._civitai_profiles.clear()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTimer.singleShot(500, app.quit)
        app.exec()
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
        print("Проверен Chromium: сессия, запрос ресурсов и передача черновика")
    return 0


if __name__ == "__main__":
    main()
